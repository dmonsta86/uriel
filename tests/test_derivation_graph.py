"""Tests for multi-route derivation graphs, reserve audits, and selective belief revision."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from uriel import derivation_graph as dg
from uriel import record_equations as equations
from uriel import record_lanes as lanes
from uriel import research_record as rr
from uriel.cli import main
from uriel.core import add_evidence, initialize_project, load_project, save_project
from uriel.record_store import Folder, RecordError, Trilium, digest
from tests.test_research_record import MockETAPI


class DerivationGraphUnitTests(unittest.TestCase):
    def test_percolation_solvability_and_cliff_extend_monotonically_with_multiplicity(self) -> None:
        s1 = dg.percolation_solvability(0.50, 1)
        s2 = dg.percolation_solvability(0.50, 2)
        s3 = dg.percolation_solvability(0.50, 3)
        self.assertLess(s1, s2)
        self.assertLess(s2, s3)
        c1 = dg.critical_loss_cliff(1)
        c3 = dg.critical_loss_cliff(3)
        # Closed-form R=1 -> ~49.14%, R=3 -> ~77.69% (+28.55 pp reserve extension)
        self.assertAlmostEqual(c1, 0.4915, delta=0.003)
        self.assertAlmostEqual(c3, 0.7770, delta=0.003)
        self.assertGreater(c3 - c1, 0.28)
        with self.assertRaises(ValueError):
            dg.percolation_solvability(1.2, 2)
        with self.assertRaises(ValueError):
            dg.percolation_solvability(0.5, 2, rule_access=-0.1)

    def test_selective_revision_distinguishes_rerouted_multi_route_from_single_route_fragile(self) -> None:
        dag = dg.build_derivation_dag({
            "src-a": {"kind": "source", "is_leaf": True, "routes": []},
            "src-b": {"kind": "source", "is_leaf": True, "routes": []},
            "src-c": {"kind": "source", "is_leaf": True, "routes": []},
            "dp-ab": {"kind": "datapoint", "routes": [["src-a", "src-b"]]},
            "dp-c": {"kind": "datapoint", "routes": [["src-c"]]},
            "fragile-claim": {"kind": "claim", "is_terminal": True, "routes": [["dp-ab"]]},
            "resilient-claim": {"kind": "claim", "is_terminal": True, "routes": [["dp-ab"], ["dp-c"]]},
        })
        audit = dg.analyze_dag(dag)
        by_id = {row["id"]: row for row in audit["terminal_reserve"]}
        self.assertEqual(by_id["fragile-claim"]["resilience_class"], "SINGLE_ROUTE_FRAGILE")
        self.assertEqual(by_id["fragile-claim"]["minimum_cut_size"], 1)
        self.assertTrue({"src-a", "src-b", "dp-ab"}.issubset(set(by_id["fragile-claim"]["single_points_of_failure"])))

        self.assertEqual(by_id["resilient-claim"]["resilience_class"], "MULTI_ROUTE_RESILIENT")
        self.assertGreaterEqual(by_id["resilient-claim"]["minimum_cut_size"], 2)
        self.assertEqual(by_id["resilient-claim"]["single_points_of_failure"], [])

        # Withdraw src-a: fragile-claim is invalidated, resilient-claim reroutes via dp-c with 0 false revision
        rev1 = dg.selective_revise_dag(dag, ["src-a"])
        self.assertIn("fragile-claim", rev1["strict_invalidated"])
        self.assertIn("fragile-claim", rev1["surviving_invalidated"])
        self.assertNotIn("resilient-claim", rev1["strict_invalidated"])
        self.assertNotIn("resilient-claim", rev1["surviving_invalidated"])
        self.assertIn("resilient-claim", rev1["rerouted_via_backup"])
        self.assertEqual(rev1["nodes"]["resilient-claim"]["intact_routes"], [["dp-c"]])

        # Withdraw both src-a and src-c: now every route of resilient-claim is broken
        rev2 = dg.selective_revise_dag(dag, ["src-a", "src-c"])
        self.assertIn("resilient-claim", rev2["strict_invalidated"])
        self.assertIn("resilient-claim", rev2["surviving_invalidated"])

    def test_strict_policy_avoids_false_invalidation_when_backup_route_is_missing(self) -> None:
        dag = dg.build_derivation_dag({
            "src-a": {"kind": "source", "is_leaf": True, "routes": []},
            "claim-x": {"kind": "claim", "is_terminal": True, "routes": [["src-a"], ["external-unindexed"]]},
        })
        rev = dg.selective_revise_dag(dag, ["src-a"])
        # Strict certification refuses to declare claim-x broken when a backup route slot could not be inspected,
        # whereas surviving-route falsification flags it invalidated because zero surviving verified routes remain.
        self.assertEqual(rev["nodes"]["claim-x"]["strict_status"], "UNVERIFIED_BACKUP")
        self.assertEqual(rev["nodes"]["claim-x"]["surviving_status"], "INVALIDATED")

    def test_cycles_fan_in_unverified_receipts_and_dual_shield_hygiene(self) -> None:
        raw_nodes = {
            "hub-src": {"kind": "source", "is_leaf": True, "routes": [], "physical_receipt_verified": True},
            "bad-receipt": {"kind": "source", "is_leaf": True, "routes": [], "physical_receipt_verified": False},
            "orphan-src": {"kind": "source", "is_leaf": True, "routes": [], "physical_receipt_verified": True},
            "old-verdict": {"kind": "verdict", "is_terminal": True, "routes": [["hub-src"]], "superseded_by": "claim-1"},
            "claim-1": {"kind": "claim", "is_terminal": True, "routes": [["hub-src"]]},
            "claim-2": {"kind": "claim", "is_terminal": True, "routes": [["hub-src"]]},
            "cyc-a": {"kind": "verdict", "is_terminal": False, "routes": [["cyc-b"]]},
            "cyc-b": {"kind": "verdict", "is_terminal": False, "routes": [["cyc-a"]]},
        }
        many_leaves = []
        for idx in range(12):
            lid = f"leaf-{idx}"
            raw_nodes[lid] = {"kind": "source", "is_leaf": True, "routes": []}
            many_leaves.append(lid)
        raw_nodes["overloaded-claim"] = {"kind": "claim", "is_terminal": True, "routes": [many_leaves]}

        dag = dg.build_derivation_dag(raw_nodes)
        report = dg.analyze_dag(dag, max_fan_in=10)
        codes = {f["code"] for f in report["findings"]}
        self.assertTrue({"DERIVATION_CYCLE", "UNVERIFIED_PHYSICAL_RECEIPT", "HIGH_RELATIONAL_FAN_IN"} <= codes)
        self.assertEqual(report["status"], "ACTION_REQUIRED")

        plaque_ids = {row["id"] for row in report["dual_shield_hygiene"]["shield1_plaque_candidates"]}
        self.assertTrue({"orphan-src", "old-verdict", "bad-receipt"} <= plaque_ids)
        hub_ids = {row["id"] for row in report["dual_shield_hygiene"]["shield2_protected_hubs"]}
        self.assertIn("hub-src", hub_ids)


class RecordAndCliDerivationGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "record"
        self.store = Folder(self.folder)
        rr.initialize(self.store, "synthetic-dag", "Does multi-route support survive premise withdrawal?\n", "evidence-neutral")

    def _add_source(self, store, key_id: str, body: str) -> None:
        rr.add_record(store, key_id, {
            "kind": "source",
            "provenance": "Synthetic fixture " + key_id,
            "original_text": body,
            "sha256": digest(body),
        })

    def _seed_multi_route(self, store) -> None:
        self._add_source(store, "src-opt", "optical measurement = 4.0 V")
        self._add_source(store, "src-cal", "calorimetric measurement = 4.0 V")
        rr.add_record(store, "dp-opt", {
            "kind": "datapoint",
            "statement": "Optical channel reads four volts.",
            "source": "src-opt",
            "locator": "line 1",
            "value": 4.0,
            "unit": "V",
            "uncertainty": "0.1 V",
            "tag": "observed",
            "source_kind": "raw",
            "processing": ["direct readout"],
        })
        rr.add_record(store, "dp-cal", {
            "kind": "datapoint",
            "statement": "Calorimetric channel reads four volts.",
            "source": "src-cal",
            "locator": "line 1",
            "value": 4.0,
            "unit": "V",
            "uncertainty": "0.1 V",
            "tag": "observed",
            "source_kind": "raw",
            "processing": ["direct readout"],
        })
        rr.add_record(store, "v-multi", {
            "kind": "verdict",
            "target": "dp-opt",
            "verdict": "solid",
            "scope": "Synthetic dual-channel fixture",
            "reason": "Independently established by optical and calorimetric channels.",
            "basis": ["dp-opt", "dp-cal"],
            "routes": [["dp-opt"], ["dp-cal"]],
            "attacks": [
                {"test": "dp-opt", "outcome": "survived", "reason": "Optical channel check"},
                {"test": "dp-cal", "outcome": "survived", "reason": "Calorimetric channel check"},
            ],
        })
        rr.add_record(store, "c-single", {
            "kind": "claim",
            "statement": "Optical readout alone equals four volts.",
            "label": "direct observation",
            "instrument": "synthetic optical probe",
            "uncertainty": "0.1 V",
            "evidence": ["dp-opt"],
        })

    def test_record_verdict_routes_validation_rejects_malformed_routes(self) -> None:
        self._add_source(self.store, "s1", "x=1")
        with self.assertRaises(RecordError):
            rr.add_record(self.store, "bad-routes", {
                "kind": "verdict",
                "target": "s1",
                "verdict": "conditional",
                "scope": "synthetic",
                "reason": "empty routes rejected",
                "basis": ["s1"],
                "routes": [[]],
                "conditions": ["c1"],
                "decider": "d1",
                "attacks": [{"test": "s1", "outcome": "survived", "reason": "ok"}],
            })

    def test_cli_record_graph_and_revise_work_on_folder_and_trilium(self) -> None:
        self._seed_multi_route(self.store)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["--json", "record", "graph", "--folder", str(self.folder)])
        self.assertEqual(code, 0)
        graph_res = json.loads(buf.getvalue())["result"]
        self.assertEqual(graph_res["schema"], "uriel.derivation_graph.v1")
        self.assertEqual(graph_res["summary"]["multi_route_resilient_terminals"], 1)
        self.assertEqual(graph_res["summary"]["single_route_fragile_terminals"], 1)

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            code2 = main(["--json", "record", "revise", "--folder", str(self.folder), "--withdraw", "src-opt"])
        self.assertEqual(code2, 0)
        rev_res = json.loads(buf2.getvalue())["result"]
        self.assertIn("c-single", rev_res["surviving_invalidated"])
        self.assertIn("v-multi", rev_res["rerouted_via_backup"])
        self.assertNotIn("v-multi", rev_res["surviving_invalidated"])

        # Same contract over mock Trilium ETAPI
        server = ThreadingHTTPServer(("127.0.0.1", 0), MockETAPI)
        server.notes, server.content, server.attachments, server.blobs, server.revisions = {}, {}, {}, {}, []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        live = Trilium("http://127.0.0.1:" + str(server.server_port), "synthetic-dag", token="synthetic-test-token")
        rr.initialize(live, "synthetic-dag", "Does multi-route support survive premise withdrawal?\n", "evidence-neutral")
        self._seed_multi_route(live)
        live_rev = dg.selective_revise_record(live, ["src-opt"])
        self.assertIn("v-multi", live_rev["rerouted_via_backup"])

    def test_top_level_graph_command_supports_project_root(self) -> None:
        proj = self.root / "legacy-proj"
        initialize_project(proj, title="Graph project", question="Does the artifact hash hold?")
        art = proj / "artifacts" / "a.txt"
        art.write_text("value=10\n", encoding="utf-8")
        project_data = load_project(proj)
        project_data["claims"] = [{"id": "C1", "statement": "Measured value is ten.", "evidence_ids": ["E1"]}]
        save_project(proj, project_data, event="test.claims_seeded", details={})
        add_evidence(proj, "artifacts/a.txt", evidence_id="E1", claim_ids=["C1"], source_locator="line 1", extraction="exact")

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["--json", "graph", "--root", str(proj)])
        self.assertEqual(rc, 0)
        res = json.loads(buf.getvalue())["result"]
        self.assertEqual(res["summary"]["unverified_receipt_count"], 0)
        self.assertEqual(res["terminal_reserve"][0]["resilience_class"], "SINGLE_ROUTE_FRAGILE")

        # Tamper artifact bytes -> fail-closed physical receipt detection
        art.write_text("value=999\n", encoding="utf-8")
        tampered = dg.analyze_project_graph(proj)
        self.assertEqual(tampered["summary"]["unverified_receipt_count"], 1)
        self.assertIn("UNVERIFIED_PHYSICAL_RECEIPT", {f["code"] for f in tampered["findings"]})


if __name__ == "__main__":
    unittest.main()

"""Version, articulation and evidence binding checks for handbook equations."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from uriel import record_equations as equations
from uriel import record_layout as layout
from uriel import research_record as rr
from uriel.record_store import Folder, RecordError, Trilium, canonical, digest, parse_structured, signature, structured
from tests.test_research_record import MockETAPI


def equation_row(**overrides):
    result = {"id": "instrument.linear.v1", "status": "active",
              "statement": "Synthetic output equals gain times input plus offset.",
              "equation": "y = g * x + b",
              "variables": {"y": {"meaning": "output", "unit": "V"}, "g": {"meaning": "gain", "unit": "1"},
                            "x": {"meaning": "input", "unit": "V"}, "b": {"meaning": "offset", "unit": "V"}},
              "tests": [{"record": "control", "description": "Synthetic two-input calibration"}],
              "compatibility": ["Synthetic instrument under constant calibration"],
              "uses": [{"stage": "calibration", "actor": "sensor"}]}
    result.update(overrides)
    return result


class RecordEquationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Folder(Path(self.temp.name) / "record")
        self.seed(self.store)

    def seed(self, store):
        rr.initialize(store, "synthetic", "Which synthetic gain fits the calibration?", "evidence-neutral")
        rr.add_record(store, "control", {"kind": "source", "provenance": "synthetic calibration",
                                        "original_text": "0 V maps to 0 V; 1 V maps to 2 V.",
                                        "sha256": digest("0 V maps to 0 V; 1 V maps to 2 V.")})
        layout.layout(store, ["calibration", "trial"], ["sensor"])

    def test_add_binds_test_and_where_used_is_exact_version(self):
        first = equations.add(self.store, equation_row())
        row = parse_structured(first["content"])
        self.assertTrue(equations.intact(row))
        self.assertEqual(row["test_bindings"]["control"], self.store.get("control")["sha256"])
        rr.add_record(self.store, "trial-lead", {"kind": "lead", "idea": "Synthetic trial", "owner": "human",
                   "status": "idea", "stage": "trial", "actor": "sensor", "equations": [row["id"]]})
        report = equations.where_used(self.store, row["id"])
        self.assertEqual(report["uses"], [{"stage": "calibration", "actor": "sensor"}])
        self.assertEqual([item["key"] for item in report["records"]], ["trial-lead"])
        self.assertEqual(report["findings"], [])
        self.assertIn(first["key"], [item["key"] for item in layout.where(self.store, "sensor")["records"]])
        with self.assertRaises(RecordError):
            equations.where_used(self.store, "instrument.linear.v99")

    def test_versions_are_append_only_and_cannot_skip_or_branch(self):
        old = equations.add(self.store, equation_row())
        new = equation_row(statement="Synthetic output equals revised gain times input plus offset.")
        new.pop("id")
        current = equations.version(self.store, "instrument.linear.v1", new)
        row = parse_structured(current["content"])
        self.assertEqual(row["id"], "instrument.linear.v2")
        self.assertEqual(row["previous"], "instrument.linear.v1")
        self.assertEqual(self.store.get(old["key"]), old)
        self.assertEqual(equations.findings(self.store), [])
        before = self.store.list()
        with self.assertRaises(RecordError):
            equations.version(self.store, "instrument.linear.v1", new)
        with self.assertRaises(RecordError):
            equations.version(self.store, "instrument.linear.v2", dict(new, id="instrument.linear.v4"))
        with self.assertRaises(RecordError):
            equations.add(self.store, equation_row(id="instrument.other.v2"))
        self.assertEqual(self.store.list(), before)
        third = equations.version(self.store, "instrument.linear.v2", dict(new, id="instrument.linear.v3"))
        self.assertEqual(parse_structured(third["content"])["previous"], "instrument.linear.v2")

    def test_all_missing_pairs_are_visible_drafts_and_retired_records(self):
        rows = [equation_row(id="instrument.no_words.v1", status="draft", statement=""),
                equation_row(id="instrument.no_formula.v1", status="draft", equation=""),
                equation_row(id="instrument.neither.v1", status="draft", statement="", equation="", tests=[]),
                equation_row(id="instrument.retired.v1", status="retired", statement="")]
        for row in rows:
            equations.add(self.store, row)
        by_key = {}
        for finding in equations.findings(self.store):
            by_key.setdefault(finding["key"], set()).add(finding["code"])
        self.assertIn("EQUATION_WITHOUT_WORDS", by_key[equations.equation_key(rows[0]["id"])])
        self.assertIn("WORDS_WITHOUT_EQUATION", by_key[equations.equation_key(rows[1]["id"])])
        self.assertEqual(by_key[equations.equation_key(rows[2]["id"])],
                         {"EQUATION_WITHOUT_WORDS", "WORDS_WITHOUT_EQUATION", "EQUATION_UNTESTED"})
        self.assertIn("EQUATION_WITHOUT_WORDS", by_key[equations.equation_key(rows[3]["id"])])

    def test_active_incomplete_or_inconsistent_equations_are_refused(self):
        invalid = [{"statement": ""}, {"equation": ""}, {"tests": []}, {"variables": {}},
                   {"equation": "y = x * b"}, {"equation": "y = "},
                   {"variables": {"y": {"meaning": "output", "unit": "unknown-unit"}}}]
        before = self.store.list()
        for fields in invalid:
            with self.subTest(fields=fields), self.assertRaises(RecordError):
                equations.add(self.store, equation_row(**fields))
            self.assertEqual(self.store.list(), before)

    def test_metadata_reference_and_identity_errors_refuse_before_write(self):
        invalid = [{"id": "../unsafe"}, {"id": "instrument.linear.v0"}, {"id": "instrument.linear.v01"},
                   {"status": "solid"}, {"statement": None}, {"variables": []},
                   {"variables": {"x": {"unit": "V"}}}, {"compatibility": []},
                   {"tests": "control"}, {"tests": [{"record": "unknown", "description": "test"}]},
                   {"tests": [{"record": "control", "description": ""}]},
                   {"uses": [{"stage": "unknown"}]}, {"uses": [{"stage": "trial", "actor": "unknown"}]},
                   {"uses": [{"stage": "trial"}, {"stage": "trial"}]}, {"record_sha256": "supplied"}]
        before = self.store.list()
        for fields in invalid:
            with self.subTest(fields=fields), self.assertRaises(RecordError):
                equations.add(self.store, equation_row(**fields))
            self.assertEqual(self.store.list(), before)
        with self.assertRaises(RecordError):
            equations.add(self.store, [])

    def test_draft_syntax_units_and_dimensions_become_named_findings(self):
        for row in [equation_row(id="instrument.syntax.v1", status="draft", equation="y ="),
                    equation_row(id="instrument.units.v1", status="draft", equation="y = x * b"),
                    equation_row(id="instrument.undefined.v1", status="draft", equation="y = z")]:
            equations.add(self.store, row)
        codes = {row["code"] for row in equations.findings(self.store)}
        self.assertTrue({"EQUATION_SYNTAX", "EQUATION_DIMENSIONS", "EQUATION_UNDEFINED_VARIABLE"} <= codes)

    def test_completed_successor_resolves_draft_but_keeps_history_visible(self):
        old = equations.add(self.store, equation_row(status="draft", equation="", tests=[]))
        equations.version(self.store, "instrument.linear.v1", equation_row(id="instrument.linear.v2"))
        self.assertEqual(equations.findings(self.store), [])
        self.assertEqual(self.store.get(old["key"]), old)
        history = equations.where_used(self.store, "instrument.linear.v1")
        self.assertEqual(history["superseded_by"], "instrument.linear.v2")
        self.assertIn("WORDS_WITHOUT_EQUATION", {row["code"] for row in history["findings"]})
        rr.add_record(self.store, "explicit-old-use", {"kind": "lead", "idea": "Still using the old draft", "owner": "human",
                       "status": "idea", "equations": ["instrument.linear.v1"]})
        self.assertIn("WORDS_WITHOUT_EQUATION", {row["code"] for row in equations.findings(self.store)})
        self.assertIsNone(equations.where_used(self.store, "instrument.linear.v1")["superseded_by"])

    def test_incomplete_or_drifted_successor_does_not_hide_draft_work(self):
        equations.add(self.store, equation_row(status="draft", equation="", tests=[]))
        equations.version(self.store, "instrument.linear.v1", equation_row(id="instrument.linear.v2", status="draft"))
        self.assertIn("WORDS_WITHOUT_EQUATION", {row["code"] for row in equations.findings(self.store)})
        third = equations.version(self.store, "instrument.linear.v2", equation_row(id="instrument.linear.v3"))
        self.assertEqual(equations.findings(self.store), [])
        changed = dict(parse_structured(third["content"]), statement="Out-of-band edit")
        self.store.update(third["key"], structured(changed), signature(third))
        codes = {row["code"] for row in equations.findings(self.store)}
        self.assertTrue({"WORDS_WITHOUT_EQUATION", "EQUATION_DRIFT"} <= codes)

    def test_out_of_band_edit_and_test_drift_are_visible(self):
        note = equations.add(self.store, equation_row())
        source = self.store.get("control")
        changed = dict(parse_structured(source["content"]), provenance="Changed provenance")
        self.store.update("control", structured(changed), signature(source))
        self.assertIn("EQUATION_TEST_DRIFT", {row["code"] for row in equations.findings(self.store)})
        changed = dict(parse_structured(note["content"]), statement="Edited outside version operation")
        self.store.update(note["key"], structured(changed), signature(note))
        self.assertIn("EQUATION_DRIFT", {row["code"] for row in equations.findings(self.store)})
        with self.assertRaises(RecordError):
            equations.version(self.store, "instrument.linear.v1", equation_row(id="instrument.linear.v2"))

    def test_datapoint_test_binds_source_and_rejects_stale_lineage(self):
        from uriel import record_method
        record_method.add_record(self.store, "measurement", {
            "kind": "datapoint", "statement": "Synthetic calibration output", "source": "control",
            "locator": "first synthetic calibration pair", "unit": "V", "uncertainty": "0.1 V",
            "tag": "observed", "source_kind": "raw", "processing": [], "value": 0})
        request = equation_row(tests=[{"record": "measurement", "description": "Calibration datapoint"}])
        row = parse_structured(equations.add(self.store, request)["content"])
        self.assertEqual(set(row["test_bindings"]), {"measurement", "control"})
        source = self.store.get("control")
        changed = dict(parse_structured(source["content"]), original_text="Changed synthetic values",
                       sha256=digest("Changed synthetic values"))
        self.store.update("control", structured(changed), signature(source))
        report = equations.where_used(self.store, row["id"])
        self.assertIn("EQUATION_TEST_DRIFT", {finding["code"] for finding in report["findings"]})
        with self.assertRaises(RecordError):
            equations.version(self.store, row["id"], dict(request, id="instrument.linear.v2"))

    def test_legacy_result_test_captures_current_source_snapshot(self):
        rr.add_record(self.store, "calibration-lead", {"kind": "lead", "idea": "Synthetic calibration",
                                                     "status": "queued", "owner": "human"})
        rr.add_result(self.store, "calibration-result", {
            "lead": "calibration-lead", "source": "control", "result": "Synthetic calibration output",
            "unit": "V", "mode": "evidence-neutral", "observed_at": rr.now(), "null": False,
            "effect_estimate": 0})
        request = equation_row(tests=[{"record": "calibration-result", "description": "Calibration result"}])
        row = parse_structured(equations.add(self.store, request)["content"])
        self.assertEqual(set(row["test_bindings"]), {"calibration-result", "control"})
        source = self.store.get("control")
        changed = dict(parse_structured(source["content"]), original_text="New synthetic calibration",
                       sha256=digest("New synthetic calibration"))
        self.store.update("control", structured(changed), signature(source))
        self.assertIn("EQUATION_TEST_DRIFT", {finding["code"] for finding in equations.findings(self.store)})

    def test_version_chain_and_references_cannot_silently_change(self):
        equations.add(self.store, equation_row())
        new = equation_row(id="instrument.linear.v2")
        current = equations.version(self.store, "instrument.linear.v1", new)
        tampered = dict(parse_structured(current["content"]), previous="instrument.other.v1")
        tampered.pop("record_sha256")
        tampered["record_sha256"] = digest(canonical(tampered))
        self.store.update(current["key"], structured(tampered), signature(current))
        self.store.create("bad-use", "Unresolved use", structured({"kind": "lead", "equations": ["instrument.linear.v99"]}), "leads")
        self.store.create("bad-list", "Malformed use", structured({"kind": "lead", "equations": "instrument.linear.v1"}), "leads")
        codes = {row["code"] for row in equations.findings(self.store)}
        self.assertTrue({"EQUATION_VERSION_CHAIN", "EQUATION_REFERENCE_MISSING", "EQUATION_REFERENCE_INVALID"} <= codes)

    def test_manual_malformed_record_is_reported_without_crashing(self):
        note = equations.add(self.store, equation_row())
        changed = dict(parse_structured(note["content"]), tests=None, statement="")
        self.store.update(note["key"], structured(changed), signature(note))
        codes = {row["code"] for row in equations.findings(self.store)}
        self.assertTrue({"EQUATION_INVALID", "EQUATION_WITHOUT_WORDS"} <= codes)
        changed = dict(parse_structured(note["content"]), test_bindings=None)
        self.store.update(note["key"], structured(changed), signature(self.store.get(note["key"])))
        self.assertIn("EQUATION_INVALID", {row["code"] for row in equations.findings(self.store)})

    def test_mock_etapi_add_version_and_use_same_contract(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), MockETAPI)
        server.notes, server.content, server.attachments, server.blobs, server.revisions = {}, {}, {}, {}, []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        live = Trilium("http://127.0.0.1:" + str(server.server_port), "synthetic", token="synthetic-test-token")
        self.seed(live)
        old = equations.add(live, equation_row())
        new = equation_row(id="instrument.linear.v2", status="draft", statement="")
        equations.version(live, "instrument.linear.v1", new)
        self.assertEqual(live.get(old["key"]), old)
        report = equations.where_used(live, new["id"])
        self.assertIn("EQUATION_WITHOUT_WORDS", {row["code"] for row in report["findings"]})

    def test_new_schemas_are_mirrored_and_use_portable_json(self):
        root = Path(__file__).resolve().parents[1]
        for name in ("uriel.record_layout.v1.schema.json", "uriel.record_equation.v1.schema.json"):
            source = (root / "schemas" / name).read_bytes()
            self.assertEqual(source, (root / "src" / "uriel" / "schemas" / name).read_bytes())
            schema = json.loads(source)
            self.assertEqual(schema["type"], "object")
            self.assertIn("kind", schema["required"])


if __name__ == "__main__":
    unittest.main()

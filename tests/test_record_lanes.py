"""Synthetic lane proposals preserve exact notes and bind independent work."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer

from uriel import record_lanes as lanes
from uriel import record_transfer as transfer
from uriel import research_record as rr
from uriel.record_store import (Folder, RecordError, Trilium, canonical, digest,
                                note_body, parse_structured, signature, structured)
from tests.test_research_record import MockETAPI


class RecordLanesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = Folder(self.root / "record")
        self.seed(self.store)

    def source(self, identity, text, store=None):
        store = self.store if store is None else store
        return rr.add_record(store, identity, {"kind": "source", "provenance": "Synthetic fixture " + identity,
                             "original_text": text, "sha256": digest(text)})

    def seed(self, store):
        rr.initialize(store, "synthetic-lanes", "Does the synthetic offset equal five?\n", "evidence-neutral")
        self.source("sample", "synthetic measured offset: 0", store)
        rr.add_record(store, "offset", {"kind": "lead", "idea": "A five-unit synthetic offset", "status": "queued", "owner": "unassigned"})
        lanes.configure(store, "coordinator")
        lanes.add_lane(store, "alpha", {"owner": "researcher", "voice_type": "human", "implication": "Tests the offset prediction."})
        lanes.add_lane(store, "beta", {"owner": "reviewer", "voice_type": "assistant", "implication": "Independently checks the offset."})

    def addition(self, identity="alpha-note", parent="current"):
        return {"key": identity, "parent": parent, "title": "Synthetic result annotation",
                "record": {"kind": "lane-note", "text": "A synthetic null needs a sensitivity audit.",
                           "tag": "inferred", "implication": "A five-unit offset is not yet supported."}}

    def proposal_input(self):
        return {"owner": "researcher", "verdict": "conditional", "basis": ["offset"],
                "assumptions": ["The synthetic instrument has the stated precision."],
                "datapoints": ["sample"], "implication": "Check sensitivity before closing the offset form.",
                "conditions": ["Sensitivity is below five units."], "decider": "Complete the synthetic sensitivity audit.",
                "important": False, "additions": [self.addition()]}

    def change_source(self, identity, text):
        old = self.store.get(identity)
        row = parse_structured(old["content"])
        row.update(original_text=text, sha256=digest(text))
        self.store.update(identity, structured(row), signature(old))

    def complete_runs(self):
        self.source("code-a", "offset = sum(values) / len(values)\n")
        self.source("code-b", "offset = statistics.mean(values)\n")
        self.source("output-a", "Synthetic first computation: offset = 0\n")
        self.source("output-b", "Synthetic independent computation: offset = 0\n")
        for lane, suffix in (("alpha", "a"), ("beta", "b")):
            lanes.add_derivation(self.store, lane + "-run", {
                "lane": lane, "target": "offset", "code": "code-" + suffix,
                "result": "output-" + suffix, "method": "Compute the synthetic arithmetic mean.",
                "independence": "Declared separate implementation before looking at the other output."})

    def crosscheck_input(self):
        return {"derivations": ["alpha-run", "beta-run"], "outcome": "agree",
                "comparison": "Both return zero for the supplied synthetic values.",
                "compared_by": "coordinator", "scope": "Only this synthetic offset fixture."}

    def test_configuration_and_model_are_optional_and_idempotent(self):
        original = self.store.get(lanes.COORDINATION)
        self.assertEqual(lanes.configure(self.store, "coordinator"), original)
        self.assertEqual(parse_structured(self.store.get("alpha")["content"])["model"], None)
        with self.assertRaises(RecordError):
            lanes.configure(self.store, "someone-else")
        self.assertEqual(self.store.get(lanes.COORDINATION), original)
        other = Folder(self.root / "other")
        rr.initialize(other, "other", "Another synthetic question", "exploratory")
        with self.assertRaises(RecordError):
            lanes.add_lane(other, "lane", {"owner": "a", "voice_type": "human", "implication": "Explore."})
        self.source("base-model", "Synthetic constant offset model", other)
        lanes.configure(other, "a", "base-model")
        created = lanes.add_lane(other, "lane", {"owner": "a", "voice_type": "human", "implication": "Explore a rival."})
        self.assertIsNone(parse_structured(created["content"])["model"])

    def test_lane_namespace_and_voice_type_are_checked(self):
        row = {"owner": "third", "voice_type": "assistant", "implication": "A synthetic rival."}
        for identity in ("alpha-child", "../outside", "a" * 49, "question", lanes.COORDINATION):
            with self.subTest(identity=identity), self.assertRaises(RecordError):
                lanes.add_lane(self.store, identity, row)
        with self.assertRaises(RecordError):
            lanes.add_lane(self.store, "gamma", dict(row, owner="researcher"))
        with self.assertRaises(RecordError):
            lanes.add_lane(self.store, "gamma", dict(row, voice_type="authority"))
        with self.assertRaises(RecordError):
            lanes.add_lane(self.store, "gamma", dict(row, model="missing"))
        self.assertIsNone(self.store.get("gamma"))

    def test_proposal_append_only_application_and_replay(self):
        original = self.store.get("current")
        rr.rewrite(self.store, "current", "The author's exact text.\nKeep this punctuation!", signature(original))
        before = self.store.list()
        proposal = lanes.propose(self.store, "alpha", self.proposal_input())
        self.assertEqual(self.store.list(), before)
        result = lanes.apply_proposal(self.store, proposal, "coordinator")
        self.assertEqual(result["created"], ["alpha-note"])
        for identity, note in before.items():
            self.assertEqual(self.store.get(identity), note)
        count = len(self.store.list())
        self.assertEqual(lanes.apply_proposal(self.store, proposal, "coordinator")["status"], "already applied")
        self.assertEqual(len(self.store.list()), count)
        self.assertEqual(lanes.findings(self.store), [])

    def test_only_named_coordinator_may_apply(self):
        proposal = lanes.propose(self.store, "alpha", self.proposal_input())
        before = self.store.list()
        with self.assertRaises(RecordError):
            lanes.apply_proposal(self.store, proposal, "researcher")
        self.assertEqual(self.store.list(), before)

    def test_patch_tampering_stale_question_and_cross_project_are_refused(self):
        proposal = lanes.propose(self.store, "alpha", self.proposal_input())
        changed = copy.deepcopy(proposal)
        changed["additions"][0]["record"]["text"] = "A stronger unreviewed claim."
        with self.assertRaises(RecordError):
            lanes.apply_proposal(self.store, changed, "coordinator")
        changed = copy.deepcopy(proposal)
        changed["project"] = "other"
        changed["sha256"] = digest(canonical({k: v for k, v in changed.items() if k != "sha256"}))
        with self.assertRaises(RecordError):
            lanes.apply_proposal(self.store, changed, "coordinator")
        question = self.store.get("question")
        self.store.update("question", "Changed question", signature(question))
        with self.assertRaises(RecordError):
            lanes.apply_proposal(self.store, proposal, "coordinator")
        self.assertIsNone(self.store.get("alpha-note"))

    def test_fresh_valid_source_bytes_still_invalidate_old_patch(self):
        proposal = lanes.propose(self.store, "alpha", self.proposal_input())
        self.change_source("sample", "A revised, internally valid synthetic source.")
        with self.assertRaisesRegex(RecordError, "changed"):
            lanes.apply_proposal(self.store, proposal, "coordinator")
        self.assertIsNone(self.store.get("alpha-note"))

    def test_recomputed_patch_digest_does_not_bypass_owner_or_create_only_policy(self):
        proposal = lanes.propose(self.store, "alpha", self.proposal_input())
        for field, value in (("owner", "another-owner"), ("verdict", "weak")):
            forged = copy.deepcopy(proposal)
            forged[field] = value
            forged["sha256"] = digest(canonical({k: v for k, v in forged.items() if k != "sha256"}))
            with self.subTest(field=field), self.assertRaises(RecordError):
                lanes.apply_proposal(self.store, forged, "coordinator")
        forged = copy.deepcopy(proposal)
        forged["additions"][0]["record"] = {"kind": "verdict", "verdict": "solid", "target": "offset"}
        forged["sha256"] = digest(canonical({k: v for k, v in forged.items() if k != "sha256"}))
        with self.assertRaises(RecordError):
            lanes.apply_proposal(self.store, forged, "coordinator")
        self.assertIsNone(self.store.get("alpha-note"))

    def test_weak_and_incomplete_conditional_proposals_are_work_not_merges(self):
        for change in ({"verdict": "weak"}, {"conditions": []}, {"decider": " "},
                       {"owner": "someone-else"}, {"datapoints": []}, {"important": "yes"}):
            with self.subTest(change=change), self.assertRaises(RecordError):
                lanes.propose(self.store, "alpha", dict(self.proposal_input(), **change))
        self.assertIsNone(self.store.get("alpha-note"))

    def test_all_additions_validated_before_any_write(self):
        bad = self.addition("alpha-bad")
        bad["record"] = {"kind": "issue", "status": "closed", "verdict": "solid"}
        before = self.store.list()
        with self.assertRaises(RecordError):
            lanes.propose(self.store, "alpha", dict(self.proposal_input(), additions=[self.addition(), bad]))
        self.assertEqual(self.store.list(), before)
        for bad in (self.addition("beta-note"), self.addition("alpha-bad", "missing"),
                    self.addition("alpha-bad", "alpha-bad"), dict(self.addition(), title="two\nlines")):
            with self.subTest(addition=bad), self.assertRaises(RecordError):
                lanes.propose(self.store, "alpha", dict(self.proposal_input(), additions=[bad]))
        with self.assertRaises(RecordError):
            lanes.propose(self.store, "alpha", dict(self.proposal_input(), additions=[self.addition(), self.addition()]))
        self.assertEqual(self.store.list(), before)

    def test_conflicting_late_addition_prevents_partial_write(self):
        data = dict(self.proposal_input(), additions=[self.addition("alpha-first"), self.addition("alpha-second")])
        proposal = lanes.propose(self.store, "alpha", data)
        self.store.create("alpha-second", "Human note", "Preserve my text", "current")
        with self.assertRaises(RecordError):
            lanes.apply_proposal(self.store, proposal, "coordinator")
        self.assertIsNone(self.store.get("alpha-first"))
        self.assertEqual(note_body(self.store.get("alpha-second")["content"]), "Preserve my text")

    def test_nested_additions_and_interrupted_apply_resume(self):
        data = dict(self.proposal_input(), additions=[self.addition("alpha-child", "alpha-parent"), self.addition("alpha-parent")])
        proposal = lanes.propose(self.store, "alpha", data)
        self.assertEqual([a["key"] for a in proposal["additions"]], ["alpha-parent", "alpha-child"])
        create = self.store.create
        def fail_second(identity, *args, **kwargs):
            if identity == "alpha-child":
                raise OSError("Synthetic interrupted write")
            return create(identity, *args, **kwargs)
        with patch.object(self.store, "create", side_effect=fail_second), self.assertRaises(OSError):
            lanes.apply_proposal(self.store, proposal, "coordinator")
        parent = self.store.get("alpha-parent")
        self.assertIsNotNone(parent)
        self.assertIsNone(self.store.get("lane-merge-" + proposal["sha256"]))
        result = lanes.apply_proposal(self.store, proposal, "coordinator")
        self.assertEqual(result["created"], ["alpha-child"])
        self.assertEqual(self.store.get("alpha-parent"), parent)
        self.assertEqual(lanes.findings(self.store), [])

    def test_cycle_and_oversized_patch_are_refused(self):
        a, b = self.addition("alpha-a", "alpha-b"), self.addition("alpha-b", "alpha-a")
        with self.assertRaises(RecordError):
            lanes.propose(self.store, "alpha", dict(self.proposal_input(), additions=[a, b]))
        data = self.proposal_input()
        data["additions"][0]["record"]["text"] = "x" * (lanes.MAX_PATCH_BYTES + 1)
        with self.assertRaisesRegex(RecordError, "4 MiB"):
            lanes.propose(self.store, "alpha", data)

    def test_important_result_needs_completed_separate_rederivations(self):
        with self.assertRaises(RecordError):
            lanes.propose(self.store, "alpha", dict(self.proposal_input(), important=True))
        with self.assertRaises(RecordError):
            lanes.add_crosscheck(self.store, "comparison", self.crosscheck_input())
        self.complete_runs()
        result = lanes.add_crosscheck(self.store, "comparison", self.crosscheck_input())
        row = parse_structured(result["content"])
        self.assertEqual(row["independence_status"], "declared")
        inputs = dict(self.proposal_input(), important=True, crosscheck="comparison",
                      datapoints=["output-a", "output-b"], verdict="solid", conditions=[], decider="")
        proposal = lanes.propose(self.store, "alpha", inputs)
        self.assertIn("code-a", proposal["bindings"])
        lanes.apply_proposal(self.store, proposal, "coordinator")
        self.assertEqual(lanes.findings(self.store), [])

    def test_crosscheck_cannot_reuse_owner_code_or_output(self):
        self.complete_runs()
        second = {"lane": "alpha", "target": "offset", "code": "code-b", "result": "output-b",
                  "method": "Second method", "independence": "Declared independent."}
        lanes.add_derivation(self.store, "alpha-second", second)
        with self.assertRaisesRegex(RecordError, "different owners"):
            lanes.add_crosscheck(self.store, "same-owner", dict(self.crosscheck_input(), derivations=["alpha-run", "alpha-second"]))
        for name, fields in (("same-code", {"code": "code-a"}), ("same-output", {"result": "output-a"})):
            lanes.add_derivation(self.store, "beta-" + name, dict(second, lane="beta", **fields))
            with self.subTest(name=name), self.assertRaises(RecordError):
                lanes.add_crosscheck(self.store, name, dict(self.crosscheck_input(), derivations=["alpha-run", "beta-" + name]))
        with self.assertRaises(RecordError):
            lanes.add_crosscheck(self.store, "one-run", dict(self.crosscheck_input(), derivations=["alpha-run"]))

    def test_crosscheck_disagreement_stays_conditional_and_relevant(self):
        self.complete_runs()
        lanes.add_crosscheck(self.store, "comparison", dict(self.crosscheck_input(), outcome="disagree"))
        inputs = dict(self.proposal_input(), important=True, crosscheck="comparison", datapoints=["output-a", "output-b"])
        self.assertEqual(lanes.propose(self.store, "alpha", inputs)["verdict"], "conditional")
        with self.assertRaises(RecordError):
            lanes.propose(self.store, "alpha", dict(inputs, verdict="solid"))
        with self.assertRaises(RecordError):
            lanes.propose(self.store, "alpha", dict(inputs, datapoints=["sample"]))
        with self.assertRaises(RecordError):
            lanes.propose(self.store, "alpha", dict(inputs, basis=["sample"]))
        self.assertTrue(any(f["code"] == "CROSSCHECK_UNRESOLVED" for f in lanes.findings(self.store)))

    def test_comparison_cannot_precede_completion(self):
        self.complete_runs()
        before = self.store.list()
        with patch.object(rr, "now", return_value="2000-01-01T00:00:00+00:00"), self.assertRaises(RecordError):
            lanes.add_crosscheck(self.store, "comparison", self.crosscheck_input())
        self.assertEqual(self.store.list(), before)

    def test_generic_record_add_dispatches_dedicated_crosscheck_validation(self):
        self.complete_runs()
        note = rr.add_record(self.store, "comparison", dict(self.crosscheck_input(), kind="crosscheck"))
        self.assertEqual(parse_structured(note["content"])["kind"], "crosscheck")
        with self.assertRaises(RecordError):
            rr.add_record(self.store, "unsafe", {"kind": "derivation", "lane": "alpha"})

    def test_changed_code_record_invalidates_frozen_work(self):
        self.complete_runs()
        lanes.add_crosscheck(self.store, "comparison", self.crosscheck_input())
        # Alter source metadata while leaving exact code bytes and raw hash intact.
        old = self.store.get("code-a")
        row = parse_structured(old["content"])
        row["provenance"] = "Different provenance"
        self.store.update("code-a", structured(row), signature(old))
        with self.assertRaises(RecordError):
            lanes.validate_crosscheck(self.store, "comparison")
        keys = {f["key"] for f in lanes.findings(self.store)}
        self.assertTrue({"alpha-run", "comparison"} <= keys)

    def test_datapoint_source_drift_prevents_new_or_old_proposal(self):
        from uriel import record_method
        record_method.add_record(self.store, "point", {"kind": "datapoint", "statement": "Synthetic offset",
            "source": "sample", "locator": "single supplied measurement", "unit": "unit", "uncertainty": "1 unit",
            "tag": "observed", "source_kind": "raw", "processing": [], "value": 0})
        inputs = dict(self.proposal_input(), datapoints=["point"])
        proposal = lanes.propose(self.store, "alpha", inputs)
        self.assertIn("sample", proposal["bindings"])
        self.change_source("sample", "A newly valid but different synthetic source.")
        with self.assertRaises(RecordError):
            lanes.propose(self.store, "alpha", inputs)
        with self.assertRaises(RecordError):
            lanes.apply_proposal(self.store, proposal, "coordinator")

    def test_deleted_applied_annotation_is_reported_not_silently_recreated(self):
        proposal = lanes.propose(self.store, "alpha", self.proposal_input())
        lanes.apply_proposal(self.store, proposal, "coordinator")
        path = self.root / "record" / self.store.get("alpha-note")["locator"]
        path.unlink()
        with self.assertRaisesRegex(RecordError, "missing additions"):
            lanes.apply_proposal(self.store, proposal, "coordinator")
        self.assertTrue(lanes.findings(self.store))
        self.assertFalse(path.exists())

    def test_mock_etapi_uses_same_append_only_contract(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), MockETAPI)
        server.notes, server.content, server.attachments, server.blobs, server.revisions = {}, {}, {}, {}, []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        store = Trilium("http://127.0.0.1:" + str(server.server_port), "synthetic-lanes", token="synthetic-test-token")
        self.seed(store)
        before = store.get("question")
        proposal = lanes.propose(store, "alpha", self.proposal_input())
        self.assertEqual(lanes.apply_proposal(store, proposal, "coordinator")["status"], "applied")
        self.assertEqual(lanes.apply_proposal(store, proposal, "coordinator")["status"], "already applied")
        self.assertEqual(store.get("question"), before)
        self.assertEqual(server.revisions, [])

    def test_folder_to_trilium_preserves_nested_and_project_children(self):
        data = dict(self.proposal_input(), additions=[self.addition("alpha-child", "alpha-parent"),
                    self.addition("alpha-parent"), self.addition("alpha-root", "project")])
        proposal = lanes.propose(self.store, "alpha", data)
        lanes.apply_proposal(self.store, proposal, "coordinator")
        archive = self.root / "lanes.zip"
        transfer.export_zip(self.store, archive)
        server = ThreadingHTTPServer(("127.0.0.1", 0), MockETAPI)
        server.notes, server.content, server.attachments, server.blobs, server.revisions = {}, {}, {}, {}, []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        live = Trilium("http://127.0.0.1:" + str(server.server_port), "synthetic-lanes", token="synthetic-test-token")
        transfer.import_zip(live, archive)
        self.assertEqual(live.get("alpha-child")["parents"], [live.id("alpha-parent")])
        self.assertEqual(live.get("alpha-parent")["parents"], [live.id("current")])
        self.assertEqual(live.get("alpha-root")["parents"], [live.id("project")])
        self.assertEqual({k: v["content"] for k, v in self.store.list().items()},
                         {k: v["content"] for k, v in live.list().items()})
        self.assertEqual(lanes.findings(live), [])
        self.assertTrue(all(r["status"] == "already present" for r in transfer.import_zip(live, archive)))
        restored_archive = self.root / "remote-lanes.zip"
        transfer.export_zip(live, restored_archive)
        restored = Folder(self.root / "restored")
        transfer.import_zip(restored, restored_archive)
        self.assertEqual(lanes.findings(restored), [])


if __name__ == "__main__":
    unittest.main()

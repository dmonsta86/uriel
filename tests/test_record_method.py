"""Synthetic method lifecycle, refusal and CLI regression tests."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import threading
import unittest
import zipfile
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

from uriel import record_issues as issues
from uriel import record_layout as layout
from uriel import record_method as method
from uriel import record_transfer as transfer
from uriel import research_record as rr
from uriel.cli import main
from uriel.record_store import Folder, Trilium, RecordError, canonical, digest, note_body, parse_structured, signature, structured
from tests.test_research_record import MockETAPI


class RecordMethodTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = Folder(self.root / "record")
        rr.initialize(self.store, "synthetic", "Does the simulated instrument have an offset?\r\n", "evidence-neutral")
        self.seed(self.store)

    def seed(self, store):
        rr.add_record(store, "raw", {"kind": "source", "provenance": "Synthetic fixture only",
                                    "original_text": "input,output\n0,0\n1,1\n", "sha256": digest("input,output\n0,0\n1,1\n")})
        rr.add_record(store, "offset", {"kind": "lead", "idea": "five-unit simulated offset",
                                       "status": "queued", "owner": "analyst"})

    def point(self, **changes):
        row = {"kind": "datapoint", "statement": "The synthetic zero-input output is zero.",
               "tag": "observed", "source": "raw", "source_kind": "raw", "locator": "CSV row 2 output",
               "processing": [], "value": 0, "unit": "V", "uncertainty": "Synthetic one-unit sensitivity"}
        row.update(changes)
        return row

    def issue(self, **changes):
        row = {"kind": "issue", "issue": "Which synthetic mechanism explains the offset?",
               "raised_by": "reader", "date": "2026-12-01", "stage": "measurement", "status": "open",
               "verdict": "weak", "evidence_path": ["raw"], "carrier": "simulated instrument",
               "decider": "Compare zero-input output at higher sensitivity.",
               "predicted_size": {"value": 5, "unit": "V"}, "next_mechanism": "test gain"}
        row.update(changes)
        return row

    def verdict(self, verdict="solid", target="offset", **changes):
        row = {"kind": "verdict", "target": target, "verdict": verdict,
               "scope": "This synthetic fixture and the declared resolution only.",
               "reason": "Comparison against the fixture's declared values.", "basis": ["raw"],
               "attacks": [{"test": "raw", "outcome": "failed" if verdict == "wrong" else "survived",
                            "reason": "Synthetic control comparison."}], "conditions": []}
        if verdict in ("weak", "conditional"):
            row["decider"] = "An independently calibrated zero-input test."
        if verdict == "conditional":
            row["conditions"] = ["The calibration remains constant."]
        row.update(changes)
        return row

    def add(self, identity, row, store=None):
        return parse_structured(rr.add_record(store or self.store, identity, row)["content"])

    def call(self, args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = main(["--json"] + args)
        return code, json.loads(output.getvalue())

    def test_claim_tag_maps_existing_label_without_promoting_it(self):
        fields = {"direct observation": {"instrument": "synthetic", "uncertainty": "one unit"},
                  "derived statement": {"theorem": "addition", "premises": ["synthetic input"]},
                  "empirically tested law": {"tested_range": "fixture only"},
                  "chosen model or approximation": {"assumptions": ["constant offset"]},
                  "hypothesis or analogy": {"hypothesis": "offset exists"}, "unknown": {"reason": "unmeasured"}}
        for number, (label, tag) in enumerate(method.LABEL_TAGS.items()):
            with self.subTest(label=label):
                row = self.add("claim-" + str(number), dict(kind="claim", statement="Synthetic claim", label=label,
                                                          evidence=["raw"], **fields[label]))
                self.assertEqual(row["tag"], tag)
        with self.assertRaises(RecordError):
            self.add("bad-tag", dict(kind="claim", statement="Synthetic assumption", label="unknown", reason="unknown", tag="observed"))

    def test_historical_untagged_claim_remains_visible_work(self):
        self.store.create("old-claim", "Historical claim", structured({"kind": "claim", "statement": "Synthetic",
                          "label": "direct observation", "instrument": "fixture", "uncertainty": "1 V"}), "manuscript")
        self.assertIn("CLAIM_TAG_REQUIRED", {f["code"] for f in method.findings(self.store)})

    def test_datapoint_preserves_provenance_processing_and_binding(self):
        row = self.add("point", self.point(processing=["Read CSV as UTF-8.", "Select zero-input row without rounding."]))
        self.assertEqual(row["processing"], ["Read CSV as UTF-8.", "Select zero-input row without rounding."])
        self.assertEqual(row["source_sha256"], rr.obj(self.store, "raw")["sha256"])
        self.assertEqual(row["bindings"]["raw"], self.store.get("raw")["sha256"])
        method.validate_existing(self.store, "point", row)
        self.assertFalse(row["clean_negative"])

    def test_datapoint_invalid_fields_refuse_before_writes(self):
        cases = [{"value": True}, {"value": float("nan")}, {"processing": "not a step list"},
                 {"source": "offset"}, {"source_kind": "conclusion", "tag": "observed"},
                 {"locator": " "}, {"null": "yes"}, {"unit": ""}, {"tag": "certain"}]
        before = self.store.list()
        for bad in cases:
            with self.subTest(bad=bad), self.assertRaises((RecordError, ValueError)):
                self.add("invalid-point", self.point(**bad))
        self.assertEqual(before, self.store.list())

    def test_null_has_scope_size_sensitivity_and_next_mechanism(self):
        null = self.point(null=True, scope="Zero input only", predicted_size=5, sensitivity=6,
                          sensitivity_basis="Declared simulation resolution", next_mechanism="Use a finer simulated resolution.")
        row = self.add("underpowered", null)
        self.assertFalse(row["could_detect"])
        self.assertFalse(row["clean_negative"])
        self.assertIn("NULL_UNDERPOWERED", {f["code"] for f in method.findings(self.store)})
        for field in ("scope", "predicted_size", "sensitivity", "sensitivity_basis", "next_mechanism"):
            bad = dict(null)
            del bad[field]
            with self.subTest(field=field), self.assertRaises(RecordError):
                self.add("missing-null-field", bad)

    def audited_result(self, store):
        rr.freeze(store, "prediction", {"lead": "offset", "hypothesis": "five-unit offset",
                  "control_source": "raw", "control_result": "zero offset", "effect_size": 5,
                  "effect_derivation": "Synthetic fixture setting", "unit": "V", "acceptance_criteria": "Zero within one unit"})
        return rr.add_result(store, "result", {"lead": "offset", "source": "raw", "result": "zero", "unit": "V",
                  "mode": "evidence-neutral", "prediction": "prediction", "observed_at": datetime.now(timezone.utc).isoformat(),
                  "null": True, "effect_estimate": 0, "sensitivity": 1, "sensitivity_basis": "Synthetic precision",
                  "control_reproduced": True, "control_evidence": "raw", "acceptance_met": True,
                  "acceptance_evidence": "zero offset", "audit": {field: {"pass": True, "reason": "Synthetic fixture"} for field in rr.AUDIT}})

    def test_clean_negative_remains_a_datapoint_and_resolves_legacy_null_gap(self):
        self.audited_result(self.store)
        before = self.store.get("result")["content"]
        self.assertIn("NULL_SCOPE_REQUIRED", {f["code"] for f in method.findings(self.store)})
        row = self.add("clean-negative", self.point(null=True, scope="Synthetic zero-input test", predicted_size=5,
                       sensitivity=1, sensitivity_basis="Synthetic precision", next_mechanism="test gain", result="result"))
        self.assertTrue(row["could_detect"])
        self.assertTrue(row["clean_negative"])
        self.assertNotIn("NULL_SCOPE_REQUIRED", {f["code"] for f in method.findings(self.store)})
        self.assertEqual(self.store.get("result")["content"], before)
        with self.assertRaises(RecordError):
            self.add("mismatched-null", dict(row, value=2))

    def test_causal_directions_are_separate_and_loop_needs_experiment(self):
        self.add("point-a", self.point())
        self.add("point-b", self.point(value=1, locator="CSV row 3 output"))
        direction = {"status": "supported", "evidence": ["raw"], "timing": "Synthetic input precedes output",
                     "controls": "Zero-input control", "measured_energies": "Not applicable to this numerical fixture"}
        row = {"kind": "causal-link", "cause": "point-a", "effect": "point-b", "forward": direction,
               "reverse": dict(direction, status="unresolved", evidence=[]), "loop": False}
        self.add("one-direction", row)
        for bad in ({"reverse": None}, {"effect": "point-a"}, {"loop": True}, {"reverse": direction}):
            with self.subTest(bad=bad), self.assertRaises(RecordError):
                self.add("bad-link", dict(row, **bad))
        loop = self.add("feedback", dict(row, reverse=direction, loop=True,
                                        natural_experiment="Intervene on one simulated input while holding the other fixed."))
        self.assertTrue(loop["loop"])

    def test_final_verdicts_need_scoped_recorded_attacks(self):
        for verdict in method.FINAL_VERDICTS:
            with self.subTest(verdict=verdict):
                row = self.add("verdict-" + verdict, self.verdict(verdict))
                self.assertEqual(row["verdict"], verdict)
                for missing in ("scope", "reason", "basis", "attacks"):
                    bad = self.verdict(verdict)
                    del bad[missing]
                    with self.assertRaises(RecordError):
                        self.add("incomplete-verdict", bad)
        with self.assertRaises(RecordError):
            self.add("false-solid", self.verdict(attacks=[{"test": "raw", "outcome": "inconclusive", "reason": "No distinction"}]))
        with self.assertRaises(RecordError):
            self.add("false-conditional", self.verdict("conditional", conditions=[]))

    def test_weak_verdict_cannot_support_a_rung_or_close_issue(self):
        self.add("problem", self.issue())
        self.add("weak", self.verdict("weak", "problem", basis=[], attacks=[]))
        with self.assertRaises(RecordError):
            issues.close(self.store, "problem", "weak")
        with self.assertRaises(RecordError):
            self.add("built-on-guess", self.verdict(depends_on=["weak"]))
        self.assertIn("WEAK_VERDICT", {f["code"] for f in method.findings(self.store)})
        self.add("resolved", self.verdict("conditional", "problem", supersedes="weak"))
        self.assertNotIn("WEAK_VERDICT", {f["code"] for f in method.findings(self.store)})

    def test_wrong_as_built_retains_umbrella_and_next_mechanism(self):
        self.add("problem", self.issue())
        original = self.store.get("problem")["content"]
        self.add("wrong-v1", self.verdict("wrong", "problem", wrong_as_built=True,
                                          version="offset.v1", next_mechanism="test gain"))
        state = issues.close(self.store, "problem", "wrong-v1")
        self.assertEqual(state["status"], "open")
        self.assertEqual(state["next_mechanism"], "test gain")
        self.assertEqual(len(issues.list_issues(self.store)["issues"]), 1)
        self.assertEqual(self.store.get("problem")["content"], original)
        with self.assertRaises(RecordError):
            self.add("abandoned", self.verdict("wrong", "problem", wrong_as_built=True, version="v2"))
        with self.assertRaises(RecordError):
            issues.close(self.store, "problem", "wrong-v1", whole_issue=True, reason="Unjustified scope expansion")

    def test_explicit_whole_issue_closure_and_reopen_preserve_history(self):
        self.add("problem", self.issue())
        self.add("closed-verdict", self.verdict("wrong", "problem", wrong_as_built=True,
                                               version="offset.v1", whole_issue_closed=True,
                                               closure_reason="Question concerned exactly this synthetic version."))
        with self.assertRaises(RecordError):
            issues.close(self.store, "problem", "closed-verdict", whole_issue=True)
        closed = issues.close(self.store, "problem", "closed-verdict", whole_issue=True, reason="Reviewed the exact issue scope.")
        self.assertEqual(closed["status"], "closed")
        self.assertEqual(issues.list_issues(self.store)["issues"], [])
        reopened = issues.reopen(self.store, "problem", "A newly recorded condition needs another test.")
        self.assertEqual(reopened["status"], "open")
        self.assertEqual(len(reopened["history"]), 2)

    def test_conditional_closure_exposes_conditions_and_decider(self):
        self.add("problem", self.issue())
        self.add("conditional", self.verdict("conditional", "problem"))
        closed = issues.close(self.store, "problem", "conditional")
        self.assertEqual(closed["status"], "closed")
        self.assertTrue(closed["conditions"])
        self.assertIn("calibrated", closed["decider"])

    def test_issue_requires_context_date_and_explicit_size_unknown(self):
        for changes in ({"date": "yesterday"}, {"date": "2026-02-30"}, {"stage": ""},
                        {"status": "closed"}, {"predicted_size": True}, {"predicted_size": {"value": False, "unit": "V"}}):
            with self.subTest(changes=changes), self.assertRaises(RecordError):
                self.add("bad-issue", self.issue(**changes))
        self.add("unknown-size", self.issue(predicted_size={"unknown": "Need instrument calibration."}))

    def test_context_uses_optional_layout_and_both_directions_support_cells(self):
        layout.layout(self.store, ["measurement"], ["instrument"])
        self.add("problem", self.issue(actor="instrument"))
        with self.assertRaises(RecordError):
            self.add("unknown-stage", self.issue(stage="missing"))
        self.assertIn("problem", {r["key"] for r in layout.where(self.store, "instrument")["records"]})

    def test_next_and_check_before_push_surface_deterministic_work(self):
        self.add("problem", self.issue())
        self.add("weak", self.verdict("weak", basis=[], attacks=[]))
        first = method.next_step(self.store)
        second = method.next_step(self.store)
        self.assertEqual(first, second)
        self.assertEqual({"OPEN_ISSUE", "WEAK_VERDICT"}, {f["code"] for f in first["method_findings"]})
        duplicate = rr.check_before_push(self.store, "a completely different idea")
        self.assertTrue(duplicate["work_remaining"])
        self.assertEqual(first["method_findings"], duplicate["method_findings"])

    def test_pre_submission_method_check_cannot_hide_open_issue(self):
        self.add("problem", self.issue())
        checklist = transfer.checklist(self.store, "pre-submission")
        self.assertTrue(any(c["check"] == "method: OPEN_ISSUE: problem" and not c["passed"] for c in checklist["checks"]))

    def test_nested_tree_zip_roundtrip_keeps_parent_relationships(self):
        layout.layout(self.store, ["measurement"], ["instrument"])
        self.add("problem", self.issue())
        self.add("conditional", self.verdict("conditional", "problem"))
        issues.close(self.store, "problem", "conditional")
        archive = self.root / "record.zip"
        transfer.export_zip(self.store, archive)
        clone = Folder(self.root / "clone")
        transfer.import_zip(clone, archive)
        cell = clone.get(layout.cell_key("measurement", "instrument"))
        self.assertEqual(Path(cell["locator"]).parent.name, "stage-measurement")
        self.assertEqual(issues.list_issues(clone)["issues"], [])
        self.assertEqual(note_body(clone.get("question")["content"]), "Does the simulated instrument have an offset?\r\n")
        self.assertTrue(transfer.verify(clone)["verified"])
        self.assertTrue(all(r["status"] == "already present" for r in transfer.import_zip(clone, archive)))

    def test_zip_missing_parent_or_cycle_refuses_before_import(self):
        layout.layout(self.store, ["measurement"], ["instrument"])
        archive = self.root / "record.zip"
        transfer.export_zip(self.store, archive)
        for parent in ("missing-parent", "stage-measurement"):
            with self.subTest(parent=parent):
                tampered = self.root / (parent + ".zip")
                with zipfile.ZipFile(archive) as source, zipfile.ZipFile(tampered, "w") as out:
                    manifest = json.loads(source.read("manifest.json"))
                    for row in manifest["notes"]:
                        if row["key"] == "method-layout":
                            row["parent"] = parent
                    for name in source.namelist():
                        out.writestr(name, canonical(manifest) if name == "manifest.json" else source.read(name))
                clone = Folder(self.root / ("clone-" + parent))
                with self.assertRaises(RecordError):
                    transfer.import_zip(clone, tampered)
                self.assertEqual(clone.list(), {})

    def test_nested_parent_symlink_cannot_write_outside_folder(self):
        other = self.root / "outside"
        other.mkdir()
        layout.layout(self.store, ["measurement"], ["instrument"])
        parent = self.store.get("stage-measurement")
        child_dir = (self.store.root / parent["locator"]).parent / "stage-measurement"
        for path in child_dir.glob("*.md"):
            path.unlink()
        child_dir.rmdir()
        try:
            child_dir.symlink_to(other, target_is_directory=True)
        except OSError:
            self.skipTest("Directory symlinks unavailable on this platform")
        with self.assertRaises(RecordError):
            self.store.create("outside-attempt", "Synthetic", "text", "stage-measurement")
        self.assertEqual(list(other.iterdir()), [])

    def test_cli_issues_next_where_and_strict_json(self):
        issue_file = self.root / "issue.json"
        issue_file.write_text(json.dumps(self.issue()), encoding="utf-8")
        folder = ["--folder", str(self.store.root)]
        code, _ = self.call(["issues", "add", "problem", "--file", str(issue_file)] + folder)
        self.assertEqual(code, 0)
        code, out = self.call(["issues"] + folder)
        self.assertEqual(code, 0)
        self.assertEqual(out["result"]["issues"][0]["id"], "problem")
        code, out = self.call(["next"] + folder)
        self.assertEqual(code, 0)
        self.assertEqual(out["result"]["next_action"]["code"], "OPEN_ISSUE")
        code, _ = self.call(["next", "--prompt", "next.md"] + folder)
        self.assertEqual(code, 0)
        code, _ = self.call(["next", "--prompt", "next.md"] + folder)
        self.assertEqual(code, 2)
        code, _ = self.call(["next", "--prompt", "../escape.md"] + folder)
        self.assertEqual(code, 2)
        issue_file.write_text('{"kind":"issue","kind":"source"}', encoding="utf-8")
        code, _ = self.call(["issues", "add", "bad", "--file", str(issue_file)] + folder)
        self.assertEqual(code, 2)
        self.assertIsNone(self.store.get("bad"))

    def test_read_only_next_does_not_create_a_missing_folder(self):
        target = self.root / "missing-record"
        code, _ = self.call(["next", "--folder", str(target)])
        self.assertEqual(code, 2)
        self.assertFalse(target.exists())

    def test_method_cycle_on_mock_etapi_keeps_author_text(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), MockETAPI)
        server.notes, server.content, server.attachments, server.blobs, server.revisions = {}, {}, {}, {}, []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        live = Trilium("http://127.0.0.1:" + str(server.server_port), "synthetic", token="synthetic-test-token")
        rr.initialize(live, "synthetic", "Author's exact question\r\n", "evidence-neutral")
        self.seed(live)
        author = live.get("question")["content"]
        layout.layout(live, ["measurement"], ["instrument"])
        self.add("problem", self.issue(actor="instrument"), live)
        self.add("conditional", self.verdict("conditional", "problem"), live)
        self.assertEqual(issues.close(live, "problem", "conditional")["status"], "closed")
        self.assertEqual(issues.reopen(live, "problem", "New condition")["status"], "open")
        self.assertEqual(live.get("question")["content"], author)
        archive = self.root / "remote.zip"
        transfer.export_zip(live, archive)
        clone = Folder(self.root / "remote-copy")
        transfer.import_zip(clone, archive)
        self.assertEqual(issues.list_issues(clone)["issues"][0]["status"], "open")


if __name__ == "__main__":
    unittest.main()

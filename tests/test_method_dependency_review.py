"""Independent regressions for stale premises and issue-closure integrity."""
from __future__ import annotations

import copy
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from uriel import record_issues as issues
from uriel import record_method as method
from uriel import research_record as rr
from uriel.record_store import (
    Folder, RecordError, canonical, digest, note_body, signature, structured,
)


class MethodDependencyReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = Folder(Path(temporary.name) / "record")
        self.question = "Which mechanism fits this synthetic fixture?\nKeep this wording.\n"
        rr.initialize(self.store, "synthetic-review", self.question, "evidence-neutral")
        rr.rewrite(self.store, "current", "Author's synthetic working picture.\n",
                   signature(self.store.get("current")))
        self.add_source("source-a", "0")
        self.add_source("source-b", "independent control")
        self.add_point("point-a", "source-a")
        self.add_issue("issue-a")

    def add_source(self, identity, value):
        rr.add_record(self.store, identity, {
            "kind": "source", "provenance": "Synthetic teaching fixture",
            "original_text": value, "sha256": digest(value),
        })

    def add_point(self, identity, source, value=0):
        return method.add_record(self.store, identity, {
            "kind": "datapoint", "statement": "Synthetic value copied from the held source",
            "tag": "observed", "source": source, "source_kind": "raw",
            "locator": "whole source", "processing": [], "value": value,
            "unit": "1", "uncertainty": "Exact synthetic fixture",
        })

    def add_issue(self, identity, evidence_path=None):
        return method.add_record(self.store, identity, {
            "kind": "issue", "issue": "Which declared synthetic response applies?",
            "raised_by": "reviewer", "date": "2000-01-01", "stage": "synthetic-test",
            "evidence_path": [] if evidence_path is None else evidence_path,
            "carrier": "reviewer", "decider": "Inspect the held source",
            "predicted_size": {"value": 1, "unit": "1"}, "next_mechanism": "",
        })

    def add_verdict(self, identity, target="issue-a", basis=None, depends_on=None, supersedes=None):
        evidence = ["point-a"] if basis is None else basis
        row = {
            "kind": "verdict", "target": target, "verdict": "solid",
            "scope": "This synthetic fixture only", "reason": "The recorded fixture matches",
            "basis": evidence, "attacks": [
                {"test": evidence[0], "outcome": "survived", "reason": "Synthetic control checked"},
            ], "depends_on": [] if depends_on is None else depends_on,
        }
        if supersedes is not None:
            row["supersedes"] = supersedes
        return method.add_record(self.store, identity, row)

    def replace_row(self, identity, row):
        """Simulate a deliberate external edit while preserving valid JSON."""
        return self.store.update(identity, structured(row), signature(self.store.get(identity)))

    def change_source(self):
        # The new source is self-consistent, so checking its own digest alone
        # cannot reveal that old datapoints were obtained from different bytes.
        self.replace_row("source-a", {
            "kind": "source", "provenance": "Synthetic fixture revised after analysis",
            "original_text": "1", "sha256": digest("1"),
        })

    def state(self, identity):
        return next(row for row in issues.list_issues(self.store, include_closed=True)["issues"]
                    if row["key"] == identity)

    def test_changed_source_invalidates_datapoint_verdict_and_issue_closure(self):
        self.add_verdict("answer-a")
        issues.close(self.store, "issue-a", "answer-a")
        self.assertEqual(self.state("issue-a")["status"], "closed")

        self.change_source()

        with self.assertRaises(RecordError):
            method.validate_existing(self.store, "answer-a", rr.obj(self.store, "answer-a"))
        current = self.state("issue-a")
        self.assertEqual(current["status"], "open")
        self.assertTrue(current.get("history_error"))
        self.assertIn("issue-a", [row["key"] for row in issues.list_issues(self.store)["issues"]])
        found = {row["key"] for row in method.local_findings(self.store)
                 if row["code"] == "METHOD_RECORD_INVALID"}
        self.assertTrue({"point-a", "answer-a"} <= found)

    def test_invalid_premise_propagates_to_independent_basis_verdict(self):
        self.add_verdict("premise")
        self.add_issue("issue-b")
        self.add_verdict("answer-b", target="issue-b", basis=["source-b"], depends_on=["premise"])
        issues.close(self.store, "issue-b", "answer-b")

        self.change_source()

        # answer-b's own evidence is unchanged. Only its premise became stale.
        self.assertEqual(rr.obj(self.store, "source-b")["sha256"], digest("independent control"))
        with self.assertRaises(RecordError):
            method.validate_existing(self.store, "answer-b", rr.obj(self.store, "answer-b"))
        self.assertEqual(self.state("issue-b")["status"], "open")
        self.assertTrue(self.state("issue-b").get("history_error"))

    def test_legacy_result_source_is_bound_when_used_by_new_verdict(self):
        rr.add_record(self.store, "legacy-lead", {
            "kind": "lead", "idea": "Synthetic response", "owner": "reviewer", "status": "queued",
        })
        rr.add_result(self.store, "legacy-result", {
            "lead": "legacy-lead", "source": "source-a", "result": "Synthetic value zero",
            "unit": "1", "mode": "evidence-neutral", "null": False, "effect_estimate": 0,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        })
        self.add_verdict("legacy-answer", basis=["legacy-result"])
        issues.close(self.store, "issue-a", "legacy-answer")

        self.change_source()

        self.assertTrue(rr.valid_result(rr.obj(self.store, "legacy-result")))
        with self.assertRaises(RecordError):
            method.validate_existing(self.store, "legacy-answer", rr.obj(self.store, "legacy-answer"))
        self.assertEqual(self.state("issue-a")["status"], "open")

    def test_malformed_self_and_pair_bindings_refuse_without_recursion_error(self):
        original = copy.deepcopy(rr.obj(self.store, "point-a"))
        for references in ({"point-a": "0" * 64}, {"point-b": "0" * 64}):
            with self.subTest(references=references):
                if "point-b" in references and not self.store.get("point-b"):
                    self.add_point("point-b", "source-b")
                    other = rr.obj(self.store, "point-b")
                    other["bindings"]["point-a"] = "0" * 64
                    other.pop("record_sha256")
                    other["record_sha256"] = digest(canonical(other))
                    self.replace_row("point-b", other)
                damaged = copy.deepcopy(original)
                damaged["bindings"].update(references)
                damaged.pop("record_sha256")
                damaged["record_sha256"] = digest(canonical(damaged))
                self.replace_row("point-a", damaged)
                with self.assertRaises(RecordError):
                    method.validate_existing(self.store, "point-a", rr.obj(self.store, "point-a"))

    def test_stale_closure_reopens_and_accepts_fresh_verdict_without_losing_history(self):
        self.add_issue("historical-issue", evidence_path=["source-a"])
        self.add_verdict("historical-answer", target="historical-issue")
        closed = issues.close(self.store, "historical-issue", "historical-answer")
        historical_keys = ["historical-issue", "historical-answer"] + closed["history"]
        retained = {key: self.store.get(key)["content"] for key in historical_keys}

        self.change_source()
        self.assertEqual(self.state("historical-issue")["status"], "open")
        reopened = issues.reopen(self.store, "historical-issue", "Source changed; review the original closure.")
        self.assertEqual(reopened["status"], "open")
        self.add_point("point-revised", "source-a", value=1)
        self.add_verdict("revised-answer", target="historical-issue", basis=["point-revised"],
                         supersedes="historical-answer")
        corrected = issues.close(self.store, "historical-issue", "revised-answer")

        self.assertEqual(corrected["status"], "closed")
        self.assertEqual(corrected["verdict_record"], "revised-answer")
        self.assertEqual(len(corrected["history"]), 3)
        self.assertFalse(self.state("historical-issue").get("history_error"))
        self.assertEqual(retained, {key: self.store.get(key)["content"] for key in historical_keys})

    def test_superseded_closure_can_be_explicitly_reopened_and_reclosed(self):
        self.add_verdict("old-answer")
        issues.close(self.store, "issue-a", "old-answer")
        self.add_verdict("new-answer", basis=["source-b"], supersedes="old-answer")
        self.assertEqual(self.state("issue-a")["status"], "open")

        issues.reopen(self.store, "issue-a", "Review the replacement judgment.")
        closed = issues.close(self.store, "issue-a", "new-answer")

        self.assertEqual(closed["status"], "closed")
        self.assertEqual(closed["verdict_record"], "new-answer")
        self.assertEqual(len(closed["history"]), 3)

    def test_superseding_first_rung_invalidates_two_dependent_rungs(self):
        self.add_verdict("rung-one")
        self.add_issue("issue-b")
        self.add_issue("issue-c")
        self.add_verdict("rung-two", target="issue-b", basis=["source-b"], depends_on=["rung-one"])
        self.add_verdict("rung-three", target="issue-c", basis=["source-b"], depends_on=["rung-two"])
        issues.close(self.store, "issue-c", "rung-three")

        self.add_verdict("revised-premise", basis=["source-b"], supersedes="rung-one")

        for identity in ("rung-two", "rung-three"):
            with self.subTest(identity=identity):
                with self.assertRaises(RecordError):
                    method.validate_existing(self.store, identity, rr.obj(self.store, identity))
        self.assertEqual(self.state("issue-c")["status"], "open")
        self.assertTrue(self.state("issue-c").get("history_error"))

    def test_malformed_closure_event_remains_visible_as_open(self):
        self.add_verdict("answer-a")
        closed = issues.close(self.store, "issue-a", "answer-a")
        event_key = closed["history"][-1]
        original = rr.obj(self.store, event_key)
        mutations = ({"sequence": True}, {"whole_issue": "yes"}, {"schema": "unknown"})
        for update in mutations:
            with self.subTest(update=update):
                event = dict(original, **update)
                event.pop("record_sha256")
                event["record_sha256"] = digest(canonical(event))
                self.replace_row(event_key, event)
                state = self.state("issue-a")
                self.assertEqual(state["status"], "open")
                self.assertTrue(state.get("history_error"))

    def test_dependency_review_preserves_author_text_and_history(self):
        self.add_verdict("answer-a")
        closed = issues.close(self.store, "issue-a", "answer-a")
        self.change_source()
        before = {key: note["content"] for key, note in self.store.list().items()}

        method.local_findings(self.store)
        issues.list_issues(self.store)

        after = {key: note["content"] for key, note in self.store.list().items()}
        self.assertEqual(before, after)
        self.assertEqual(note_body(self.store.get("question")["content"]), self.question)
        self.assertEqual(note_body(self.store.get("current")["content"]), "Author's synthetic working picture.\n")
        self.assertTrue(all(self.store.get(key) for key in closed["history"]))


if __name__ == "__main__":
    unittest.main()

"""Editor schemas describe normalized method notes without runtime dependencies."""
from __future__ import annotations

import copy
import json
import math
import re
import tempfile
import unittest
from pathlib import Path

from uriel import record_issues, record_layout, record_method, research_record as rr
from uriel.record_store import Folder, digest, parse_structured

KINDS = ("datapoint", "causal-link", "verdict", "issue", "issue-event")


def matches(schema, value, root=None):
    """Test only the JSON Schema keywords used in these five editor contracts.

    This is a test assertion helper, not a shipped general schema validator.
    Calendar correctness and cross-record scientific semantics use the existing
    runtime tests; JSON Schema's date format is an annotation here.
    """
    root = schema if root is None else root
    if "$ref" in schema:
        target = root
        for part in schema["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        if not matches(target, value, root):
            return False
    if "const" in schema and (type(schema["const"]) is not type(value) or schema["const"] != value):
        return False
    if "enum" in schema and value not in schema["enum"]:
        return False
    expected = schema.get("type")
    types = {"object": isinstance(value, dict), "array": isinstance(value, list),
             "string": isinstance(value, str), "boolean": isinstance(value, bool),
             "number": type(value) in (int, float) and math.isfinite(value),
             "integer": type(value) is int, "null": value is None}
    if expected and not types[expected]:
        return False
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            return False
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            return False
    if type(value) in (int, float) and "minimum" in schema and value < schema["minimum"]:
        return False
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            return False
        if schema.get("uniqueItems") and len({json.dumps(item, sort_keys=True) for item in value}) != len(value):
            return False
        if "items" in schema and not all(matches(schema["items"], item, root) for item in value):
            return False
        if "contains" in schema and not any(matches(schema["contains"], item, root) for item in value):
            return False
    if isinstance(value, dict):
        if any(field not in value for field in schema.get("required", [])):
            return False
        properties = schema.get("properties", {})
        for field, item in value.items():
            if field in properties and not matches(properties[field], item, root):
                return False
            if "propertyNames" in schema and not matches(schema["propertyNames"], field, root):
                return False
            if field not in properties:
                additional = schema.get("additionalProperties", True)
                if additional is False or (isinstance(additional, dict) and not matches(additional, item, root)):
                    return False
    if "allOf" in schema and not all(matches(part, value, root) for part in schema["allOf"]):
        return False
    if "anyOf" in schema and not any(matches(part, value, root) for part in schema["anyOf"]):
        return False
    if "oneOf" in schema and sum(matches(part, value, root) for part in schema["oneOf"]) != 1:
        return False
    if "not" in schema and matches(schema["not"], value, root):
        return False
    if "if" in schema and matches(schema["if"], value, root) and not matches(schema.get("then", {}), value, root):
        return False
    return True


class MethodSchemaTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[1]
        self.schemas = {kind: json.loads((self.root / "schemas" / ("uriel.record-" + kind + ".v1.schema.json")).read_text(encoding="utf-8"))
                        for kind in KINDS}
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Folder(Path(temp.name) / "record")
        rr.initialize(store, "synthetic-schemas", "Does the synthetic sensor preserve its calibration?", "evidence-neutral")
        rr.add_record(store, "raw", {"kind": "source", "provenance": "synthetic calibration", "original_text": "0 V", "sha256": digest("0 V")})
        record_layout.layout(store, ["trial"], ["sensor", "reference"])
        self.rows = {}
        datapoint = record_method.add_record(store, "measurement", {
            "kind": "datapoint", "statement": "Synthetic output is zero volts", "source": "raw", "locator": "line 1",
            "unit": "V", "uncertainty": "0.1 V", "tag": "observed", "source_kind": "raw", "processing": [], "value": 0})
        self.rows["datapoint"] = parse_structured(datapoint["content"])
        direction = {"status": "unresolved", "timing": "No timing test yet", "controls": "Control pending",
                     "measured_energies": "Energy transfer not measured", "evidence": []}
        causal = record_method.add_record(store, "relation", {
            "kind": "causal-link", "cause": "actor-sensor", "effect": "actor-reference", "forward": direction,
            "reverse": direction, "loop": True, "natural_experiment": "Change only the synthetic sensor input"})
        self.rows["causal-link"] = parse_structured(causal["content"])
        issue = record_method.add_record(store, "offset-issue", {
            "kind": "issue", "issue": "Determine the synthetic offset", "raised_by": "human", "date": "2026-01-01",
            "stage": "trial", "carrier": "sensor", "decider": "Repeat the calibration at the stated precision",
            "predicted_size": {"value": 5, "unit": "V"}, "evidence_path": ["raw"], "next_mechanism": ""})
        self.rows["issue"] = parse_structured(issue["content"])
        verdict = record_method.add_record(store, "bounded-verdict", {
            "kind": "verdict", "verdict": "conditional", "target": "offset-issue", "scope": "Synthetic calibration only",
            "reason": "The simulated output is zero within the stated precision", "basis": ["measurement"],
            "attacks": [{"test": "raw", "outcome": "survived", "reason": "Synthetic fixture agrees"}],
            "conditions": ["Constant synthetic calibration"], "decider": "Repeat with changed calibration"})
        self.rows["verdict"] = parse_structured(verdict["content"])
        record_issues.close(store, "offset-issue", "bounded-verdict")
        events = rr.records(store, "issue-event")
        self.rows["issue-event"] = next(iter(events.values()))
        record_issues.reopen(store, "offset-issue", "A new synthetic calibration needs review")
        self.reopen = max(rr.records(store, "issue-event").values(), key=lambda row: row["sequence"])

    def test_mirrors_have_exact_schema_and_kind_identity(self):
        for kind, schema in self.schemas.items():
            name = "uriel.record-" + kind + ".v1.schema.json"
            with self.subTest(kind=kind):
                self.assertEqual((self.root / "schemas" / name).read_bytes(), (self.root / "src" / "uriel" / "schemas" / name).read_bytes())
                self.assertEqual(schema["type"], "object")
                self.assertEqual(schema["properties"]["kind"]["const"], kind)
                self.assertEqual(schema["properties"]["schema"]["const"], "uriel.record-" + kind + ".v1")
                self.assertIn("record_sha256", schema["required"])

    def test_runtime_normalized_notes_match_editor_schemas(self):
        for kind, row in self.rows.items():
            with self.subTest(kind=kind):
                self.assertTrue(matches(self.schemas[kind], row), row)
        self.assertTrue(matches(self.schemas["issue-event"], self.reopen))

    def test_null_requires_scope_power_and_next_mechanism(self):
        row = dict(self.rows["datapoint"], null=True)
        self.assertFalse(matches(self.schemas["datapoint"], row))
        row.update(scope="Synthetic response", predicted_size=5, sensitivity=1, sensitivity_basis="Synthetic fixture",
                   could_detect=True, next_mechanism="Try a gain error")
        self.assertTrue(matches(self.schemas["datapoint"], row))
        self.assertFalse(matches(self.schemas["datapoint"], dict(row, sensitivity=-1)))
        self.assertFalse(matches(self.schemas["datapoint"], dict(row, value=False)))
        self.assertFalse(matches(self.schemas["datapoint"], dict(row, clean_negative=True)))
        self.assertFalse(matches(self.schemas["datapoint"], dict(row, source_kind="conclusion", tag="observed")))

    def test_causal_direction_and_loop_require_their_evidence(self):
        row = copy.deepcopy(self.rows["causal-link"])
        del row["natural_experiment"]
        self.assertFalse(matches(self.schemas["causal-link"], row))
        row["loop"] = False
        self.assertTrue(matches(self.schemas["causal-link"], row))
        row["forward"]["status"] = "supported"
        self.assertFalse(matches(self.schemas["causal-link"], row))
        row["forward"]["evidence"] = ["measurement"]
        self.assertTrue(matches(self.schemas["causal-link"], row))
        del row["reverse"]
        self.assertFalse(matches(self.schemas["causal-link"], row))

    def test_verdict_states_cannot_omit_decisive_fields(self):
        schema, row = self.schemas["verdict"], copy.deepcopy(self.rows["verdict"])
        self.assertFalse(matches(schema, dict(row, conditions=[])))
        row.update(verdict="solid", conditions=[], attacks=[{"test": "raw", "outcome": "failed", "reason": "Synthetic failure"}])
        self.assertFalse(matches(schema, row))
        row["verdict"] = "wrong"
        self.assertTrue(matches(schema, row))
        row.update(wrong_as_built=True, version="synthetic-v1")
        self.assertFalse(matches(schema, row))
        row["next_mechanism"] = "A gain error"
        self.assertTrue(matches(schema, row))
        row["whole_issue_closed"] = True
        self.assertFalse(matches(schema, row))
        row["closure_reason"] = "Synthetic exhaustive case enumeration"
        self.assertTrue(matches(schema, row))
        weak = dict(self.rows["verdict"], verdict="weak", basis=[], attacks=[], conditions=[], supersedes="older-verdict")
        self.assertFalse(matches(schema, weak))
        del weak["supersedes"]
        self.assertTrue(matches(schema, weak))
        del weak["decider"]
        self.assertFalse(matches(schema, weak))

    def test_issue_opening_and_predicted_size_are_unambiguous(self):
        schema, row = self.schemas["issue"], self.rows["issue"]
        self.assertFalse(matches(schema, dict(row, status="closed")))
        self.assertFalse(matches(schema, dict(row, predicted_size={"value": True, "unit": "V"})))
        self.assertTrue(matches(schema, dict(row, predicted_size={"unknown": "Needs a calibration calculation"})))
        self.assertFalse(matches(schema, dict(row, predicted_size={"unknown": "Unknown", "value": 5})))
        missing = dict(row)
        missing.pop("stage")
        self.assertFalse(matches(schema, missing))

    def test_event_action_sequence_and_boolean_scope_are_exact(self):
        schema, row = self.schemas["issue-event"], self.rows["issue-event"]
        for value in (0, -1, 1.5, True):
            with self.subTest(sequence=value):
                self.assertFalse(matches(schema, dict(row, sequence=value)))
        self.assertFalse(matches(schema, dict(row, whole_issue="false")))
        missing = dict(row)
        missing.pop("verdict_record")
        self.assertFalse(matches(schema, missing))
        self.assertFalse(matches(schema, dict(self.reopen, reason="")))
        self.assertFalse(matches(schema, dict(self.reopen, whole_issue=False)))


if __name__ == "__main__":
    unittest.main()

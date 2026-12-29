"""Optional, append-only research lanes and coordinator-reviewed patches.

Names and independence statements are declarations, not authentication. Nothing
here passes an evidence audit, an integrity Gate, or publication authority.
"""
from __future__ import annotations

from datetime import datetime
import re

from .record_store import (RecordError, canonical, digest, key, note_body,
                           note_text, parse_structured, snapshot, structured)
from . import research_record as rr


COORDINATION = "method-coordination"
PATCH_SCHEMA = "uriel.lane-patch.v1"
VERDICTS = ("solid", "wrong", "conditional")
BOUNDARY = "Declared coordination and independence; no scientific or Gate authority."
MAX_ADDITIONS = 256
MAX_PATCH_BYTES = 4 * 1024 * 1024
HASH = re.compile(r"[0-9a-f]{64}\Z")


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise RecordError("Nonempty text required: " + label)
    return value


def _strings(value, label, nonempty=False):
    if not isinstance(value, list) or (nonempty and not value):
        raise RecordError("A list is required: " + label)
    for item in value:
        _text(item, label)
    return value


def _keys(value, label, nonempty=True):
    values = _strings(value, label, nonempty)
    for value in values:
        key(value)
    if len(values) != len(set(values)):
        raise RecordError("Repeated record key: " + label)
    return values


def _fields(row, allowed):
    if not isinstance(row, dict):
        raise RecordError("Expected a record object.")
    if set(row) - set(allowed):
        raise RecordError("Unexpected fields: " + ", ".join(sorted(set(row) - set(allowed))))


def _seal(row):
    return dict(row, record_sha256=digest(canonical(row)))


def _sealed(row):
    if not isinstance(row, dict) or row.get("record_sha256") != digest(canonical(
            {k: v for k, v in row.items() if k != "record_sha256"})):
        raise RecordError("Lane record hash drift.")


def _project(store):
    project = rr.obj(store, "project", "project")
    question = store.get("question")
    if not question or digest(note_body(question["content"])) != project.get("question_sha256"):
        raise RecordError("Central question missing or changed.")
    return project


def _bindings(store, identities):
    result = {}
    for identity in sorted({key(identity) for identity in identities}):
        note = store.get(identity)
        if not note:
            raise RecordError("Referenced note not found: " + identity)
        result[identity] = note["sha256"]
    return result


def _check_bindings(store, bindings):
    if not isinstance(bindings, dict) or not bindings:
        raise RecordError("Exact note bindings required.")
    for identity, expected in sorted(bindings.items()):
        key(identity)
        if not isinstance(expected, str) or not HASH.fullmatch(expected):
            raise RecordError("Invalid note digest: " + identity)
        note = store.get(identity)
        if not note or note["sha256"] != expected:
            raise RecordError("Referenced note changed or disappeared: " + identity)


def _source(store, identity, code=False):
    row = rr.obj(store, identity, "source")
    if code and row.get("attachment"):
        raise RecordError("Derivation code must be an exact UTF-8 source record.")
    raw = store.read_attachment(identity, row["attachment"]) if row.get("attachment") else row.get("original_text")
    if not isinstance(raw, (str, bytes)) or digest(raw) != row.get("sha256"):
        raise RecordError("Source bytes missing or changed: " + identity)
    return row


def _datapoint(store, identity):
    row = rr.obj(store, identity)
    if row.get("kind") == "source":
        _source(store, identity)
    elif row.get("kind") == "result":
        if not rr.valid_result(row):
            raise RecordError("Result record hash drift: " + identity)
        _source(store, row["source"])
    elif row.get("kind") == "datapoint":
        from .record_method import validate_existing
        validate_existing(store, identity, row)
    else:
        raise RecordError("A source, result or datapoint record is required: " + identity)
    return row


def _evidence_refs(store, identity):
    row = _datapoint(store, identity)
    refs = {identity}
    if row.get("kind") in ("result", "datapoint"):
        refs.update(key(row[field]) for field in ("source", "prediction") if row.get(field))
        if isinstance(row.get("bindings"), dict):
            refs.update(row["bindings"])
    return refs


def _create_same(store, identity, title, row, parent):
    existing = store.get(identity)
    content = note_text(identity, title, structured(row))
    if existing:
        if existing["content"] != content or not _has_parent(store, existing, parent):
            raise RecordError("Existing note differs; nothing was overwritten: " + identity)
        return existing
    return store.create(identity, title, structured(row), parent)


def _has_parent(store, note, parent):
    if hasattr(store, "id"):
        return store.id(parent) in note["parents"]
    # Folder parents are relative directory paths. Nested layouts keep the
    # stable parent key as the last directory component.
    return any((value == "." and parent == "project") or
               value.rstrip("/").split("/")[-1] == parent
               for value in note["parents"])


def configure(store, coordinator, base_model=None):
    """Name the sole patch applier without ranking anyone's scientific voice."""
    project = _project(store)
    _text(coordinator, "coordinator")
    if base_model is not None:
        key(base_model)
    refs = ["project", "question"] + ([base_model] if base_model else [])
    row = _seal({"kind": "coordination", "coordinator": coordinator,
                 "voice_policy": "equal-say", "base_model": base_model,
                 "question_sha256": project["question_sha256"],
                 "bindings": _bindings(store, refs)})
    return _create_same(store, COORDINATION, "Research coordination", row, "decisions")


def validate_coordination(store, row=None):
    row = rr.obj(store, COORDINATION, "coordination") if row is None else row
    _sealed(row)
    _text(row.get("coordinator"), "coordinator")
    if row.get("voice_policy") != "equal-say" or row.get("question_sha256") != _project(store)["question_sha256"]:
        raise RecordError("Coordination policy or central question differs.")
    expected_refs = {"project", "question"}
    if row.get("base_model") is not None:
        expected_refs.add(key(row["base_model"]))
    if set(row.get("bindings", {})) != expected_refs:
        raise RecordError("Coordination bindings differ.")
    _check_bindings(store, row["bindings"])
    return row


def add_lane(store, identity, row):
    """Create a participant's namespace and its relation to the main question."""
    rr.user_key(identity)
    if len(identity) > 48 or identity == COORDINATION:
        raise RecordError("Lane keys must be at most 48 characters and not reserved.")
    _fields(row, ("kind", "owner", "voice_type", "implication", "model"))
    validate_coordination(store)
    for other, value in rr.records(store, "lane").items():
        if other != identity and (other.startswith(identity + "-") or identity.startswith(other + "-")):
            raise RecordError("Lane namespaces overlap: " + other)
        if value.get("owner") == row.get("owner") and value.get("voice_type") != row.get("voice_type"):
            raise RecordError("The same voice must retain its declared type.")
    _text(row.get("owner"), "owner")
    _text(row.get("implication"), "implication for the central question")
    if row.get("voice_type") not in ("human", "assistant"):
        raise RecordError("Declare voice_type as human or assistant.")
    model = row.get("model")
    if model is not None:
        key(model)
    refs = ["project", "question", COORDINATION] + ([model] if model else [])
    result = _seal({"kind": "lane", "id": identity, "namespace": identity + "-",
                    "owner": row["owner"], "voice_type": row["voice_type"],
                    "model": model, "implication": row["implication"],
                    "question_sha256": _project(store)["question_sha256"],
                    "bindings": _bindings(store, refs)})
    return _create_same(store, identity, "Research lane: " + identity, result, "leads")


def validate_lane(store, identity, row=None):
    row = rr.obj(store, identity, "lane") if row is None else row
    _sealed(row)
    validate_coordination(store)
    if row.get("id") != identity or row.get("namespace") != identity + "-":
        raise RecordError("Lane identity or namespace differs.")
    _text(row.get("owner"), "owner")
    _text(row.get("implication"), "implication")
    if row.get("voice_type") not in ("human", "assistant") or row.get("question_sha256") != _project(store)["question_sha256"]:
        raise RecordError("Lane voice or central question differs.")
    refs = {"project", "question", COORDINATION}
    if row.get("model") is not None:
        refs.add(key(row["model"]))
    if set(row.get("bindings", {})) != refs:
        raise RecordError("Lane bindings differ.")
    _check_bindings(store, row["bindings"])
    return row


def _namespace(identity, lane):
    rr.user_key(identity)
    if not identity.startswith(lane["namespace"]):
        raise RecordError("Use the lane namespace: " + lane["namespace"])


def add_derivation(store, identity, row):
    """Freeze existing code and output before a later comparison; execute none."""
    _fields(row, ("kind", "lane", "target", "code", "result", "method", "independence", "owner"))
    lane = validate_lane(store, row.get("lane"))
    _namespace(identity, lane)
    if row.get("owner", lane["owner"]) != lane["owner"]:
        raise RecordError("Derivation owner differs from the lane owner.")
    for field in ("method", "independence"):
        _text(row.get(field), field)
    code = _source(store, row.get("code"), code=True)
    refs = {"project", "question", row["lane"], key(row.get("target")), row["code"]}
    refs.update(_evidence_refs(store, row.get("result")))
    result = _seal({"kind": "derivation", "lane": row["lane"], "owner": lane["owner"],
                    "target": row["target"], "code": row["code"], "code_sha256": code["sha256"],
                    "result": row["result"], "method": row["method"], "independence": row["independence"],
                    "completed_at": rr.now(), "bindings": _bindings(store, refs)})
    return store.create(identity, "Independent derivation: " + identity, structured(result), row["lane"])


def _timestamp(value):
    _text(value, "timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise RecordError("Invalid comparison timestamp.") from exc
    if parsed.tzinfo is None:
        raise RecordError("Comparison timestamps must include a timezone.")
    return parsed


def validate_derivation(store, identity, row=None):
    row = rr.obj(store, identity, "derivation") if row is None else row
    _sealed(row)
    lane = validate_lane(store, row.get("lane"))
    _namespace(identity, lane)
    if row.get("owner") != lane["owner"]:
        raise RecordError("Derivation owner differs.")
    for field in ("method", "independence"):
        _text(row.get(field), field)
    _timestamp(row.get("completed_at"))
    refs = {"project", "question", row["lane"], key(row.get("target")), key(row.get("code"))}
    refs.update(_evidence_refs(store, row.get("result")))
    if set(row.get("bindings", {})) != refs:
        raise RecordError("Derivation bindings differ.")
    _check_bindings(store, row["bindings"])
    if _source(store, row["code"], code=True)["sha256"] != row.get("code_sha256"):
        raise RecordError("Code source hash differs.")
    _datapoint(store, row["result"])
    return row


def _independent_runs(store, identities):
    _keys(identities, "derivations")
    if not 2 <= len(identities) <= 16:
        raise RecordError("Compare between two and sixteen completed derivations.")
    runs = [validate_derivation(store, identity) for identity in identities]
    if len({r["owner"] for r in runs}) != len(runs) or len({r["code_sha256"] for r in runs}) != len(runs):
        raise RecordError("Independent comparison needs different owners and separate code bytes.")
    if len({r["target"] for r in runs}) != 1 or len({r["result"] for r in runs}) != len(runs):
        raise RecordError("Compare separate outputs addressing the same target.")
    return runs


def add_crosscheck(store, identity, row):
    rr.user_key(identity)
    _fields(row, ("kind", "derivations", "outcome", "comparison", "compared_by", "scope"))
    runs = _independent_runs(store, row.get("derivations"))
    if row.get("outcome") not in ("agree", "disagree", "inconclusive"):
        raise RecordError("Crosscheck outcome must be agree, disagree or inconclusive.")
    for field in ("comparison", "compared_by", "scope"):
        _text(row.get(field), field)
    refs = set(row["derivations"])
    for run in runs:
        refs.update(run["bindings"])
    compared_at = rr.now()
    if any(_timestamp(run["completed_at"]) > _timestamp(compared_at) for run in runs):
        raise RecordError("Comparison must follow both completed derivations.")
    result = _seal({"kind": "crosscheck", "derivations": list(row["derivations"]),
                    "target": runs[0]["target"], "outcome": row["outcome"],
                    "comparison": row["comparison"], "compared_by": row["compared_by"],
                    "scope": row["scope"], "compared_at": compared_at,
                    "independence_status": "declared", "bindings": _bindings(store, refs)})
    return store.create(identity, "Independent crosscheck: " + identity, structured(result), "decisions")


def validate_crosscheck(store, identity, row=None):
    row = rr.obj(store, identity, "crosscheck") if row is None else row
    _sealed(row)
    runs = _independent_runs(store, row.get("derivations"))
    for field in ("comparison", "compared_by", "scope"):
        _text(row.get(field), field)
    compared = _timestamp(row.get("compared_at"))
    if (row.get("target") != runs[0]["target"] or row.get("independence_status") != "declared"
            or row.get("outcome") not in ("agree", "disagree", "inconclusive")
            or any(_timestamp(run["completed_at"]) > compared for run in runs)):
        raise RecordError("Comparison must follow completed derivations of the same target.")
    refs = set(row["derivations"])
    for run in runs:
        refs.update(run["bindings"])
    if set(row.get("bindings", {})) != refs:
        raise RecordError("Crosscheck bindings differ.")
    _check_bindings(store, row["bindings"])
    return row


class _Preview:
    """Read-only proposed tree for optional typed-record validation."""
    def __init__(self, store, notes):
        self.store, self.notes = store, dict(notes)

    def get(self, identity):
        return self.notes.get(key(identity))

    def list(self):
        return dict(self.notes)

    def read_attachment(self, identity, name):
        return self.store.read_attachment(identity, name)


def _annotation(store, identity, row, lane, validator):
    if not isinstance(row, dict):
        raise RecordError("A patch addition needs a record object.")
    if row.get("kind") == "lane-note":
        _fields(row, ("kind", "text", "tag", "implication", "lane", "owner"))
        for field in ("text", "implication"):
            _text(row.get(field), field)
        if row.get("tag") not in ("observed", "inferred", "assumed"):
            raise RecordError("Lane-note tag must be observed, inferred or assumed.")
        if row.get("lane", lane["id"]) != lane["id"] or row.get("owner", lane["owner"]) != lane["owner"]:
            raise RecordError("Lane-note provenance differs.")
        return dict(row, lane=lane["id"], owner=lane["owner"])
    if validator is None:
        raise RecordError("Merge additions accept lane-note annotations; use dedicated commands for typed research records.")
    value = validator(store, identity, dict(row))
    return dict(row) if value is None else value


def _additions(store, lane, additions, validator=None):
    if not isinstance(additions, list) or not 1 <= len(additions) <= MAX_ADDITIONS:
        raise RecordError("A patch needs between one and 256 additions.")
    notes = store.list()
    preview = _Preview(store, notes)
    pending, result = {}, []
    for item in additions:
        _fields(item, ("key", "parent", "title", "record"))
        identity = item.get("key")
        _namespace(identity, lane)
        key(item.get("parent"))
        title = _text(item.get("title"), "addition title")
        if "\n" in title or "\r" in title or identity in pending:
            raise RecordError("Duplicate addition key or multiline title.")
        pending[identity] = item
    while pending:
        ready = sorted(k for k, v in pending.items() if v["parent"] in preview.notes and v["parent"] not in pending)
        if not ready:
            raise RecordError("Patch parents are missing or cyclic.")
        for identity in ready:
            item = pending.pop(identity)
            row = _annotation(preview, identity, item.get("record"), lane, validator)
            content = note_text(identity, item["title"], structured(row))
            existing = notes.get(identity)
            if existing and (existing["content"] != content or not _has_parent(store, existing, item["parent"])):
                raise RecordError("Addition conflicts with an existing note: " + identity)
            preview.notes[identity] = snapshot(identity, content, "planned", [item["parent"]], item["title"], identity)
            result.append(dict(item, record=row))
    return result


def _strings_in(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings_in(item)


def propose(store, lane_identity, row, validator=None):
    """Build a private patch value; no note is written before review/application."""
    _fields(row, ("owner", "verdict", "basis", "assumptions", "datapoints", "implication",
                  "important", "crosscheck", "conditions", "decider", "additions"))
    lane = validate_lane(store, lane_identity)
    if row.get("owner") != lane["owner"] or row.get("verdict") not in VERDICTS:
        raise RecordError("Matching lane owner and a conclusive scoped verdict required.")
    basis = _keys(row.get("basis"), "basis")
    datapoints = _keys(row.get("datapoints"), "datapoints")
    _strings(row.get("assumptions"), "assumptions")
    _text(row.get("implication"), "implication")
    important = row.get("important", False)
    if not isinstance(important, bool):
        raise RecordError("important must be a boolean.")
    conditions = _strings(row.get("conditions", []), "conditions")
    decider = row.get("decider", "")
    if not isinstance(decider, str):
        raise RecordError("decider must be text.")
    if row["verdict"] == "conditional" and (not conditions or not decider.strip()):
        raise RecordError("Conditional verdicts require named conditions and a decider.")
    refs = {"project", "question", COORDINATION, lane_identity} | set(basis + datapoints)
    for identity in datapoints:
        refs.update(_evidence_refs(store, identity))
    crosscheck = row.get("crosscheck")
    if important and not crosscheck:
        raise RecordError("An important result requires an independent crosscheck.")
    if crosscheck:
        checked = validate_crosscheck(store, crosscheck)
        runs = [rr.obj(store, k, "derivation") for k in checked["derivations"]]
        if checked["target"] not in basis or not {r["result"] for r in runs} <= set(datapoints):
            raise RecordError("Crosscheck must address this basis and include both outputs as datapoints.")
        if checked["outcome"] != "agree" and row["verdict"] != "conditional":
            raise RecordError("Unresolved crosscheck disagreement requires a conditional verdict and decider.")
        refs.add(crosscheck)
        refs.update(checked["bindings"])
    additions = _additions(store, lane, row.get("additions"), validator)
    added = {item["key"] for item in additions}
    notes = store.list()
    refs.update(item["parent"] for item in additions if item["parent"] not in added)
    refs.update(value for item in additions for value in _strings_in(item["record"]) if value in notes and value not in added)
    result = {"schema": PATCH_SCHEMA, "project": _project(store)["project"],
              "lane": lane_identity, "owner": lane["owner"], "verdict": row["verdict"],
              "basis": list(basis), "assumptions": list(row["assumptions"]), "datapoints": list(datapoints),
              "implication": row["implication"], "important": important, "crosscheck": crosscheck,
              "conditions": list(conditions), "decider": decider, "additions": additions,
              "bindings": _bindings(store, refs)}
    result["sha256"] = digest(canonical(result))
    if len(canonical(result).encode("utf-8")) > MAX_PATCH_BYTES:
        raise RecordError("Patch exceeds the 4 MiB limit.")
    return result


def validate_patch(store, patch, validator=None):
    if not isinstance(patch, dict) or len(canonical(patch).encode("utf-8")) > MAX_PATCH_BYTES:
        raise RecordError("Expected a patch object no larger than 4 MiB.")
    fields = {"schema", "project", "lane", "owner", "verdict", "basis", "assumptions", "datapoints",
              "implication", "important", "crosscheck", "conditions", "decider", "additions", "bindings", "sha256"}
    if set(patch) != fields or patch.get("schema") != PATCH_SCHEMA:
        raise RecordError("Unknown or incomplete lane patch format.")
    if patch.get("sha256") != digest(canonical({k: v for k, v in patch.items() if k != "sha256"})):
        raise RecordError("Patch hash mismatch.")
    if patch.get("project") != _project(store)["project"]:
        raise RecordError("Patch belongs to a different project.")
    _check_bindings(store, patch["bindings"])
    inputs = {k: v for k, v in patch.items() if k not in ("schema", "project", "lane", "bindings", "sha256")}
    checked = propose(store, patch["lane"], inputs, validator)
    if checked != patch:
        raise RecordError("Patch dependencies or normalized additions differ; regenerate and review.")
    return patch


def apply_proposal(store, patch, coordinator, validator=None):
    """Apply only reviewed create operations; replay can complete a partial apply."""
    coordination = validate_coordination(store)
    if coordinator != coordination["coordinator"]:
        raise RecordError("Only the named coordinator may apply a patch.")
    validate_patch(store, patch, validator)
    receipt_key = "lane-merge-" + patch["sha256"]
    receipt = store.get(receipt_key)
    if receipt:
        row = parse_structured(receipt["content"])
        _sealed(row)
        if row.get("patch") != patch or row.get("coordinator") != coordinator:
            raise RecordError("Existing merge receipt differs.")
        if any(not store.get(item["key"]) for item in patch["additions"]):
            raise RecordError("Applied patch has missing additions; inspect before repairing.")
        return {"status": "already applied", "key": receipt_key, "created": [], "patch_sha256": patch["sha256"], "boundary": BOUNDARY}
    created = []
    for item in patch["additions"]:
        _check_bindings(store, patch["bindings"])
        was_present = store.get(item["key"]) is not None
        _create_same(store, item["key"], item["title"], item["record"], item["parent"])
        if not was_present:
            created.append(item["key"])
    _check_bindings(store, patch["bindings"])
    result = _seal({"kind": "lane-merge", "patch": patch, "coordinator": coordinator,
                    "applied_at": rr.now(), "boundary": BOUNDARY})
    store.create(receipt_key, "Applied lane proposal", structured(result), "decisions")
    return {"status": "applied", "key": receipt_key, "created": created, "patch_sha256": patch["sha256"], "boundary": BOUNDARY}


def findings(store, rows=None):
    """Deterministic review actions, including drift in manually edited notes."""
    rows = rr.records(store) if rows is None else rows
    result = []
    for identity, row in sorted(rows.items()):
        kind = row.get("kind")
        try:
            if kind == "coordination":
                if identity != COORDINATION:
                    raise RecordError("Coordination must use its reserved stable key.")
                validate_coordination(store, row)
            elif kind == "lane":
                validate_lane(store, identity, row)
            elif kind == "derivation":
                validate_derivation(store, identity, row)
            elif kind == "crosscheck":
                validate_crosscheck(store, identity, row)
                if row["outcome"] != "agree":
                    result.append({"code": "CROSSCHECK_UNRESOLVED", "key": identity,
                                   "message": "Independent derivations disagree or remain inconclusive within the recorded scope.",
                                   "action": "Record the deciding test and resolve the comparison before treating the result as solid."})
            elif kind == "lane-note":
                lane = validate_lane(store, row.get("lane"))
                _namespace(identity, lane)
                if _annotation(store, identity, row, lane, None) != row:
                    raise RecordError("Missing lane-note provenance.")
            elif kind == "lane-merge":
                _sealed(row)
                validate_patch(store, row.get("patch"))
                if row.get("coordinator") != validate_coordination(store)["coordinator"]:
                    raise RecordError("Merge coordinator differs.")
                if identity != "lane-merge-" + row["patch"]["sha256"]:
                    raise RecordError("Merge receipt key differs.")
                if any(not store.get(item["key"]) for item in row["patch"]["additions"]):
                    raise RecordError("Applied patch has missing additions.")
        except (RecordError, KeyError, TypeError, ValueError, OSError) as exc:
            result.append({"code": "LANE_RECORD_INVALID", "key": identity,
                           "message": str(exc), "action": "Review the original lane record and its bound evidence; append a corrected proposal."})
    return result

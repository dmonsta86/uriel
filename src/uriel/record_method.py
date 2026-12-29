"""Observation-first records and scoped judgments; no scientific authority.

These records live in the existing note tree. Validation checks the declared
structure and exact references, never the truth of an interpretation.
"""
from __future__ import annotations

from datetime import date

from . import research_record as rr
from .record_store import RecordError, canonical, digest, key, structured

TAGS = ("observed", "inferred", "assumed")
VERDICTS = ("solid", "wrong", "conditional", "weak")
FINAL_VERDICTS = VERDICTS[:3]
KINDS = {"datapoint": "sources", "causal-link": "conclusions",
         "verdict": "conclusions", "issue": "gaps"}
LABEL_TAGS = {
    "direct observation": "observed",
    "derived statement": "inferred",
    "empirically tested law": "inferred",
    "chosen model or approximation": "assumed",
    "hypothesis or analogy": "assumed",
    "unknown": "assumed",
}


def text(row, field, empty=False):
    value = row.get(field)
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise RecordError("Nonempty text required: " + field)
    return value


def strings(row, field, empty=True):
    value = row.get(field)
    if (not isinstance(value, list) or (not empty and not value)
            or any(not isinstance(v, str) or not v.strip() for v in value)
            or len(value) != len(set(value))):
        raise RecordError("A list of distinct text values is required: " + field)
    return value


def choice(row, field, choices):
    if row.get(field) not in choices:
        raise RecordError(field + " must be one of: " + ", ".join(choices))


def claim_tag(row):
    """Map the existing detailed label without upgrading its epistemic status."""
    expected = LABEL_TAGS.get(row.get("label"))
    tag = row.get("tag", expected)
    if tag not in TAGS or tag != expected:
        raise RecordError("Claim tag must agree with its detailed evidence label.")
    return tag


def check_bindings(store, identity, row, visiting=None):
    """Follow exact evidence bindings, rejecting cycles and stale ancestors."""
    visiting = set() if visiting is None else set(visiting)
    if identity in visiting or len(visiting) >= 64:
        raise RecordError("Cyclic or excessively deep evidence dependencies: " + identity)
    visiting.add(identity)
    if row.get("kind") in KINDS and not rr.valid_result(row):
        raise RecordError("Referenced record hash differs: " + identity)
    if row.get("kind") == "issue":
        # The original question and its historical context are not a scientific
        # premise. Resolutions must bind their own currently inspected evidence.
        return
    if row.get("kind") == "verdict":
        for dependency in strings(row, "depends_on"):
            assert_current_verdict(store, dependency, visiting)
    bindings = row.get("bindings", {})
    if not isinstance(bindings, dict):
        raise RecordError("Invalid evidence bindings: " + identity)
    for reference, expected in sorted(bindings.items()):
        note = store.get(reference)
        if note is None or note["sha256"] != expected:
            raise RecordError("Referenced evidence changed: " + reference)
        linked = rr.obj(store, reference)
        if linked.get("kind") == "source":
            raw = (store.read_attachment(reference, linked["attachment"])
                   if linked.get("attachment") else linked.get("original_text"))
            if raw is None or digest(raw) != linked.get("sha256"):
                raise RecordError("Source bytes differ: " + reference)
        # A superseded judgment is retained as history. Its exact text is bound,
        # while the replacement must supply its own current evidence.
        if reference != row.get("supersedes"):
            check_bindings(store, reference, linked, visiting)


def _references(store, identities, bindings, kinds=None):
    result = []
    for identity in identities:
        key(identity)
        note = store.get(identity)
        if note is None:
            raise RecordError("Missing referenced record: " + identity)
        row = rr.obj(store, identity)
        if kinds and row.get("kind") not in kinds:
            raise RecordError("Unexpected evidence type: " + identity)
        if row.get("kind") == "source":
            raw = (store.read_attachment(identity, row["attachment"])
                   if row.get("attachment") else row.get("original_text"))
            if raw is None or digest(raw) != row.get("sha256"):
                raise RecordError("Source bytes differ: " + identity)
        elif row.get("kind") in ("result", "conclusion", "datapoint", "verdict"):
            if not rr.valid_result(row):
                raise RecordError("Referenced record hash differs: " + identity)
        check_bindings(store, identity, row)
        if row.get("kind") == "result":
            # Older result records have no source snapshot. Bind the currently
            # inspected source and prediction explicitly when using that result.
            _references(store, [row["source"]], bindings, ("source",))
            if row.get("prediction"):
                prediction = _references(store, [row["prediction"]], bindings, ("prediction",))[0]
                if not rr.valid_prediction(prediction):
                    raise RecordError("Frozen prediction changed: " + row["prediction"])
        bindings[identity] = note["sha256"]
        result.append(row)
    return result


def _evidence(store, identities, bindings):
    return _references(store, identities, bindings, ("source", "datapoint", "result"))


def _context(store, row):
    for field in ("stage", "actor"):
        if row.get(field):
            key(row[field])
            if store.get("method-layout"):
                rr.obj(store, field + "-" + row[field], field)


def _datapoint(store, row, bindings):
    for field in ("statement", "source", "locator", "unit", "uncertainty"):
        text(row, field)
    choice(row, "tag", TAGS)
    choice(row, "source_kind", ("raw", "reported", "conclusion"))
    if row["source_kind"] == "conclusion" and row["tag"] == "observed":
        raise RecordError("Another author's conclusion is not a raw observation.")
    strings(row, "processing")
    source = _references(store, [row["source"]], bindings, ("source",))[0]
    value = row.get("value")
    if isinstance(value, str):
        text(row, "value")
    else:
        rr.finite(value, "value")
    row["source_sha256"] = source["sha256"]
    row.setdefault("null", False)
    if not isinstance(row["null"], bool):
        raise RecordError("null must be boolean.")
    row["clean_negative"] = False
    if row["null"]:
        for field in ("scope", "sensitivity_basis", "next_mechanism"):
            text(row, field)
        size = abs(rr.finite(row.get("predicted_size"), "predicted_size"))
        sensitivity = rr.finite(row.get("sensitivity"), "sensitivity", True)
        estimate = rr.finite(value, "null value")
        row["could_detect"] = size > sensitivity
        if row.get("result"):
            result = _references(store, [row["result"]], bindings, ("result",))[0]
            prediction = (rr.obj(store, result["prediction"], "prediction")
                          if result.get("prediction") and not result.get("exploratory") else None)
            if (result.get("source") != row["source"] or result.get("unit") != row["unit"]
                    or result.get("effect_estimate") != estimate
                    or result.get("sensitivity") != sensitivity
                    or not prediction or prediction.get("effect_size") != row["predicted_size"]):
                raise RecordError("Null datapoint must match its audited result and prediction.")
            _references(store, [result["prediction"]], bindings, ("prediction",))
            row["clean_negative"] = rr.audit_negative(prediction, result)["classification"] == "Closed"
    else:
        row.pop("could_detect", None)


def _causal_link(store, row, bindings):
    if text(row, "cause") == text(row, "effect"):
        raise RecordError("A causal link needs two different endpoints.")
    _references(store, [row["cause"], row["effect"]], bindings,
                ("claim", "actor", "stage-actor", "datapoint"))
    for direction in ("forward", "reverse"):
        link = row.get(direction)
        if not isinstance(link, dict):
            raise RecordError("Record both causal directions separately.")
        choice(link, "status", ("supported", "ruled-out", "unresolved"))
        for field in ("timing", "controls", "measured_energies"):
            text(link, field)
        refs = strings(link, "evidence", empty=link["status"] == "unresolved")
        _evidence(store, refs, bindings)
    if not isinstance(row.get("loop"), bool):
        raise RecordError("Declare loop as a boolean.")
    if row["loop"]:
        text(row, "natural_experiment")
    elif row["forward"]["status"] == "supported" and row["reverse"]["status"] == "supported":
        raise RecordError("Supported mutual directions form a loop and need a separating natural experiment.")


def _verdict(store, row, bindings):
    choice(row, "verdict", VERDICTS)
    for field in ("target", "scope", "reason"):
        text(row, field)
    _references(store, [row["target"]], bindings)
    final = row["verdict"] in FINAL_VERDICTS
    _evidence(store, strings(row, "basis", empty=not final), bindings)
    attacks = row.get("attacks")
    if not isinstance(attacks, list) or (final and not attacks):
        raise RecordError("Final verdicts need the attacks tried and their outcomes.")
    outcomes = []
    for attack in attacks:
        if not isinstance(attack, dict):
            raise RecordError("Each attack must be an object.")
        text(attack, "reason")
        choice(attack, "outcome", ("survived", "failed", "inconclusive"))
        _evidence(store, [text(attack, "test")], bindings)
        outcomes.append(attack["outcome"])
    if row["verdict"] == "solid" and any(outcome != "survived" for outcome in outcomes):
        raise RecordError("Solid must survive every recorded attack within the stated scope.")
    if row["verdict"] == "wrong" and "failed" not in outcomes:
        raise RecordError("Wrong needs a recorded failed test and reason.")
    row.setdefault("conditions", [])
    strings(row, "conditions", empty=row["verdict"] != "conditional")
    if row["verdict"] in ("conditional", "weak"):
        text(row, "decider")
    row.setdefault("depends_on", [])
    dependencies = _references(store, strings(row, "depends_on"), bindings, ("verdict",))
    if any(dep.get("verdict") not in FINAL_VERDICTS for dep in dependencies):
        raise RecordError("A logical rung cannot depend on a weak verdict.")
    for dependency in row["depends_on"]:
        assert_current_verdict(store, dependency)
    if "routes" in row:
        from .derivation_graph import validate_declared_routes
        routes = validate_declared_routes(row["routes"], allow_key_fn=key)
        for route in routes:
            referenced = _references(
                store,
                route,
                bindings,
                ("source", "datapoint", "result", "verdict", "conclusion", "crosscheck", "derivation"),
            )
            for item_key, item_row in zip(route, referenced):
                if item_row.get("kind") == "verdict":
                    if item_row.get("verdict") not in FINAL_VERDICTS:
                        raise RecordError("A derivation route cannot depend on a weak verdict.")
                    assert_current_verdict(store, item_key)
                if row.get("supersedes") and item_key == row.get("supersedes"):
                    raise RecordError("A replacement cannot depend on the verdict it supersedes.")
        row["routes"] = routes
    row.setdefault("wrong_as_built", False)
    row.setdefault("whole_issue_closed", False)
    if not isinstance(row["wrong_as_built"], bool) or not isinstance(row["whole_issue_closed"], bool):
        raise RecordError("Scope declarations must be boolean.")
    if row["wrong_as_built"]:
        if row["verdict"] != "wrong":
            raise RecordError("Wrong as built requires the wrong verdict.")
        text(row, "version")
        if row["whole_issue_closed"]:
            text(row, "closure_reason")
        else:
            text(row, "next_mechanism")
    if row.get("supersedes"):
        prior_key = text(row, "supersedes")
        prior = rr.obj(store, prior_key, "verdict")
        if not rr.valid_result(prior):
            raise RecordError("The historical verdict itself has changed.")
        bindings[prior_key] = store.get(prior_key)["sha256"]
        if not final or prior.get("target") != row["target"]:
            raise RecordError("A final verdict may supersede only a verdict on the same target.")
        if row["supersedes"] in row["depends_on"]:
            raise RecordError("A replacement cannot depend on the verdict it supersedes.")


def _issue(store, identity, row, bindings):
    row.setdefault("id", identity)
    if row["id"] != identity:
        raise RecordError("Issue id must equal its stable note key.")
    for field in ("issue", "raised_by", "date", "carrier", "decider"):
        text(row, field)
    try:
        if date.fromisoformat(row["date"]).isoformat() != row["date"]:
            raise ValueError()
    except ValueError:
        raise RecordError("Issue date must use YYYY-MM-DD.") from None
    if not row.get("stage") and not row.get("actor"):
        raise RecordError("An issue needs a stage or actor.")
    row.setdefault("status", "open")
    row.setdefault("verdict", "weak")
    if row["status"] != "open" or row["verdict"] != "weak":
        raise RecordError("Create issues open; use issues close with a conclusive verdict.")
    _evidence(store, strings(row, "evidence_path"), bindings)
    size = row.get("predicted_size")
    if not isinstance(size, dict):
        raise RecordError("predicted_size needs value/unit or an explicit unknown reason.")
    if "unknown" in size:
        if set(size) != {"unknown"}:
            raise RecordError("Unknown predicted size cannot also supply a value.")
        text(size, "unknown")
    else:
        rr.finite(size.get("value"), "predicted_size.value")
        text(size, "unit")
    text(row, "next_mechanism", empty=True)


def prepare_record(store, identity, row):
    """Validate a proposed method row without changing the note tree."""
    rr.user_key(identity)
    if not isinstance(row, dict) or row.get("kind") not in KINDS:
        raise RecordError("Unknown research-method record kind.")
    # Copy nested values too: never normalize the caller's object in place.
    import json
    row = json.loads(canonical(row))
    bindings = {}
    _context(store, row)
    if row["kind"] == "datapoint":
        _datapoint(store, row, bindings)
    elif row["kind"] == "causal-link":
        _causal_link(store, row, bindings)
    elif row["kind"] == "verdict":
        _verdict(store, row, bindings)
    else:
        _issue(store, identity, row, bindings)
    row["schema"] = "uriel.record-" + row["kind"] + ".v1"
    row["bindings"] = bindings
    row.pop("record_sha256", None)
    row["record_sha256"] = digest(canonical(row))
    return row


def add_record(store, identity, row):
    row = prepare_record(store, identity, row)
    return store.create(identity, str(row.get("title") or identity), structured(row), KINDS[row["kind"]])


def validate_existing(store, identity, row):
    if not rr.valid_result(row):
        raise RecordError("Method record hash differs: " + identity)
    check_bindings(store, identity, row)
    prepared = prepare_record(store, identity, row)
    if row.get("kind") == "issue":
        # Compare the issue's fields, keeping its original context snapshot.
        prepared["bindings"] = row.get("bindings")
        prepared.pop("record_sha256", None)
        prepared["record_sha256"] = digest(canonical(prepared))
    if prepared != row:
        raise RecordError("Method fields or referenced evidence changed: " + identity)


def assert_current_verdict(store, identity, visiting=None):
    """Prevent an explicitly replaced rung from remaining a usable foundation."""
    for candidate_key, candidate in rr.records(store, "verdict").items():
        if candidate_key == identity or candidate.get("supersedes") != identity:
            continue
        if candidate.get("verdict") not in FINAL_VERDICTS:
            continue
        # Full local field validation is performed by findings. Exact, complete
        # replacements also block consumers immediately. No old evidence is
        # required to remain current just to preserve the historical relation.
        try:
            if not rr.valid_result(candidate):
                continue
            check_bindings(store, candidate_key, candidate, visiting)
            if not candidate.get("basis") or not candidate.get("attacks"):
                continue
        except (RecordError, TypeError, KeyError, OSError):
            continue
        raise RecordError("Verdict was superseded; review its replacement: " + candidate_key)


def local_findings(store, rows=None):
    """Deterministic diagnostics for notes, including direct external edits."""
    rows = rr.records(store) if rows is None else rows
    found = []

    def add(code, identity, message, action):
        found.append({"code": code, "key": identity, "message": message, "action": action})

    for identity, row in sorted(rows.items()):
        kind = row.get("kind")
        if kind in KINDS:
            try:
                validate_existing(store, identity, row)
            except (ValueError, TypeError, KeyError, OSError) as exc:
                add("METHOD_RECORD_INVALID", identity, str(exc), "Review the original and add a corrected record with its evidence.")
        if kind == "claim":
            try:
                if "tag" not in row:
                    raise RecordError("Claim has no observed/inferred/assumed tag.")
                claim_tag(row)
            except RecordError as exc:
                add("CLAIM_TAG_REQUIRED", identity, str(exc), "Record the explicit tag beside the detailed evidence label.")
        if kind == "verdict" and row.get("verdict") == "weak":
            add("WEAK_VERDICT", identity, "Weak is unfinished work, not a final state.", row.get("decider") or "Name and perform the deciding test.")
        if kind == "datapoint" and row.get("null") is True and row.get("could_detect") is False:
            add("NULL_UNDERPOWERED", identity, "This null could not resolve the predicted size.", row.get("next_mechanism") or "Record a test with sufficient sensitivity.")
        if kind == "result" and row.get("null") is True:
            missing = [field for field in ("scope", "next_mechanism")
                       if not isinstance(row.get(field), str) or not row[field].strip()]
            if missing:
                add("NULL_SCOPE_REQUIRED", identity, "Retained null lacks: " + ", ".join(missing),
                    "Add a linked null datapoint with scope, predicted size, sensitivity and next mechanism.")
    # Explicit, valid replacements resolve weak work without erasing its history.
    invalid = {f["key"] for f in found if f["code"] == "METHOD_RECORD_INVALID"}
    replacements = {}
    for identity, row in rows.items():
        if row.get("kind") == "verdict" and row.get("supersedes") and identity not in invalid:
            replacements.setdefault(row["supersedes"], []).append(identity)
    resolved_weak = {identity for identity, successors in replacements.items() if len(successors) == 1}
    for identity, successors in replacements.items():
        if len(successors) > 1:
            add("VERDICT_REPLACEMENT_CONFLICT", identity, "Multiple verdicts replace the same rung.",
                "Review the competing replacements and record one agreed next step.")
    # A paired follow-up supplies the missing method detail without rewriting a result.
    completed_nulls = {row.get("result") for identity, row in rows.items()
                       if row.get("kind") == "datapoint" and row.get("null") is True
                       and row.get("scope") and row.get("next_mechanism")
                       and not any(f["key"] == identity and f["code"] == "METHOD_RECORD_INVALID" for f in found)}
    return [f for f in found if not (f["code"] == "NULL_SCOPE_REQUIRED" and f["key"] in completed_nulls)
            and not (f["code"] == "WEAK_VERDICT" and f["key"] in resolved_weak)]


def findings(store, rows=None):
    from . import record_equations, record_issues, record_lanes, record_layout
    rows = rr.records(store) if rows is None else rows
    found = local_findings(store, rows)
    found.extend(record_layout.findings(store, rows))
    found.extend(record_equations.findings(store, rows))
    found.extend(record_issues.findings(store, rows))
    found.extend(record_lanes.findings(store, rows))
    return sorted(found, key=lambda f: (f["code"], f["key"], f["message"]))


def next_step(store):
    from .record_transfer import verify
    rows = rr.records(store)
    found = findings(store, rows)
    integrity = verify(store)
    for item in integrity["issues"]:
        found.insert(0, {"code": "RECORD_INTEGRITY", "key": item["key"],
                         "message": item["issue"], "action": "Review and repair the exact record bytes before continuing."})
    for identity in integrity["unresolved_conflicts"]:
        found.insert(0, {"code": "RECORD_CONFLICT", "key": identity,
                         "message": "Two versions need review.", "action": "Preserve both and record the agreed resolution."})
    notes = store.list()
    actions = [{"code": f["code"], "subject": f["key"], "why": f["message"],
                "do": f["action"], "location": notes.get(f["key"], {}).get("locator"),
                "owner": "human", "done_when": "The deciding evidence is recorded and this finding is resolved."}
               for f in found]
    return {"schema": "uriel.record-next.v1", "next_action": actions[0] if actions else None,
            "actions": actions, "method_findings": found, "work_remaining": bool(found),
            "boundary": "Read-only record completeness; no scientific certainty or Gate authority."}

"""Versioned equation records, articulated and linked to the research tree."""
from __future__ import annotations

import re

from .model_check import ModelSyntaxError, check_dimensions, equation_symbols, parse_unit
from .record_store import RecordError, canonical, digest, structured
from . import research_record as rr
from .record_layout import validate_location

SCHEMA = "uriel.record_equation.v1"
STATUSES = ("draft", "active", "retired")
_ID = re.compile(r"([a-z][a-z0-9_-]{0,47})\.([a-z][a-z0-9_-]{0,47})\.v([1-9][0-9]{0,5})\Z")
_FIELDS = {"id", "status", "statement", "equation", "variables", "tests", "compatibility", "uses"}
_EVIDENCE_KINDS = ("source", "result", "datapoint", "crosscheck")


def equation_key(identity):
    _identity(identity)
    return "eq-" + digest(identity)[:32]


def _identity(value):
    match = _ID.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise RecordError("Equation ID must be family.name.vN, starting at v1.")
    return match[1], match[2], int(match[3])


def _articulation(row):
    problems = []
    if not row["statement"].strip():
        problems.append(("EQUATION_WITHOUT_WORDS", "Write the statement in words before relying on this equation."))
    if not row["equation"].strip():
        problems.append(("WORDS_WITHOUT_EQUATION", "Write the equation corresponding to the recorded statement."))
        return problems
    try:
        symbols = equation_symbols(row["equation"])
        missing = sorted(set(symbols) - set(row["variables"]))
        if missing:
            problems.append(("EQUATION_UNDEFINED_VARIABLE", "Define meanings and units for: " + ", ".join(missing)))
        units = {name: parse_unit(value["unit"]) for name, value in row["variables"].items()}
        for problem in check_dimensions(row["equation"], units):
            problems.append(("EQUATION_DIMENSIONS", problem))
    except (ModelSyntaxError, ValueError, ZeroDivisionError) as exc:
        problems.append(("EQUATION_SYNTAX", str(exc)))
    return problems


def _validate(row, rows):
    if not isinstance(row, dict):
        raise RecordError("Equation record must be an object.")
    _identity(row.get("id"))
    if row.get("status") not in STATUSES:
        raise RecordError("Equation status must be draft, active or retired.")
    for field in ("statement", "equation"):
        if not isinstance(row.get(field), str):
            raise RecordError("Equation " + field + " must be text; use an empty draft field if unfinished.")
    if not isinstance(row.get("variables"), dict):
        raise RecordError("Equation variables must map symbols to meaning and unit.")
    for symbol, value in row["variables"].items():
        if not isinstance(symbol, str) or not symbol.strip() or not isinstance(value, dict):
            raise RecordError("Invalid equation variable.")
        if set(value) != {"meaning", "unit"} or any(not isinstance(value.get(field), str) or not value[field].strip() for field in ("meaning", "unit")):
            raise RecordError("Each equation variable needs its meaning and unit.")
    if not isinstance(row.get("compatibility"), list) or not row["compatibility"] or any(
            not isinstance(value, str) or not value.strip() for value in row["compatibility"]):
        raise RecordError("Equation compatibility needs at least one stated domain or condition.")
    if not isinstance(row.get("tests"), list):
        raise RecordError("Equation tests must be an array of record references and descriptions.")
    for test in row["tests"]:
        if (not isinstance(test, dict) or set(test) != {"record", "description"}
                or not isinstance(test.get("record"), str)
                or not isinstance(test.get("description"), str) or not test["description"].strip()
                or rows.get(test["record"], {}).get("kind") not in _EVIDENCE_KINDS):
            raise RecordError("Each equation test needs a source, result, datapoint or crosscheck record and a description.")
    if not isinstance(row.get("uses"), list):
        raise RecordError("Equation uses must be a list of stage/actor locations (empty if unused).")
    for use in row["uses"]:
        validate_location(rows, use)
    if len({canonical(use) for use in row["uses"]}) != len(row["uses"]):
        raise RecordError("Duplicate equation timeline use.")
    if row["status"] == "active":
        problems = _articulation(row)
        if problems:
            raise RecordError(problems[0][1])
        if not row["tests"]:
            raise RecordError("Active equations need at least one linked test.")


def intact(row):
    try:
        return row.get("record_sha256") == digest(canonical({name: value for name, value in row.items() if name != "record_sha256"}))
    except (AttributeError, TypeError, ValueError):
        return False


def _test_bindings(store, row):
    """Bind direct test notes and their declared evidence dependencies."""
    bindings = {}
    def capture(identity):
        note = store.get(identity)
        if note is None:
            raise RecordError("Missing equation test dependency: " + identity)
        bindings[identity] = note["sha256"]

    def source(identity):
        capture(identity)
        item = rr.obj(store, identity, "source")
        raw = store.read_attachment(identity, item["attachment"]) if item.get("attachment") else item.get("original_text")
        if not isinstance(raw, (str, bytes)) or digest(raw) != item.get("sha256"):
            raise RecordError("Equation test source bytes changed: " + identity)

    for test in row["tests"]:
        identity = test["record"]
        capture(identity)
        item = rr.obj(store, identity)
        if item["kind"] == "source":
            source(identity)
        elif item["kind"] == "result":
            if not rr.valid_result(item):
                raise RecordError("Equation test result hash drift: " + identity)
            source(item["source"])
            if item.get("prediction"):
                capture(item["prediction"])
                prediction = rr.obj(store, item["prediction"], "prediction")
                if not rr.valid_prediction(prediction):
                    raise RecordError("Equation test prediction hash drift: " + identity)
                source(prediction["control_source"])
        else:
            if item["kind"] == "datapoint":
                from .record_method import validate_existing
                validate_existing(store, identity, item)
            elif item["kind"] == "crosscheck":
                from .record_lanes import validate_crosscheck
                validate_crosscheck(store, identity, item)
            else:
                raise RecordError("Invalid equation test type: " + identity)
            for dependency in item["bindings"]:
                capture(dependency)
    return bindings


def _superseded_drafts(store, rows):
    """Completed successors resolve old draft tasks, never explicit old uses."""
    indexed = {row.get("id"): row for row in rows.values()
               if row.get("kind") == "equation" and isinstance(row.get("id"), str)}
    referenced = {ref for row in rows.values() if isinstance(row.get("equations"), list)
                  for ref in row["equations"] if isinstance(ref, str)}
    superseded = {}
    for current_id, current in sorted(indexed.items()):
        if current.get("status") != "active" or not intact(current):
            continue
        try:
            _validate(current, rows)
            if current.get("test_bindings") != _test_bindings(store, current):
                continue
            family, name, number = _identity(current_id)
            child, drafts = current, []
            while number > 1:
                expected = "{0}.{1}.v{2}".format(family, name, number - 1)
                prior = indexed.get(expected, {})
                if (child.get("previous") != expected or not intact(prior)
                        or child.get("previous_sha256") != prior.get("record_sha256")):
                    raise RecordError("Changed equation lineage")
                _validate(prior, rows)
                if prior["status"] == "draft" and expected not in referenced:
                    drafts.append(expected)
                child, number = prior, number - 1
            for identity in drafts:
                if identity not in superseded or _identity(superseded[identity])[2] < _identity(current_id)[2]:
                    superseded[identity] = current_id
        except (RecordError, TypeError, KeyError, ValueError, OSError):
            continue
    return superseded


def _prepare(store, row, previous=None):
    if not isinstance(row, dict) or set(row) - _FIELDS:
        raise RecordError("Use only the documented equation fields; version metadata is assigned by Uriel.")
    rr.obj(store, "project", "project")
    notes = store.list()
    rows = rr.records(store, notes=notes)
    supplied = dict(row)
    previous_row = None
    if previous is not None:
        family, name, number = _identity(previous)
        previous_row = rows.get(equation_key(previous), {})
        if previous_row.get("kind") != "equation" or previous_row.get("id") != previous or not intact(previous_row):
            raise RecordError("Previous equation version is missing or has drifted.")
        next_id = "{0}.{1}.v{2}".format(family, name, number + 1)
        if "id" in supplied and supplied["id"] != next_id:
            raise RecordError("Version must be the immediate successor: " + next_id)
        supplied["id"] = next_id
    else:
        _family, _name, number = _identity(supplied.get("id"))
        if number != 1:
            raise RecordError("Use equation version to create a successor of an existing v1.")
    _validate(supplied, rows)
    identity = equation_key(supplied["id"])
    if identity in notes:
        raise RecordError("Equation version already exists: " + supplied["id"])
    if any(value.get("kind") == "equation" and value.get("id") == supplied["id"] for value in rows.values()):
        raise RecordError("Duplicate equation identity in the record tree.")
    result = dict(supplied, kind="equation", schema=SCHEMA,
                  previous=previous, previous_sha256=previous_row["record_sha256"] if previous_row else None,
                  test_bindings=_test_bindings(store, supplied))
    result["record_sha256"] = digest(canonical(result))
    return identity, result


def add(store, row):
    identity, prepared = _prepare(store, row)
    return store.create(identity, prepared["id"], structured(prepared), "current")


def version(store, previous_id, row):
    identity, prepared = _prepare(store, row, previous_id)
    return store.create(identity, prepared["id"], structured(prepared), "current")


def where_used(store, equation_id):
    identity = equation_key(equation_id)
    notes = store.list()
    rows = rr.records(store, notes=notes)
    row = rows.get(identity, {})
    if row.get("kind") != "equation" or row.get("id") != equation_id:
        raise RecordError("Equation version not found: " + equation_id)
    uses = []
    for record_key, record in sorted(rows.items()):
        refs = record.get("equations", [])
        if isinstance(refs, list) and equation_id in refs:
            uses.append({"key": record_key, "locator": notes[record_key]["locator"], "kind": record.get("kind"),
                         "stage": record.get("stage"), "actor": record.get("actor")})
    return {"id": equation_id, "key": identity, "status": row.get("status"),
            "uses": row.get("uses", []), "records": uses,
            "superseded_by": _superseded_drafts(store, rows).get(equation_id),
            "findings": [value for value in findings(store, rows, include_superseded=True) if value["key"] == identity],
            "boundary": "Exact version references; no automatic upgrade to a newer equation."}


def findings(store, rows=None, *, include_superseded=False):
    notes = store.list()
    rows = rr.records(store, notes=notes) if rows is None else rows
    issues = []
    superseded = {} if include_superseded else _superseded_drafts(store, rows)
    def report(code, identity, message, action="Review this version and add a corrected successor; preserve the original."):
        issues.append({"code": code, "key": identity, "message": message, "action": action})
    known = {}
    for identity, row in sorted(rows.items()):
        if row.get("kind") != "equation":
            continue
        try:
            _validate(row, rows)
            family, name, number = _identity(row["id"])
            if identity != equation_key(row["id"]) or row["id"] in known:
                report("EQUATION_IDENTITY", identity, "Equation ID and stable key disagree or are duplicated.")
            known[row["id"]] = identity
            if not intact(row):
                report("EQUATION_DRIFT", identity, "The stored equation version has changed.")
            if row["id"] not in superseded:
                for code, message in _articulation(row):
                    report(code, identity, message)
                if not row["tests"]:
                    report("EQUATION_UNTESTED", identity, "No linked equation test is recorded.")
            bindings = row.get("test_bindings")
            if not isinstance(bindings, dict):
                raise RecordError("Equation test_bindings must be an object of exact source hashes.")
            try:
                if bindings != _test_bindings(store, row):
                    report("EQUATION_TEST_DRIFT", identity, "Linked equation test or its source dependencies changed.")
            except (RecordError, TypeError, KeyError, ValueError, OSError) as exc:
                report("EQUATION_TEST_DRIFT", identity, str(exc))
            previous = row.get("previous")
            if number == 1:
                if previous is not None or row.get("previous_sha256") is not None:
                    report("EQUATION_VERSION_CHAIN", identity, "A first version cannot name a predecessor.")
            else:
                expected = "{0}.{1}.v{2}".format(family, name, number - 1)
                prior = rows.get(equation_key(expected), {})
                if (previous != expected or not intact(prior)
                        or row.get("previous_sha256") != prior.get("record_sha256")):
                    report("EQUATION_VERSION_CHAIN", identity, "The predecessor version is missing, changed or not the immediate predecessor.")
        except (RecordError, TypeError, KeyError, ValueError) as exc:
            report("EQUATION_INVALID", identity, str(exc))
            # An invalid active row still needs a precise articulation repair.
            if isinstance(row.get("statement"), str) and not row["statement"].strip():
                report("EQUATION_WITHOUT_WORDS", identity, "Write the statement in words.")
            if isinstance(row.get("equation"), str) and not row["equation"].strip():
                report("WORDS_WITHOUT_EQUATION", identity, "Write the corresponding equation.")
    for identity, row in sorted(rows.items()):
        references = row.get("equations", [])
        if not isinstance(references, list):
            report("EQUATION_REFERENCE_INVALID", identity, "Equation references must be a list of exact version IDs.")
            continue
        for ref in references:
            if not isinstance(ref, str) or ref not in known:
                report("EQUATION_REFERENCE_MISSING", identity, "Referenced equation version is missing: " + str(ref))
    return issues

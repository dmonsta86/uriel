"""An append-only open-issues register. Rejected versions never erase issues."""
from __future__ import annotations

from . import research_record as rr
from .record_method import FINAL_VERDICTS, assert_current_verdict, text, validate_existing
from .record_store import RecordError, canonical, digest, structured


def _prefix(identity):
    return "issue-event-" + digest(identity)[:24] + "-"


def _history(store, identity, rows, check_current=True):
    initial = rows[identity]
    validate_existing(store, identity, initial)
    state = dict(initial, history=[], key=identity)
    events = sorted(((k, r) for k, r in rows.items()
                     if r.get("kind") == "issue-event" and r.get("issue_id") == identity),
                    key=lambda pair: pair[1].get("sequence", 0))
    previous = identity
    for number, (event_key, event) in enumerate(events, 1):
        if (event_key != _prefix(identity) + str(number) or type(event.get("sequence")) is not int
                or event.get("schema") != "uriel.record-issue-event.v1" or event.get("sequence") != number
                or event.get("previous") != previous or not rr.valid_result(event)
                or store.get(previous)["sha256"] != event.get("previous_sha256")):
            raise RecordError("Issue history is incomplete or changed: " + identity)
        if event.get("action") == "reopen":
            text(event, "reason")
            if state["status"] != "closed":
                raise RecordError("Only a closed issue can be reopened.")
            state.update(status="open", verdict="weak", reason=event["reason"])
        elif event.get("action") == "resolve":
            if state["status"] != "open":
                raise RecordError("Reopen the issue before recording a new resolution.")
            verdict_key = text(event, "verdict_record")
            verdict = rr.obj(store, verdict_key, "verdict")
            if not rr.valid_result(verdict):
                raise RecordError("Historical verdict itself has changed.")
            if not isinstance(event.get("whole_issue"), bool) or not isinstance(event.get("reason"), str):
                raise RecordError("Issue resolution scope is malformed.")
            # Historical resolutions stay inspectable after an explicit reopen;
            # only the last resolution can currently close the issue.
            if check_current and number == len(events):
                validate_existing(store, verdict_key, verdict)
                assert_current_verdict(store, verdict_key)
            if (verdict.get("target") != identity or verdict.get("verdict") not in FINAL_VERDICTS
                    or store.get(verdict_key)["sha256"] != event.get("verdict_sha256")):
                raise RecordError("Issue closure lacks a matching conclusive verdict.")
            version_only = verdict.get("wrong_as_built") and not event.get("whole_issue")
            if version_only and not verdict.get("next_mechanism"):
                raise RecordError("A rejected version needs its next mechanism.")
            if verdict.get("wrong_as_built") and event.get("whole_issue"):
                if not verdict.get("whole_issue_closed") or not verdict.get("closure_reason"):
                    raise RecordError("Closing the whole issue requires an explicit conclusive closure.")
                text(event, "reason")
            state.update(status="open" if version_only else "closed", verdict=verdict["verdict"],
                         verdict_record=verdict_key, evidence_path=verdict["basis"],
                         conditions=verdict.get("conditions", []),
                         next_mechanism=verdict.get("next_mechanism", state.get("next_mechanism", "")),
                         decider=verdict.get("decider", state["decider"]))
        else:
            raise RecordError("Unknown issue event action.")
        state["history"].append(event_key)
        previous = event_key
    return state


def list_issues(store, include_closed=False, rows=None):
    rows = rr.records(store) if rows is None else rows
    issues = []
    for identity, row in sorted(rows.items()):
        if row.get("kind") != "issue":
            continue
        try:
            state = _history(store, identity, rows)
        except (ValueError, TypeError, KeyError, OSError) as exc:
            # Never disappear from the open register because of a damaged closure.
            state = dict(row, key=identity, status="open", history_error=str(exc))
        if include_closed or state["status"] != "closed":
            issues.append(state)
    return {"issues": issues, "include_closed": include_closed,
            "boundary": "Declared scoped verdicts; original issues and all events remain in the tree."}


def _append(store, identity, event):
    rows = rr.records(store)
    if rows.get(identity, {}).get("kind") != "issue":
        raise RecordError("Issue not found: " + identity)
    # A stale conclusion may be explicitly reopened. Preserve its exact prior
    # bytes while allowing a new review to supply current evidence.
    state = _history(store, identity, rows, check_current=False)
    number = len(state["history"]) + 1
    previous = state["history"][-1] if state["history"] else identity
    event_key = _prefix(identity) + str(number)
    event = dict(event, schema="uriel.record-issue-event.v1", kind="issue-event", issue_id=identity,
                 sequence=number, previous=previous, previous_sha256=store.get(previous)["sha256"])
    event["record_sha256"] = digest(canonical(event))
    trial_rows = dict(rows, **{event_key: event})
    # Recompute the proposed state before any write. The synthetic event itself is
    # only looked up as a parent if a later event exists, which it cannot yet do.
    proposed = _history(store, identity, trial_rows)
    store.create(event_key, "Issue event: " + identity, structured(event), identity)
    return proposed


def close(store, identity, verdict_key, whole_issue=False, reason=""):
    if not isinstance(whole_issue, bool):
        raise RecordError("whole_issue must be boolean.")
    verdict = rr.obj(store, verdict_key, "verdict")
    validate_existing(store, verdict_key, verdict)
    return _append(store, identity, {"action": "resolve", "verdict_record": verdict_key,
                                    "verdict_sha256": store.get(verdict_key)["sha256"],
                                    "whole_issue": whole_issue, "reason": reason})


def reopen(store, identity, reason):
    text({"reason": reason}, "reason")
    return _append(store, identity, {"action": "reopen", "reason": reason})


def findings(store, rows=None):
    rows = rr.records(store) if rows is None else rows
    found = []
    for issue in list_issues(store, include_closed=True, rows=rows)["issues"]:
        identity = issue["key"]
        if issue.get("history_error"):
            found.append({"code": "ISSUE_HISTORY_INVALID", "key": identity,
                          "message": issue["history_error"], "action": "Review the retained issue history and linked verdict."})
        if issue["status"] == "open":
            found.append({"code": "OPEN_ISSUE", "key": identity, "message": issue["issue"],
                          "action": issue.get("next_mechanism") or issue.get("decider") or "Name the deciding test."})
    for identity, row in rows.items():
        if row.get("kind") == "issue-event" and rows.get(row.get("issue_id"), {}).get("kind") != "issue":
            found.append({"code": "ISSUE_HISTORY_INVALID", "key": identity,
                          "message": "Issue event has no parent issue.", "action": "Restore and review the original issue."})
    return found

"""Optional timeline and actor notes in the existing authoritative record tree."""
from __future__ import annotations

from .record_store import RecordError, canonical, digest, key, parse_structured, structured
from . import research_record as rr

LAYOUT_KEY = "method-layout"
LAYOUT_SCHEMA = "uriel.record_layout.v1"


def _identifier(value):
    key(value)
    if len(value) > 60:
        raise RecordError("Stage and actor IDs must be at most 60 characters.")
    return value


def stage_key(identity):
    return "stage-" + _identifier(identity)


def actor_key(identity):
    return "actor-" + _identifier(identity)


def cell_key(stage, actor):
    return "cell-" + digest(canonical([_identifier(stage), _identifier(actor)]))[:32]


def _definitions(values, name):
    if not isinstance(values, list) or not values:
        raise RecordError(name + " must be a nonempty JSON array.")
    result, seen = [], set()
    for value in values:
        row = {"id": value, "title": value} if isinstance(value, str) else value
        if not isinstance(row, dict) or set(row) - {"id", "title", "description"}:
            raise RecordError(name + " entries need id, title and optional description.")
        identity = _identifier(row.get("id"))
        title = row.get("title", identity)
        description = row.get("description", "")
        if not isinstance(title, str) or not title.strip() or "\n" in title or "\r" in title:
            raise RecordError(name + " titles must be nonempty single lines.")
        if not isinstance(description, str):
            raise RecordError(name + " descriptions must be text.")
        if identity in seen:
            raise RecordError("Duplicate " + name.lower() + " ID: " + identity)
        seen.add(identity)
        result.append({"id": identity, "title": title, "description": description})
    return result


def layout(store, stages, actors):
    """Create a stage/actor grid, validating the complete plan before any write.

    The template is optional and create-only. Repeating the same request fills
    only missing generated notes after an interrupted write; user additions to
    existing notes survive. A changed catalog requires deliberate review.
    """
    project = rr.obj(store, "project", "project")
    stage_rows = _definitions(stages, "Stages")
    actor_rows = _definitions(actors, "Actors")
    catalog = {"kind": "layout", "schema": LAYOUT_SCHEMA,
               "stages": stage_rows, "actors": actor_rows,
               "question_sha256": project["question_sha256"]}
    plan = [(LAYOUT_KEY, "Timeline and actors", catalog, "current")]
    for index, stage in enumerate(stage_rows):
        plan.append((stage_key(stage["id"]), stage["title"],
                     dict(stage, kind="stage", order=index, schema=LAYOUT_SCHEMA), LAYOUT_KEY))
    for actor in actor_rows:
        plan.append((actor_key(actor["id"]), actor["title"],
                     dict(actor, kind="actor", schema=LAYOUT_SCHEMA), LAYOUT_KEY))
    for stage in stage_rows:
        for actor in actor_rows:
            plan.append((cell_key(stage["id"], actor["id"]),
                         actor["title"] + " at " + stage["title"],
                         {"kind": "stage-actor", "schema": LAYOUT_SCHEMA,
                          "stage": stage["id"], "actor": actor["id"]}, stage_key(stage["id"])))
    existing = store.list()
    if "current" not in existing:
        raise RecordError("Initialize the research record before creating its layout.")
    for identity, _title, expected, _parent in plan:
        if identity in existing:
            current = parse_structured(existing[identity]["content"])
            if any(current.get(field) != value for field, value in expected.items()):
                raise RecordError("Existing layout differs at " + identity + "; preserve and review it.")
    created, retained = [], []
    for identity, title, row, parent in plan:
        if identity in existing:
            retained.append(identity)
        else:
            store.create(identity, title, structured(row), parent)
            created.append(identity)
    return {"layout": LAYOUT_KEY, "created": created, "retained": retained,
            "stages": [row["id"] for row in stage_rows],
            "actors": [row["id"] for row in actor_rows],
            "boundary": "A layout organizes records; empty cells assert no finding."}


def validate_location(rows, location):
    """Check a declared stage/actor against the installed optional template."""
    if not isinstance(location, dict) or set(location) - {"stage", "actor"}:
        raise RecordError("A timeline use needs stage and optional actor.")
    stage = _identifier(location.get("stage"))
    actor = _identifier(location["actor"]) if "actor" in location else None
    if LAYOUT_KEY not in rows:
        return
    if rows.get(stage_key(stage), {}).get("kind") != "stage":
        raise RecordError("Unknown timeline stage: " + stage)
    if actor is not None:
        if (rows.get(actor_key(actor), {}).get("kind") != "actor"
                or rows.get(cell_key(stage, actor), {}).get("kind") != "stage-actor"):
            raise RecordError("Unknown actor at timeline stage: " + actor + " at " + stage)


def where(store, query):
    """Return exact stage/actor matches and explicitly linked records."""
    if not isinstance(query, str) or not query.strip():
        raise RecordError("Supply an actor or stage ID or title.")
    notes = store.list()
    rows = rr.records(store, notes=notes)
    wanted = query.casefold().strip()
    matches = []
    for identity, row in sorted(rows.items()):
        if row.get("kind") not in ("stage", "actor"):
            continue
        names = (identity, row.get("id", ""), row.get("title", ""), notes[identity]["title"])
        if wanted in [name.casefold() for name in names if isinstance(name, str)]:
            matches.append({"key": identity, "kind": row["kind"], "id": row["id"],
                            "title": notes[identity]["title"], "locator": notes[identity]["locator"]})
    stage_ids = {row["id"] for row in matches if row["kind"] == "stage"}
    actor_ids = {row["id"] for row in matches if row["kind"] == "actor"}
    related = []
    for identity, row in sorted(rows.items()):
        locations = [row]
        if isinstance(row.get("uses"), list):
            locations += [value for value in row["uses"] if isinstance(value, dict)]
        if isinstance(row.get("location"), dict):
            locations.append(row["location"])
        if identity not in {value["key"] for value in matches} and not any(
                (isinstance(value.get("stage"), str) and value["stage"] in stage_ids)
                or (isinstance(value.get("actor"), str) and value["actor"] in actor_ids) for value in locations):
            continue
        related.append({"key": identity, "locator": notes[identity]["locator"], "record": row})
    return {"query": query, "matches": matches, "records": related,
            "boundary": "Explicit record links, including retained failed and historical versions."}


def findings(store, rows=None):
    rows = rr.records(store) if rows is None else rows
    catalog = rows.get(LAYOUT_KEY)
    if catalog is None:
        return []
    issues = []
    try:
        stages = _definitions(catalog.get("stages"), "Stages")
        actors = _definitions(catalog.get("actors"), "Actors")
        if catalog.get("kind") != "layout":
            raise RecordError("Layout record kind differs.")
        for index, stage in enumerate(stages):
            row = rows.get(stage_key(stage["id"]), {})
            if row.get("kind") != "stage" or row.get("id") != stage["id"] or row.get("order") != index:
                raise RecordError("Missing or changed stage: " + stage["id"])
        for actor in actors:
            row = rows.get(actor_key(actor["id"]), {})
            if row.get("kind") != "actor" or row.get("id") != actor["id"]:
                raise RecordError("Missing or changed actor: " + actor["id"])
        for stage in stages:
            for actor in actors:
                cell = rows.get(cell_key(stage["id"], actor["id"]), {})
                if cell.get("kind") != "stage-actor" or cell.get("stage") != stage["id"] or cell.get("actor") != actor["id"]:
                    raise RecordError("Missing or changed actor cell: " + actor["id"] + " at " + stage["id"])
    except (RecordError, KeyError, TypeError) as exc:
        issues.append({"code": "LAYOUT_INCOMPLETE", "key": LAYOUT_KEY, "message": str(exc),
                       "action": "Review the layout and rerun the original layout files to restore missing cells."})
    return issues

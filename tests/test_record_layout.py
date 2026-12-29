"""Timeline/actor templates preserve note identity and user additions."""
from __future__ import annotations

import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from uriel import record_layout as layout
from uriel import research_record as rr
from uriel.record_store import Folder, RecordError, Trilium, parse_structured, signature, structured
from tests.test_research_record import MockETAPI


class RecordLayoutTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Folder(Path(self.temp.name) / "record")
        rr.initialize(self.store, "synthetic", "Does calibration change the synthetic offset?\n", "evidence-neutral")
        self.stages = [{"id": "calibration", "title": "Calibration"}, {"id": "trial", "title": "Offset trial"}]
        self.actors = [{"id": "sensor", "title": "Sensor"}, "reference"]

    def test_grid_is_optional_ordered_and_preserves_question(self):
        before = self.store.get("question")
        report = layout.layout(self.store, self.stages, self.actors)
        self.assertEqual(len(report["created"]), 9)
        self.assertEqual(len(self.store.list()), 19)
        self.assertEqual(self.store.get("question"), before)
        rows = rr.records(self.store)
        self.assertEqual(rows["stage-trial"]["order"], 1)
        cell = rows[layout.cell_key("trial", "sensor")]
        self.assertEqual(cell["stage"], "trial")
        self.assertEqual(cell["actor"], "sensor")
        self.assertEqual(layout.findings(self.store), [])

    def test_repeat_retains_human_additions_and_fills_partial_plan(self):
        original_create = self.store.create
        calls = []
        def interrupted(*args, **kwargs):
            calls.append(args[0])
            if len(calls) == 4:
                raise RecordError("Synthetic interrupted operation")
            return original_create(*args, **kwargs)
        with patch.object(self.store, "create", side_effect=interrupted):
            with self.assertRaises(RecordError):
                layout.layout(self.store, self.stages, self.actors)
        partial = self.store.list()
        self.assertEqual(layout.findings(self.store)[0]["code"], "LAYOUT_INCOMPLETE")
        report = layout.layout(self.store, self.stages, self.actors)
        self.assertEqual(len(report["retained"]), 3)
        for identity in report["retained"]:
            self.assertEqual(self.store.get(identity), partial[identity])
        cell_id = layout.cell_key("trial", "sensor")
        cell = self.store.get(cell_id)
        body = dict(parse_structured(cell["content"]), notes="Human's exact addition.\n")
        self.store.update(cell_id, structured(body), signature(cell))
        before = self.store.list()
        repeated = layout.layout(self.store, self.stages, self.actors)
        self.assertEqual(repeated["created"], [])
        self.assertEqual(self.store.list(), before)

    def test_invalid_catalog_is_refused_before_any_writes(self):
        before = self.store.list()
        bad_values = [[], "trial", [None], ["trial", "trial"], ["../trial"],
                      [{"id": "trial", "title": "two\nlines"}],
                      [{"id": "trial", "title": ""}],
                      [{"id": "trial", "description": 3}],
                      [{"id": "trial", "unknown": "value"}], ["t" * 61]]
        for values in bad_values:
            with self.subTest(values=values):
                with self.assertRaises(RecordError):
                    layout.layout(self.store, values, self.actors)
                self.assertEqual(self.store.list(), before)
        with self.assertRaises(RecordError):
            layout.layout(self.store, self.stages, ["sensor", "sensor"])
        self.assertEqual(self.store.list(), before)

    def test_existing_conflict_refuses_entire_plan(self):
        self.store.create("actor-sensor", "Other note", structured({"kind": "actor", "id": "other"}), "current")
        before = self.store.list()
        with self.assertRaises(RecordError):
            layout.layout(self.store, self.stages, self.actors)
        self.assertEqual(self.store.list(), before)

    def test_changed_stage_order_does_not_rewrite_existing_layout(self):
        layout.layout(self.store, self.stages, self.actors)
        before = self.store.list()
        with self.assertRaises(RecordError):
            layout.layout(self.store, list(reversed(self.stages)), self.actors)
        self.assertEqual(self.store.list(), before)

    def test_where_follows_stage_actor_and_equation_uses(self):
        layout.layout(self.store, self.stages, self.actors)
        rr.add_record(self.store, "offset", {"kind": "lead", "idea": "Synthetic offset", "owner": "human",
                                             "status": "queued", "stage": "trial", "actor": "sensor"})
        self.store.create("example-equation", "Example equation use", structured({
            "kind": "equation", "uses": [{"stage": "trial", "actor": "sensor"}]}), "current")
        for query in ("trial", "stage-trial", "Offset trial", "sensor", "Sensor"):
            with self.subTest(query=query):
                report = layout.where(self.store, query)
                keys = {row["key"] for row in report["records"]}
                self.assertIn("offset", keys)
                self.assertIn("example-equation", keys)
                self.assertIn(layout.cell_key("trial", "sensor"), keys)
        self.assertEqual(layout.where(self.store, "unknown")["records"], [])
        with self.assertRaises(RecordError):
            layout.where(self.store, " ")

    def test_locations_are_optional_but_validate_installed_template(self):
        layout.validate_location({}, {"stage": "trial", "actor": "sensor"})
        layout.layout(self.store, self.stages, self.actors)
        rows = rr.records(self.store)
        layout.validate_location(rows, {"stage": "trial"})
        layout.validate_location(rows, {"stage": "trial", "actor": "sensor"})
        for value in ({"actor": "sensor"}, {"stage": "absent"}, {"stage": "trial", "actor": "absent"},
                      {"stage": "../escape"}, {"stage": "trial", "extra": "value"}):
            with self.subTest(value=value), self.assertRaises(RecordError):
                layout.validate_location(rows, value)

    def test_mock_etapi_same_grid_and_exact_repeat(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), MockETAPI)
        server.notes, server.content, server.attachments, server.blobs, server.revisions = {}, {}, {}, {}, []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        live = Trilium("http://127.0.0.1:" + str(server.server_port), "synthetic", token="synthetic-test-token")
        rr.initialize(live, "synthetic", "Synthetic question", "evidence-neutral")
        layout.layout(live, ["trial"], ["sensor"])
        before = live.list()
        self.assertEqual(layout.layout(live, ["trial"], ["sensor"])["created"], [])
        self.assertEqual(before, live.list())
        self.assertEqual(live.get(layout.cell_key("trial", "sensor"))["parents"], [live.id("stage-trial")])
        self.assertEqual(layout.findings(live), [])


if __name__ == "__main__":
    unittest.main()

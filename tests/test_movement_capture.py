import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from tools.movement_capture import summarize


class MovementCaptureTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.jsonl"
        self.start = dict(kind="start", tick=0, tick_limit=1800, room="SU_A20", campaign="White")
        self.tick = dict(kind="tick", tick=1, room="SU_A20", input_x=1, input_y=0,
                         jump=False, grab=False, throw_item=False,
                         **{key: dict(x=12.0, y=40.0) for key in
                            ("a_position", "a_velocity", "b_position", "b_velocity")})

    def write(self, *rows):
        self.path.write_text("".join(json.dumps(dict(schema=1, **row)) + "\n" for row in rows), encoding="utf-8")

    def test_shortcut_observation_with_incomplete_flush(self):
        self.write(self.start, self.tick, dict(kind="shortcut_enter", tick=1, room="SU_A20"),
                   dict(kind="room_changed", tick=1, room="SU_A33", from_room="SU_A20"))
        result = summarize(self.path)
        self.assertEqual(result["rooms"], ["SU_A20", "SU_A33"])
        self.assertEqual(result["ticks"], 1)
        self.assertEqual(len(result["events"]), 2)
        self.assertFalse(result["complete"])

    def test_normal_finish(self):
        self.write(self.start, self.tick, dict(kind="end", tick=1, reason="disarmed"))
        self.assertTrue(summarize(self.path)["complete"])

    def test_reject_gap_and_missing_chunk(self):
        for tick in (dict(self.tick, tick=2), dict(self.tick, b_position=None)):
            self.write(self.start, tick)
            with self.assertRaises(ValueError):
                summarize(self.path)

    def test_keeps_input_and_throw_event_separate(self):
        self.write(self.start, dict(self.tick, throw_button=True, throw_occurred=False),
                   dict(self.tick, tick=2, throw_button=False, throw_occurred=True, thrown_type="Spear"))
        result = summarize(self.path)
        self.assertEqual(result["throw_input_ticks"], 0)
        self.assertEqual(result["throw_button_ticks"], 1)
        self.assertEqual(result["actual_throws"], [{"tick": 2, "room": "SU_A20", "thrown_type": "Spear"}])

    def test_legacy_throw_event_not_observable(self):
        self.write(self.start, self.tick)
        self.assertIsNone(summarize(self.path)["actual_throws"])

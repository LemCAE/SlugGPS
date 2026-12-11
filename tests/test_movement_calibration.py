import unittest

from tools.movement_calibration import action, continuous_segments, pounce_launch


def tick(number, *, jump=False, speed=0, threw=None):
    result = dict(tick=number, room="FIXTURE", jump=jump, throw_button=number == 2,
                  a_position=dict(x=110, y=108), b_position=dict(x=93, y=108),
                  a_velocity=dict(x=speed, y=3 if speed else 0),
                  b_velocity=dict(x=speed, y=4 if speed else 0))
    if threw is not None:
        result.update(throw_occurred=bool(threw), thrown_type=threw)
    return result


class CalibrationExtractionTests(unittest.TestCase):
    def test_same_room_shortcut_is_a_discontinuity(self):
        segments = continuous_segments([tick(i) for i in range(1, 6)], [{"tick": 3}])
        self.assertEqual([[r["tick"] for r in s] for s in segments], [[1, 2, 3], [4, 5]])

    def test_release_signature_and_actual_throws(self):
        rows = [tick(1, jump=True, threw=""), tick(2, speed=9, threw=""), tick(3, threw="Rock")]
        self.assertTrue(pounce_launch(*rows[:2]))
        report = action(rows, 0, 2, "pounce", launch=1, end_evidence="test")
        self.assertEqual(report["throws"], [{"tick": 3, "type": "Rock", "ticks_after_launch": 1}])
        self.assertEqual(report["trace"][1]["a_velocity_tiles_per_second"], [18, 6])
        del rows[1]["throw_occurred"]
        self.assertIsNone(action(rows, 0, 2, "pounce", launch=1, end_evidence="test")["throws"])

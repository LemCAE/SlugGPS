import unittest

from navigation_builder.calibration import portal_observations, simulated_pounce, synthetic_trial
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


class CalibrationTrialTests(unittest.TestCase):
    def test_synthetic_gap_variants_use_sweep_and_support(self):
        wide = synthetic_trial(range(9, 14))
        self.assertEqual((wide["status"], wide["accepted"]), ("ROBUST_IN_FIXTURE", 9))
        narrow = synthetic_trial(range(10, 11))
        shifted = synthetic_trial(range(11, 12))
        self.assertEqual((narrow["status"], narrow["accepted"]), ("CRITICAL", 6))
        self.assertEqual((shifted["status"], shifted["accepted"]), ("CRITICAL", 3))
        nominal = next(v for v in shifted["variants"] if v["throw_ticks"] == (4, 9) and not v["start_offset_world"])
        self.assertEqual(nominal["outcome"], "support_or_impact_rejected")
        collision = synthetic_trial(range(9, 14), obstacle=True)
        self.assertEqual(collision["accepted"], 0)
        self.assertTrue(all("solid_penetration" in v["rejections"] for v in collision["variants"]))

    def test_delayed_recoil_changes_physics_only_from_throw_tick(self):
        baseline = simulated_pounce(1)["frames"]
        delayed = simulated_pounce(1, throw_ticks=(4, 9))["frames"]
        self.assertEqual(delayed[:4], baseline[:4])
        self.assertEqual(delayed[4]["p0"], baseline[4]["p0"])
        self.assertAlmostEqual(delayed[4]["v0"][0] - baseline[4]["v0"][0], 8)
        self.assertNotEqual(delayed[5]["p0"], baseline[5]["p0"])

    def test_portal_witness_requires_room_and_tile_alignment(self):
        a, b, c = "FIX_A", "FIX_B", "FIX_C"
        model = {"room": f"white/SU/{b}", "portals": [
            {"slot": 7, "status": "exported", "target": f"white/SU/{a}", "mouths": [[1, 4]]},
            {"slot": 3, "status": "exported", "target": f"white/SU/{c}", "mouths": [[5, 4]]},
        ]}
        arrival = {"after_tick": 10, "before_cells": {"room": a, "chunks": [[3, 2], [3, 2]]},
                   "after_cells": {"room": b, "chunks": [[1, 4], [2, 4]]},
                   "events": [{"kind": "room_changed", "room": b, "from_room": a},
                              {"kind": "shortcut_exit", "room": b}]}
        departure = {"after_tick": 50, "before_cells": {"room": b, "chunks": [[5, 4], [5, 4]]},
                     "after_cells": {"room": c, "chunks": [[2, 3], [2, 3]]},
                     "events": [{"kind": "room_changed", "room": c, "from_room": b},
                                {"kind": "shortcut_enter", "room": b, "has_shortcut_tile": True,
                                 "shortcut_x": 5, "shortcut_y": 4}]}
        captures = [{"capture": "fixture", "room_segments": [{"room": b, "start": 11, "end": 50}],
                     "transitions": [arrival, departure]}]
        witness, = portal_observations(captures, model)
        self.assertEqual((witness["from_slot"], witness["to_slot"]), (7, 3))
        departure["events"][1]["shortcut_x"] = 6
        self.assertEqual(portal_observations(captures, model), [])

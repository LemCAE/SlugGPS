import math
import unittest

from navigation_builder.motion import CRAWL, STANDARD, motion_library
from research.movement.export_trajectories import build_all_artifacts


class MotionTests(unittest.TestCase):
    def test_matches_research_until_flat_ground_interference(self):
        library = motion_library()
        reference = build_all_artifacts()["records"]
        for name in ("stand_hold", "stand_tap", "pounce_throw_right"):
            target = next(t for t in library.trajectories if t.id == name)
            source = reference[("pounce_1throw" if name == "pounce_throw_right" else name) + "_white"]
            for i, frame in enumerate(source["frames"][:-1]):
                self.assertEqual(target.frames[i].head, frame["p0"])
                self.assertEqual(target.frames[i].hips, frame["p1"])
                self.assertEqual(target.frames[i].v_hips, frame["v1"])
            self.assertGreater(len(target.frames), len(source["frames"]))

    def test_start_resource_and_direction_contracts(self):
        library = motion_library()
        left, right = [t for t in library.trajectories if t.id.startswith("pounce_throw")]
        self.assertEqual(left.pose, CRAWL)
        self.assertEqual(left.pre_launch.v_head, (0, 0))
        self.assertNotEqual(left.frames[0].head, left.pre_launch.head)
        self.assertEqual(right.environment, STANDARD)
        self.assertEqual((right.resources.required, right.resources.committed, right.resources.consumed), (1, 1, 1))
        self.assertEqual(right.controls[0].throws, 1)
        self.assertTrue(all(c.throws == 0 for c in right.controls[1:]))
        for a, b in zip(left.frames, right.frames):
            self.assertTrue(math.isclose(a.head[0] + b.head[0], 20))
            self.assertTrue(math.isclose(a.hips[1], b.hips[1]))
        with self.assertRaisesRegex(ValueError, "Unsupported movement profile"):
            motion_library("rivulet")

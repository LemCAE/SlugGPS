import unittest

from navigation_builder.collision import check_sweep, make_sweep, validate_prefix
from navigation_builder.dataset import decode_geometry
from navigation_builder.envelope import landing_envelope
from navigation_builder.geometry import extract
from navigation_builder.motion import motion_library


def from_rows(*rows):
    legend = {".": "0", "#": "1", "=": "3", "s": "2", "!": "1,11", "O": "4,3", ":": "1,3", "E": "1,3,4"}
    width = len(rows[0])
    cells = "|".join(legend[row[x]] for x in range(width) for row in rows)
    terrain, _ = decode_geometry(["test", f"{width}*{len(rows)}|-1|0", *([""] * 9), cells])
    return extract(terrain)


def checked(geometry, a, b, r=9, floors=None):
    return check_sweep(geometry, (0, 0), make_sweep(((a, b, r, floors),)))


class CollisionTests(unittest.TestCase):
    def test_high_speed_collision_and_tangent(self):
        g = from_rows(".......", "...#...", ".......")
        self.assertEqual(checked(g, (20, 30), (120, 30)).reason, "solid_penetration")
        self.assertIsNone(checked(g, (20, 49), (120, 49)).reason)
        self.assertEqual(checked(g, (20, 48.9), (120, 48.9)).reason, "solid_penetration")
        self.assertIsNone(checked(g, (9, 8), (9, 52), r=8).reason)

    def test_slope_occupied_half_and_open_half(self):
        g = from_rows(".....", ".....", ".#s..", "..#..", ".....")
        self.assertIsNone(checked(g, (58, 58), (61, 57), r=2).reason)
        self.assertEqual(checked(g, (44, 44), (50, 45), r=2).reason, "slope_penetration")
        unresolved = from_rows(".....", ".....", "..s..", ".....", ".....")
        self.assertEqual(checked(unresolved, (44, 44), (50, 45), r=2).reason, "unresolved_slope")

    def test_one_way_direction_and_high_speed_interception(self):
        g = from_rows(".......", ".......", "...=...", ".......", ".......")
        self.assertEqual(checked(g, (70, 90), (70, 10), floors=90).reason, "one_way_interception")
        self.assertIsNone(checked(g, (70, 10), (70, 90), floors=10).reason)
        self.assertIsNone(checked(g, (70, 90), (70, 10)).reason)
        self.assertIsNone(checked(g, (70, 90), (70, 69), floors=90).reason)

    def test_prefix_start_terminal_and_head_collision(self):
        lib = motion_library()
        traj = next(t for t in lib.trajectories if t.id == "stand_hold")
        prefix = next(p for p in landing_envelope()[("stand", 0, (0, 0))] if p.trajectory == traj.id)
        room = from_rows(".....", ".....", ".....", ".....", "##!##")
        origin = (2, 1)
        result = validate_prefix(room, origin, traj, prefix, lib.profile)
        self.assertIsNone(result.reason)
        self.assertEqual(result.hazards, {(2, 0)})
        self.assertEqual(validate_prefix(room, (2, 2), traj, prefix, lib.profile).reason, "start_support_missing")
        ceiling = from_rows(".....", "..#..", ".....", ".....", "#####")
        self.assertEqual(validate_prefix(ceiling, origin, traj, prefix, lib.profile).reason, "solid_penetration")

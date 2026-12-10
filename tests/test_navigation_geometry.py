import tempfile
import unittest
from collections import Counter
from pathlib import Path

from navigation_builder.dataset import Dataset
from navigation_builder.fixtures import build_fixtures
from navigation_builder.geometry import Feature as F, environment, extract, geometry_svg

SNAPSHOT = Path("runtime/navigation-builder/phase0")


class GeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        root = Path(directory.name)
        build_fixtures(Path("tests/fixtures/navigation/rooms.json"), root)
        cls.dataset = Dataset(root)

    def test_slope_orientation_and_clearance(self):
        room = self.dataset.room("fixture/TEST/SLOPES_AND_CLEARANCE")
        geometry = extract(room.terrain)
        self.assertEqual(geometry.slopes[geometry.index(2, 5)], "lower_left")
        self.assertEqual(geometry.slopes[geometry.index(7, 5)], "lower_right")
        self.assertIn(geometry.index(11, 5), geometry.anomalies["unresolved_slope"])
        self.assertIn(geometry.index(13, 5), geometry.anomalies["unknown_tile_code"])
        self.assertEqual(geometry.raw(13, 5), [99, 42])
        self.assertFalse(geometry.at(13, 5) & F.OPEN)
        self.assertTrue(geometry.at(1, 1) & F.CORRIDOR_H)
        self.assertFalse(geometry.at(1, 1) & F.CLEAR_ABOVE)
        self.assertTrue(geometry.at(4, 1) & F.OPEN)
        self.assertFalse(geometry.at(4, 1) & F.CORRIDOR_H)
        self.assertIn("lower_right", geometry_svg(room, geometry))

    def test_beams_support_pipe_water_and_flags(self):
        beams = extract(self.dataset.room("fixture/TEST/FLOOR_AND_BEAMS").terrain)
        self.assertEqual(beams.at(8, 4) & (F.BEAM_V | F.BEAM_H), F.BEAM_V | F.BEAM_H)
        self.assertTrue(beams.at(8, 1) & F.SUPPORT)
        wet = self.dataset.room("fixture/TEST/TUNNEL_AND_HAZARDS")
        geometry = extract(wet.terrain)
        self.assertTrue(geometry.at(12, 1) & F.HAZARD)
        self.assertTrue(geometry.at(12, 1) & F.SOLID)
        self.assertTrue(geometry.at(6, 3) & F.PORTAL)
        self.assertTrue(geometry.at(8, 4) & F.CORRIDOR_V)
        self.assertIn("water_model_missing", environment(wet)["unresolved"])


@unittest.skipUnless((SNAPSHOT / "dataset.json.gz").is_file(), "Phase 0 snapshot not unpacked")
class SnapshotGeometryTests(unittest.TestCase):
    def test_regression_rooms(self):
        dataset = Dataset(SNAPSHOT)
        for key, width, height, exits in (
            ("white/SB/SB_H02", 204, 78, 4),
            ("white/LF/LF_H01", 430, 35, 4),
            ("white/SU/SU_A20", 54, 35, 4),
        ):
            with self.subTest(room=key):
                room = dataset.room(key)
                geometry = extract(room.terrain)
                self.assertEqual((geometry.width, geometry.height), (width, height))
                self.assertEqual(Counter(p["kind"] for p in room.terrain["shortcuts"])["exit"], exits)
                self.assertTrue(list(geometry.points(F.SUPPORT)))
                self.assertTrue(geometry.slopes)
                self.assertEqual(len(list(geometry.points(F.HAZARD))),
                                 sum(11 in room.terrain["palette"][i][1:] for i in room.terrain["cells"]))
                for pipe in room.terrain["shortcuts"]:
                    self.assertTrue(geometry.at(*pipe["start"]) & F.PORTAL)
        grass = extract(dataset.room("white/LF/LF_H01").terrain)
        self.assertEqual(len(list(grass.points(F.HAZARD))), 154)

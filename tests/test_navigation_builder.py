from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree

from navigation_builder.dataset import Dataset, terrain_path, tiles, write_json
from navigation_builder.debug import ascii_room, svg_room
from navigation_builder.fixtures import build_fixtures
from navigation_builder.stats import summarize


class PortableNavigationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        source = Path(__file__).parent / "fixtures/navigation/rooms.json"
        build_fixtures(source, self.root)
        self.dataset = Dataset(self.root)

    def test_fixture_round_trip_and_coordinates(self):
        self.dataset.check()
        room = self.dataset.room("fixture/TEST/TUNNEL_AND_HAZARDS")
        grid = tiles(room.terrain)
        self.assertEqual(room.room_asset["water_level_tile"], 1)
        self.assertEqual(grid[12, 1].flags, {11})
        self.assertEqual(room.terrain["nodes"], [{"index": 0, "kind": "exit", "tile": [1, 5]}])
        pipes = {tuple(pipe["start"]): pipe for pipe in room.terrain["shortcuts"]}
        self.assertEqual(pipes[6, 3]["path"], [[6, 3], [7, 3], [8, 3]])
        self.assertEqual(pipes[8, 3]["end"], [6, 3])
        self.assertIn("######!", ascii_room(room))
        self.assertEqual(ElementTree.fromstring(svg_room(room)).attrib["viewBox"], "0 0 16 7")
        report = summarize(self.dataset)
        self.assertEqual(report["room_exit_count_distribution"], {0: 4, 1: 1})
        self.assertEqual(report["tile_flags"][11]["unique_terrain_cells"], 1)

    def test_tampered_terrain_fails_validation(self):
        room = self.dataset.room("fixture/TEST/ISOLATED_SPACE")
        room.terrain["cells"].pop()
        write_json(terrain_path(self.root, room.instance["terrain"]), room.terrain)
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.dataset.check()


class NavigationExportTests(unittest.TestCase):
    def test_campaigns_share_terrain_but_keep_data_and_bad_rooms_separate(self):
        from navigation_builder.export import export_game
        from tools.discovery import ASSETS

        root = Path(self.enterContext(TemporaryDirectory()))
        game = root / "game"
        assets = game / ASSETS
        world = assets / "world/su/world_su.txt"
        world.parent.mkdir(parents=True)
        world.write_text(
            "ROOMS\nSU_A : SU_B, SU_BAD\nSU_B : SU_A\nSU_BAD : SU_A\nSU_MISSING : DISCONNECTED\n"
            "END ROOMS\nCONDITIONAL LINKS\nYellow : SU_A : SU_B : DISCONNECTED\nEND CONDITIONAL LINKS\n"
            "CREATURES\n(White)SU_A : 2-Pink\n(Yellow)SU_A : 2-Small Centipede-2\nEND CREATURES\n",
            encoding="utf-8",
        )
        folder = assets / "world/su-rooms"
        folder.mkdir()
        lines = ["SU_A", "9*1|0|1", "", "", "", "0,4,1|", "", "", "", "", "",
                 "4,3|1,4,3|0,2,1,2|4,3|1,4,3|0,11|4,3|1,5|0|"]
        (folder / "su_a.txt").write_text("\n".join(lines), encoding="utf-8")
        lines[0] = "SU_B"
        lines[1] = "9*1|-1|0"
        (folder / "su_b.txt").write_text("\n".join(lines), encoding="utf-8")
        (folder / "su_bad.txt").write_text("malformed", encoding="utf-8")
        (folder / "su_a_settings.txt").write_text(
            "PlacedObjects: Filter><65><10><9~0~0~0~Yellow, Rock><65><10><a><b, ",
            encoding="utf-8",
        )
        (assets / "GameVersion.txt").write_text("fixture-version", encoding="utf-8")
        output = root / "output"
        first = export_game(game, output)
        self.assertEqual(export_game(game, output)["content_sha256"], first["content_sha256"])
        dataset = Dataset(output)
        dataset.check()
        white = dataset.room("white/SU/SU_A")
        yellow = dataset.room("yellow/SU/SU_A")
        dry = dataset.room("white/SU/SU_B")
        self.assertEqual(white.instance["terrain"], yellow.instance["terrain"])
        self.assertEqual(white.instance["terrain"], dry.instance["terrain"])
        self.assertEqual((white.room_asset["water_level_tile"], dry.room_asset["water_level_tile"]), (0, -1))
        self.assertEqual(white.room_asset["level_items"][0]["position"], [70, 10])
        self.assertEqual(white.terrain["palette"][white.terrain["cells"][2]], [0, 2, 1, 2])
        self.assertEqual(white.instance["links"][0]["target"], "white/SU/SU_B")
        self.assertEqual(yellow.instance["links"][0]["status"], "disconnected")
        self.assertEqual(white.instance["links"][1]["status"], "rejected")
        self.assertEqual(white.instance["spawns"][0]["entries"][0]["creature"], "Pink")
        self.assertEqual(yellow.instance["spawns"][0]["entries"][0]["count"], 2)
        self.assertEqual(white.settings["placed_objects"][1]["data_fields"], ["a", "b"])
        self.assertEqual(yellow.instance["excluded_placed_object_indices"], [1])
        report = summarize(dataset)
        self.assertEqual(report["rejected_counts"], {"invalid_room_file": 4, "missing_room_file": 4})
        self.assertEqual(report["world_room_instances"], 16)
        self.assertEqual(report["directed_exit_pairs"], 16)
        self.assertEqual(report["unique_terrains"], 1)

    def test_no_valid_rooms_still_produces_diagnostics(self):
        from navigation_builder.export import export_game
        from tools.discovery import ASSETS

        root = Path(self.enterContext(TemporaryDirectory()))
        path = root / "game" / ASSETS / "world/su/world_su.txt"
        path.parent.mkdir(parents=True)
        path.write_text("ROOMS\nSU_MISSING : DISCONNECTED\nEND ROOMS\n", encoding="utf-8")
        export_game(root / "game", root / "output")
        dataset = Dataset(root / "output")
        dataset.check()
        self.assertEqual(summarize(dataset)["rejected_counts"], {"missing_room_file": 4})

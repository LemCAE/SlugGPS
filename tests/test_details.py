from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from server.app.details import InstalledDetails, read_objects, special_groups, world_details
from server.app.main import Settings, create_app
from server.app.maps import InstalledMapProvider, campaign_matches, find_region_route
from server.app.room_geometry import load_room, navigation_topology
from tests.test_core import make_provider
from tools.discovery import locate_game


def room_file(path, width, height, values, water=-1):
    cols = [values.get((x, y), "0") for x in range(width) for y in reversed(range(height))]
    lines = ["ROOM", f"{width}*{height}|{water}|0", *([""] * 9), "|".join(cols) + "|"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


class DetailFixtures(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.root = Path(directory)

    def test_native_tile_orientation_and_shortcut_types(self):
        path = self.root / "test.txt"
        room_file(path, 7, 5, {(0, 4): "4,3", (1, 4): "1,3", (2, 4): "1,4",
                               (3, 3): "4,3", (4, 3): "1,3", (5, 3): "4,3",
                               (0, 0): "4,3", (1, 0): "1,5", (6, 2): "4,3",
                               (6, 0): "3,7", (6, 4): "1,1", (3, 1): "4,3", (4, 1): "1,12"}, water=1)
        width, height, nodes, entrances, specials, geometry = load_room(path)
        self.assertEqual((width, height), (7, 5))
        self.assertEqual(nodes, ((2, 4), (1, 0), (4, 1)))
        types = {start: (kind, end, node) for kind, start, end, _, node in entrances}
        self.assertEqual(types[(0, 4)], ("exit", (2, 4), 0))
        self.assertEqual(types[(3, 3)], ("normal", (5, 3), None))
        self.assertEqual(types[(0, 0)], ("den", (1, 0), 1))
        self.assertEqual(types[(6, 2)], ("dead", (6, 2), None))
        self.assertEqual(types[(3, 1)], ("transport", (4, 1), 2))
        self.assertIn(("hive", (6, 0)), specials)
        self.assertIn("M6.5 0v1", geometry["beams"])
        self.assertEqual(geometry["water"], 1)

    def test_campaign_exclusion_and_spawn_conditions(self):
        file = self.root / "world.txt"
        file.write_text("CREATURES\n(X-Red, Saint)SU_A01 : 1-Cyan-{Night}-2, 1-Eel-{PreCycle}\n"
                        "(Yellow)LINEAGE : SU_A01 : 1 : NONE-0.2, Pink-{Night}-0.5, Green-0 : NIGHT\n"
                        "END CREATURES", encoding="utf-8")
        self.assertTrue(campaign_matches("X-Red, Saint", "white"))
        self.assertFalse(campaign_matches("X-Red, Saint", "red"))
        self.assertTrue(campaign_matches("0,2", "white"))
        _, spawns = world_details(file, "yellow")
        cyan, eel, lineage = spawns["SU_A01"][1]
        self.assertTrue(cyan["night"])
        self.assertEqual(cyan["count"], 2)
        self.assertTrue(eel["precycle"])
        self.assertTrue(lineage["night"])
        self.assertEqual(lineage["lineage"][1]["chance"], 0.5)
        self.assertEqual(dict(world_details(file, "red")[1]), {})

    def test_placed_coordinates_and_campaign_filter(self):
        props = self.root / "props.txt"
        props.write_text("PlacedObjects: Filter><10><10><20~20~0~0~Red, DangleFruit><10><10><, "
                         "DataPearl><70><22><PearlName, ScavengerOutpost><100><80><0~3, Rock><110><10><, ",
                         encoding="utf-8")
        room = {"width": 8, "height": 6, "x": 17, "y": 28}
        objects = read_objects(props, room, [], {}, "red")
        self.assertEqual({obj["group"] for obj in objects}, {"pearl", "toll", "items"})
        self.assertEqual(objects[0]["point"], [29.1, 20.5])
        self.assertIn("food", {obj["group"] for obj in read_objects(props, room, [], {}, "white")})

    def test_batch_api_and_missing_detail_have_explicit_state(self):
        provider = make_provider(self.root)
        room_file(provider.base / "a-rooms/a.txt", 12, 9, {(1, 3): "4,3", (2, 3): "1,4"})
        url = "/api/maps/white/regions/SU/details"
        with TestClient(create_app(provider, Settings(udp_port=0))) as client:
            response = client.get(url, params={"rooms": "A,B"})
            self.assertEqual(response.status_code, 200)
            entries = response.json()["rooms"]
            self.assertTrue(entries["A"]["available"])
            self.assertFalse(entries["B"]["available"])
            self.assertEqual(entries["A"]["markers"][0]["point"], [13.5, 6.5])
            self.assertEqual(entries["A"]["markers"][0]["target"]["room"], "B")
            lean = client.get(url, params={"rooms": "A", "view": "browse"}).json()["rooms"]["A"]
            self.assertNotIn("geometry", lean)
            self.assertEqual(client.get(url, params={"rooms": ",".join(str(i) for i in range(21))}).status_code, 400)

    def test_split_room_blocks_routes_from_the_wrong_side(self):
        provider = make_provider(self.root)
        layout = provider.base / "su/map_su.txt"
        layout.write_text(layout.read_text().replace("Connection: B,C,2,1", "Connection: B,C,10,1"))
        tiles = {(6, y): "1" for y in range(9)}
        tiles.update({(1, 2): "4,3", (0, 2): "1,4", (10, 1): "4,3", (11, 1): "1,4"})
        room_file(provider.base / "b-rooms/b.txt", 15, 9, tiles)
        with TestClient(create_app(provider, Settings(udp_port=0))) as client:
            params = dict(map_id="white", region="SU", target="C")
            self.assertEqual(client.get("/api/route", params=dict(params, start="A")).json()["detail"], "no_route")
            for x, code in ((3, 404), (12, 200)):
                response = client.get("/api/route", params=dict(params, start="B", start_tile_x=x, start_tile_y=1))
                self.assertEqual(response.status_code, code)

    def test_shortcuts_connect_separate_open_areas_and_grass_forms_patches(self):
        path = self.root / "shortcut.txt"
        tiles = {(3, y): "1" for y in range(5)}
        tiles.update({(2, 2): "4,3", (3, 2): "1,3", (4, 2): "4,3"})
        room_file(path, 7, 5, tiles)
        topology = navigation_topology(path)
        self.assertEqual(topology.zone(1, 1), topology.zone(5, 1))
        self.assertEqual(list(special_groups([("wormgrass", (x, 0)) for x in (1, 2, 3, 7)])),
                         [("wormgrass", (2, 0), 3), ("wormgrass", (7, 0), 1)])


class InstalledDetailsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        game = locate_game()
        if not game:
            raise unittest.SkipTest("Requires a local Rain World installation")
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.data = InstalledDetails(InstalledMapProvider(game, Path(temp.name) / "maps"))
        if cls.data.maps.version != "v1.11.8":
            raise unittest.SkipTest("Reference from native v1.11.8")

    def test_installed_su_normal_pipe_den_and_campaign_difference(self):
        white = self.data.room_detail("white", "SU", "SU_A20")
        yellow = self.data.room_detail("yellow", "SU", "SU_A20")
        self.assertGreater(len(white["geometry"]["edge"]), 100)
        pair = next(node for node in white["markers"] if node["tile"] == (41, 20))
        self.assertEqual(pair["kind"], "normal")
        self.assertEqual(pair["target"]["point"], [209.5, 700.5])
        self.assertEqual(pair["target"]["tile"], (49, 14))
        self.assertEqual(white["spawns"][0]["tile"], (25, 0))
        self.assertEqual(white["spawns"][0]["entries"][0]["creature"], "Pink")
        self.assertEqual(yellow["spawns"][0]["entries"][0]["creature"], "Small Centipede")
        self.assertEqual(yellow["spawns"][0]["entries"][0]["count"], 2)

    def test_installed_hi_shelter_and_gate_are_at_actual_exit(self):
        hi = self.data.room_detail("white", "HI", "HI_B04")
        link = next(node for node in hi["markers"] if node["tile"] == (8, 5))
        self.assertEqual(link["point"], [59.5, 71.5])
        self.assertEqual(link["target"]["room"], "HI_S03")
        self.assertEqual(link["target"]["tile"], (16, 23))
        hi_shelter = self.data.room_detail("white", "HI", "HI_S03")
        self.assertEqual(hi_shelter["anchor"], link["target"]["point"])
        gate = self.data.room_detail("white", "SU", "GATE_SU_HI")
        crossing = next(node for node in gate["markers"] if node["kind"] == "gate_crossing")
        self.assertEqual(crossing["tile"], (45, 9))
        self.assertEqual(crossing["target"]["region"], "HI")
        self.assertEqual(crossing["target"]["next_room"], "HI_B04")

    def test_farm_arrays_split_and_rain_deer_conditions(self):
        region = self.data.maps.region("white", "LF")
        split = {edge["target"]: edge["exit"] for edge in region["connections"]["LF_A11"]}
        self.assertIsNone(self.data.traversal("white", "LF", "LF_A11", split["LF_A13"], split["LF_D04"]))
        route = find_region_route(self.data.maps, "white", "LF", "LF_A13", "LF", "LF_D04", details=self.data)
        self.assertNotEqual(route["rooms"], ["LF_A13", "LF_A11", "LF_D04"])
        grass = {edge["target"]: edge["exit"] for edge in region["connections"]["LF_H01"]}
        self.assertIn("rain_deer", self.data.traversal("white", "LF", "LF_H01", grass["LF_A03"], grass["LF_A05"]))
        self.assertIn("ascent", self.data.traversal("white", "LF", "LF_H01", grass["LF_A05"], grass["LF_A03"]))

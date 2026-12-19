import json
from pathlib import Path
import tempfile
import unittest

from jsonschema import Draft202012Validator
from PIL import Image

from server.app.live import Sessions
from server.app.maps import (InstalledMapProvider, find_region_route, find_route, map_choice,
                             parse_world, parse_world_lines, position)
from server.app.protocol import Player, decode
from server.app.world import portal_records, requirements, route
from tools.discovery import locate_game
from tools.simulator import snapshot


def sample(sequence=1, session_id="test-session", **overrides):
    return {
        "protocol_version": 1, "type": "snapshot", "source": "simulator",
        "session_id": session_id, "sequence": sequence, "status": "playing", **overrides,
    }


def make_provider(directory):
    root = Path(directory)
    assets = root / "RainWorld_Data/StreamingAssets"
    sub = assets / "world/su"
    sub.mkdir(parents=True)
    (assets / "GameVersion.txt").write_text("fixture-version", encoding="utf8")
    (sub / "displayname.txt").write_text("Fixture Zone", encoding="utf8")
    (sub / "map_image_su.txt").write_text("A: 5,10,12,9\nB: 22,115,15,9\nC: 45,220,11,7\n", encoding="utf8")
    (sub / "map_su.txt").write_text(
        "A: 0><0><0><0><0><\nB: 0><0><0><0><1><\nC: 0><0><0><0><2><\n"
        "Connection: A,B,4,5,1,2,0,2\nConnection: B,C,2,1,9,6,0,2\n", encoding="utf8"
    )
    (sub / "world_su.txt").write_text("ROOMS\nA : B\nB : A, C\nC : DISCONNECTED : SHELTER\nEND ROOMS\n", encoding="utf8")
    im = Image.new("RGB", (70, 300), "#00ff00")
    im.paste((255, 0, 0), (5, 281, 17, 290))
    im.save(sub / "map_su.png")
    return InstalledMapProvider(root, root / "cache")


class ProtocolTests(unittest.TestCase):
    def test_message_examples_validate_schema_and_parser(self):
        schema = json.loads(Path("protocol/telemetry.schema.json").read_text(encoding="utf8"))
        validator = Draft202012Validator(schema)
        for packet in json.loads(Path("protocol/examples.json").read_text(encoding="utf8")):
            validator.validate(packet)
            self.assertEqual(decode(json.dumps(packet).encode()).type, packet["type"])

    def test_reject_invalid_packets(self):
        cases = [b"broken", b"[]", b"{}", b"x" * 8193, json.dumps(sample(protocol_version=True)).encode(),
                 json.dumps(sample(protocol_version=2)).encode(), json.dumps(sample(sequence=-1)).encode(),
                 json.dumps(sample(players=[{"id": "x", "is_local": True, "x": float("inf")}])).encode(),
                 json.dumps(sample(players=[{"id": "x", "is_local": 1}])).encode(),
                 json.dumps(sample(players=[{"id": "x", "is_local": True}] * 2)).encode()]
        for data in cases:
            with self.subTest(data=data[:60]), self.assertRaises(ValueError):
                decode(data)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.manager = Sessions(clock=lambda: self.now)

    def feed(self, **values):
        self.manager.receive(json.dumps(sample(**values)).encode())

    def test_game_precedence_then_fresh_simulator(self):
        self.feed(source="game")
        self.feed()
        self.assertEqual(self.manager.state()["telemetry"]["source"], "game")
        self.now += 6.1
        self.feed(sequence=2)
        self.assertEqual(self.manager.state()["telemetry"]["source"], "simulator")

    def test_out_of_order_end_and_restarted_session(self):
        self.feed(sequence=2)
        self.feed()
        self.feed(session_id="never-seen-old", sequence=9, type="session_end", status="ended")
        self.assertEqual(self.manager.state()["telemetry"]["sequence"], 2)
        self.feed(sequence=3, type="session_end", status="ended")
        self.feed(sequence=4)
        self.assertEqual(self.manager.state()["telemetry"]["type"], "session_end")
        self.feed(session_id="new", sequence=1)
        self.feed(sequence=5)
        self.assertEqual(self.manager.state()["telemetry"]["session_id"], "new")
        self.assertEqual(self.manager.ignored, 4)

    def test_full_snapshot_replaces_players_and_freshness(self):
        self.feed(players=[{"id": "first", "is_local": True}])
        self.feed(sequence=2, players=[{"id": "other", "is_local": True}])
        self.assertEqual(self.manager.state()["telemetry"]["players"][0]["id"], "other")
        self.manager.receive(b"{}")
        self.assertEqual(self.manager.rejected, 1)
        self.now += 1.6
        self.assertEqual(self.manager.state()["connection"], "stale")
        self.now += 4.4
        self.assertEqual(self.manager.state()["connection"], "disconnected")

    def test_reordered_first_snapshot_from_an_older_session(self):
        self.feed(session_id="new", session_started_ms=200, sequence=2)
        self.feed(session_id="late", session_started_ms=199, sequence=12)
        self.assertEqual(self.manager.state()["telemetry"]["session_id"], "new")


class MapTests(unittest.TestCase):
    def test_watcher_portal_kinds_and_runtime_destinations(self):
        def warp(region="NULL", room="NULL", ripple="false"):
            fields = ["0", "0", "Watcher", "Watcher", region, room] + ["0"] * 19 + [ripple]
            return "WarpPoint><10><20><" + "~".join(fields)

        self.assertEqual(list(portal_records("WSSR_LAB6", warp("WORA"))),
                         [("WSSR_LAB6", "warp", "WORA", None, None)])
        self.assertEqual(list(portal_records("WSKA_D07", warp(ripple="true"))),
                         [("WSKA_D07", "ripple", "WRSA", "WRSA_L01", None)])
        self.assertEqual(list(portal_records("WGWR_C09", warp())),
                         [("WGWR_C09", "rot", "WORA", None, None)])
        target = "DynamicWarpTarget><1><2><0~0~0~false~true"
        self.assertEqual(list(portal_records("WGWR_A08", target)),
                         [("WGWR_A08", "bad", None, None, "0")])
        echo = "SpinningTopSpot><1><2><0~0~Watcher~NULL~NULL~NULL~NULL~1~true"
        self.assertEqual(list(portal_records("WARA_P09", echo)),
                         [("WARA_P09", "echoRipple", "WAUA", None, None)])


    def test_world_gate_side_follows_physical_entrance(self):
        pair = [("MS", 100, 100, 1), ("SL", 500, 200, 0)]
        self.assertEqual(requirements(pair, ["R", "5"]), {"MS": "5", "SL": "R"})
        logical = ("MS", 100, 100, None)
        self.assertEqual(requirements([logical, pair[1]], ["R", "5"]), {"MS": "5", "SL": "R"})
        self.assertEqual(requirements([logical, ("SL", 500, 200, None)], ["R", "5"]),
                         {"MS": "?", "SL": "?"})

    def test_world_gate_line_avoids_intervening_room(self):
        walls = {(x, y): ("HI", "HI_A") for x in range(3, 7) for y in range(-2, 3)}
        points = route([("SU", 0, 0, 0), ("HI", 100, 0, 1)], walls, {}, 10)
        self.assertEqual((points[0], points[-1]), ([0, 0], [100, 0]))
        self.assertGreater(max(abs(y) for x, y in points), 20)
        for (x, y), (u, v) in zip(points, points[1:]):
            self.assertTrue(x == u or y == v)

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.provider = make_provider(self.directory.name)
        self.data = self.provider.region("white", "SU")

    def test_three_depths_and_axis_transform(self):
        for room, dimensions, coordinates, expected in [
            ("A", (12, 9), (0, 0), [10, 5]),
            ("B", (15, 9), (300, 180), [24, 37]),
            ("C", (11, 7), (110, 10), [20.5, 50.5]),
        ]:
            with self.subTest(room=room):
                player = Player(id="1", room=room, is_local=True, x=coordinates[0], y=coordinates[1],
                                width_tiles=dimensions[0], height_tiles=dimensions[1], realized=True, in_shortcut=False)
                result = self.provider.resolve("white", "SU", player, "fixture-version")
                self.assertEqual(result["precision"], "position")
                self.assertEqual(result["point"], expected)

    def test_room_fallback_and_unknown_map(self):
        player = Player(id="1", room="B", is_local=True, x=90, y=12, width_tiles=14, height_tiles=9,
                        realized=True, in_shortcut=False)
        self.assertEqual(self.provider.resolve("white", "SU", player, "fixture-version")["precision"], "room")
        self.assertEqual(self.provider.resolve("white", "XX", player, "fixture-version")["precision"], "unavailable")
        unknown = player.model_copy(update={"room": "UNKNOWN"})
        self.assertEqual(self.provider.resolve("white", "SU", unknown, "fixture-version")["precision"], "unavailable")
        self.assertEqual(map_choice("Watcher"), "watcher")
        self.assertEqual(map_choice("White", "downpour"), "downpour-white")

    def test_shortcut_uses_reported_tile_only_with_matching_room(self):
        player = Player(id="p", room="A", is_local=True, realized=True, in_shortcut=True,
                        width_tiles=12, height_tiles=9, shortcut_tile_x=3, shortcut_tile_y=4)
        result = self.provider.resolve("white", "SU", player, "fixture-version")
        self.assertEqual(result["precision"], "shortcut")
        self.assertEqual(result["point"], [14.5, 8.5])
        self.assertEqual(self.provider.resolve("white", "SU", player, "other-version")["precision"], "room")
        for fields in ({"shortcut_tile_x": 12}, {"shortcut_tile_y": None}, {"width_tiles": 11}):
            sample = player.model_copy(update=fields)
            self.assertEqual(self.provider.resolve("white", "SU", sample, "fixture-version")["precision"], "room")

    def test_atlas_wall_contrast_has_distinct_cache_and_preserves_alpha(self):
        normal = self.provider.layer_image("white", "SU", 0)
        dark = self.provider.layer_image("white", "SU", 0, "dark-walls")
        self.assertNotEqual(normal, dark)
        with Image.open(normal) as light_image, Image.open(dark) as dark_image:
            self.assertEqual(light_image.getpixel((5, 81)), (38, 67, 63, 240))
            self.assertEqual(dark_image.getpixel((5, 81)), (83, 112, 107, 240))
            self.assertEqual(dark_image.getpixel((0, 0)), light_image.getpixel((0, 0)))

    def test_navigation_respects_direction_and_returns_exit(self):
        route = find_route(self.data, "A", "@shelter")
        self.assertEqual(route["rooms"], ["A", "B", "C"])
        self.assertEqual(route["links"][0]["exit"], [15.5, 9.5])
        self.assertEqual(route["links"][0]["arrival"], [17.5, 23.5])
        self.assertEqual(route["links"][0]["direction"], 0)
        self.assertEqual(route["links"][0]["arrival_direction"], 2)
        self.assertTrue(route["links"][1]["one_way"])
        with self.assertRaisesRegex(ValueError, "no_route"):
            find_route(self.data, "C", "B")
        with self.assertRaisesRegex(ValueError, "unknown_room"):
            find_route(self.data, "B", "unknown")

    def test_campaign_room_directives(self):
        world = Path(self.directory.name) / "variants.txt"
        world.write_text(
            "CONDITIONAL LINKS\nArtificer : EXCLUSIVEROOM : C\nSpear : EXCLUSIVEROOM : C\n"
            "Artificer : HIDEROOM : D\nSpear : A : B : C\nEND CONDITIONAL LINKS\n"
            "ROOMS\nA : B\nB : A\nC : B\nD : B\n(Spear)E : A\nEND ROOMS",
            encoding="utf8",
        )
        self.assertEqual(set(parse_world(world, "artificer")), {"A", "B", "C"})
        self.assertEqual(parse_world(world, "spear")["A"][0], ["C"])
        self.assertNotIn("C", parse_world(world, "white"))

    def test_numbered_campaign_links_count_original_disconnected_slots(self):
        lines = [
            "CONDITIONAL LINKS",
            "Saint : MS_MEM06 : 1 : MS_ARTERY12",
            "Saint : MS_ARTERY12 : 1 : MS_MEM06",
            "Saint : MS_ARTERY12 : 2 : OTHER",
            "Saint : MS_ARTERY12 : 0 : INVALID",
            "Saint : MS_ARTERY12 : 3 : INVALID",
            "END CONDITIONAL LINKS", "ROOMS",
            "MS_MEM06 : DISCONNECTED, MS_MEM05",
            "MS_ARTERY12 : MS_CAPI04, DISCONNECTED, DISCONNECTED",
            "END ROOMS",
        ]
        saint = parse_world_lines(lines, "saint")
        self.assertEqual(saint["MS_MEM06"][0], ["MS_ARTERY12", "MS_MEM05"])
        self.assertEqual(saint["MS_ARTERY12"][0], ["MS_CAPI04", "MS_MEM06", "OTHER"])
        self.assertEqual(parse_world_lines(lines, "white")["MS_MEM06"][0], ["DISCONNECTED", "MS_MEM05"])

    def test_atlas_cropping_and_cache(self):
        cache_file = self.provider.layer_image("white", "SU", 0)
        with Image.open(cache_file) as image:
            self.assertEqual(image.size, (70, 100))
            self.assertEqual(image.getpixel((0, 0))[3], 0)
            self.assertGreater(image.getpixel((5, 82))[3], 0)
        self.assertEqual(self.provider.layer_image("white", "SU", 0), cache_file)
        self.assertIsNone(self.provider.layer_image("white", "SU", 6))

    def test_region_route_uses_reciprocal_gate_and_keeps_current_segment(self):
        class GateFixture:
            def region(self, map_id, code):
                if code not in ("SU", "HI"):
                    return None
                gate = "GATE_SU_HI"
                edge = {"target": gate, "exit": None, "availability": "unknown"}
                return {"rooms": {code + "_A": {"poi": None}, gate: {"poi": "gate"}},
                        "connections": {code + "_A": [edge],
                                        gate: [dict(edge, target=code + "_A")]}}

        result = find_region_route(GateFixture(), "white", "SU", "SU_A", "HI", "HI_A")
        self.assertEqual(result["total_steps"], 3)
        self.assertEqual(result["rooms"], ["SU_A", "GATE_SU_HI"])
        self.assertEqual(result["transition"], {"gate": "GATE_SU_HI", "region": "HI"})

    def test_simulator_uses_the_same_wire_contract(self):
        packet = snapshot(self.provider, "sim", 1, "SU", "A", "playing", 8, True)
        model = decode(json.dumps(packet).encode())
        self.assertEqual(model.source, "simulator")
        self.assertEqual(len(model.players), 2)
        self.assertEqual(model.players[1].is_local, False)


class InstalledCalibration(unittest.TestCase):
    def test_watcher_generated_terrain_and_campaign_names(self):
        with tempfile.TemporaryDirectory() as directory:
            provider = InstalledMapProvider(locate_game(), Path(directory))
            files = provider.files("watcher", "SU")
            if not files or files[0] is not None:
                self.skipTest("Requires the Watcher layout without a rectangle table")
            for code in ("SU", "HI", "CC", "SH", "LF"):
                region = provider.region("watcher", code)
                self.assertEqual(region["source"], "installed_layout")
                self.assertEqual(region["bounds"], region["flat"]["bounds"])
                boxes = []
                for room in region["rooms"].values():
                    x, y = room["x"], room["y"]
                    self.assertEqual([y, x], room["flat"])
                    right, top = x + room["width"], y + room["height"]
                    self.assertFalse(any(x < b and right > a and y < d and top > c for a, b, c, d in boxes))
                    boxes.append((x, right, y, top))
            self.assertEqual(provider.region("downpour-saint", "SU")["name"], "郊外漂流场")
            self.assertEqual(provider.region("white", "SU")["name"], "郊区")
            self.assertIn("VS_BASEMENT01", provider.region("downpour-inv", "VS")["rooms"])
            self.assertNotIn("VS_BASEMENT01", provider.region("downpour-night", "VS")["rooms"])

    def test_saint_room_variants_and_missing_atlas_links(self):
        with tempfile.TemporaryDirectory() as directory:
            provider = InstalledMapProvider(locate_game(), Path(directory))
            if provider.version != "v1.11.8" or not provider.files("downpour-saint", "SU"):
                self.skipTest("Requires Downpour v1.11.8")
            survivor = provider.region("downpour-white", "SU")
            saint = provider.region("downpour-saint", "SU")
            self.assertNotIn("SU_B14SAINT", survivor["rooms"])
            self.assertNotIn("SU_B14", saint["rooms"])
            self.assertEqual(survivor["rooms"]["SU_B14"]["flat"], saint["rooms"]["SU_B14SAINT"]["flat"])
            for code, src, dst, x, y in (
                ("SU", "SU_B14SAINT", "SU_C01", 3, 14),
                ("SU", "SU_B14SAINT", "GATE_SU_DS", 98, 14),
                ("SL", "SL_C06SAINT", "SL_A06", 2, 15),
            ):
                region = provider.region("downpour-saint", code)
                edge = next(e for e in region["connections"][src] if e["target"] == dst)
                self.assertEqual(edge["exit"], position(region["rooms"][src], x * 20 + 10, y * 20 + 10))
                self.assertIsNotNone(edge["arrival"])

    def test_saint_artery_connections_and_exit_tiles(self):
        with tempfile.TemporaryDirectory() as directory:
            provider = InstalledMapProvider(locate_game(), Path(directory))
            campaign = "downpour-saint"
            if provider.version != "v1.11.8" or not provider.files(campaign, "MS"):
                self.skipTest("Requires Downpour v1.11.8")
            region = provider.region(campaign, "MS")
            self.assertEqual(region["name"], "被浸没的巨构建筑")
            path = ["MS_MEM06", "MS_ARTERY12", "MS_CAPI04", "MS_BITTERACCESS"]
            for rooms in (path, path[::-1]):
                route = find_route(region, rooms[0], rooms[-1])
                self.assertEqual(route["rooms"], rooms)
            tiles = [(26, 39), (58, 5), (233, 28), (62, 3), (138, 19), (7, 5)]
            for i, (src, dst) in enumerate(zip(path, path[1:])):
                edge = next(e for e in region["connections"][src] if e["target"] == dst)
                self.assertFalse(edge["one_way"])
                for j, (room, end) in enumerate(((src, "exit"), (dst, "arrival"))):
                    x, y = tiles[2 * i + j]
                    self.assertEqual(edge[end], position(region["rooms"][room], 20 * x + 10, 20 * y + 10))

    def test_three_real_rooms_using_native_dimensions_and_exit_pixels(self):
        game = locate_game()
        if game is None:
            self.skipTest("Rain World is not installed")
        if (game / "RainWorld_Data/StreamingAssets/GameVersion.txt").read_text().strip() != "v1.11.8":
            self.skipTest("Pinned native calibration only applies to v1.11.8")
        with tempfile.TemporaryDirectory() as directory:
            provider = InstalledMapProvider(game, Path(directory))
            for code, name, target, tile, expected, atlas in (
                ("SU", "SU_A22", "SU_A23", (29, 27), [78.5, 830.5], (830, 1631)),
                ("HI", "HI_B04", "HI_S03", (8, 5), [59.5, 71.5], (71, 744)),
                ("DS", "DS_A06", "DS_A22", (4, 21), [200.5, 221.5], (221, 387)),
            ):
                with self.subTest(room=name):
                    region = provider.region("white", code)
                    room = region["rooms"][name]
                    level = provider.base / (code.lower() + "-rooms") / (name.lower() + ".txt")
                    widths = tuple(map(int, level.read_text().splitlines()[1].split("|")[0].split("*")))
                    self.assertEqual((room["width"], room["height"]), widths)
                    self.assertEqual(position(room, tile[0] * 20 + 10, tile[1] * 20 + 10), expected)
                    edge = next(edge for edge in region["connections"][name] if edge["target"] == target)
                    self.assertEqual(edge["exit"], expected)
                    with Image.open(provider.files("white", code)[0]) as image:
                        self.assertEqual(image.convert("RGB").getpixel(atlas), (255, 0, 0))

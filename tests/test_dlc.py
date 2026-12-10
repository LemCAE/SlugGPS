import json
from pathlib import Path
from shutil import copyfile
import socket
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from server.app.campaigns import map_choice, region_groups
from server.app.main import Settings, create_app
from server.app.maps import InstalledMapProvider
from server.app.protocol import Player
from tests.test_core import make_provider
from tools.simulator import snapshot


def feature(kind, coordinates, **properties):
    return {"geometry": {"type": kind, "coordinates": coordinates}, "properties": properties}


class DLCMaps(unittest.TestCase):
    def test_story_region_variants_and_game_campaign_names(self):
        self.assertEqual(map_choice("Sofanthiel", "base"), "downpour-inv")
        self.assertEqual(map_choice("Spearmaster"), "downpour-spear")
        self.assertEqual(map_choice("Nightcat"), "night")
        self.assertEqual(map_choice("Watcher", "downpour"), "watcher")
        for character, region, replaced in [("artificer", "LC", "SL"), ("rivulet", "RM", "SS"),
                                             ("spear", "DM", "SL"), ("saint", "HR", "SS")]:
            story, _ = region_groups(f"downpour-{character}")
            self.assertIn(region, story)
            self.assertNotIn(replaced, story)
        self.assertIn("OE", region_groups("downpour-gourmand")[0])
        self.assertIn("OE", region_groups("downpour-white")[1])

    def test_preview_alignment_and_native_priority(self):
        with TemporaryDirectory() as folder:
            provider = make_provider(folder)
            cache = Path(folder) / "watcher-preview"
            cache.mkdir()
            (cache / "index.json").write_text(json.dumps({"SU": "Fixture Preview"}))
            room = feature("Polygon", [[[100, 80], [340, 80], [340, 260], [100, 260], [100, 80]]], name="A")
            archive = {"room_features": [room],
                       "geo_features": [feature("MultiLineString", [[[100, 80], [340, 260]]], room="A")],
                       "roomtag_features": [feature("Point", [110, 110], room="A", tags=["SHELTER"])],
                       "spawn_features": [feature("Point", [120, 120], room="A", den=3, spawns=[
                           {"creature": "SmallMoth", "amount": 2, "spawn_data": "{PreCycle}"},
                           {"creature": "", "amount": 1, "is_lineage": True, "lineage": ["", "BlueLizard"],
                            "lineage_probs": ["0.25", "0"], "lineage_data": [None, "{Night}"]},
                       ])],
                       "warppoint_features": [feature("Point", [140, 160], room="A", destRegion="waua", destRoom="waua_a")]}
            (cache / "SU.json").write_text(json.dumps(archive))
            player = Player(id="1", room="A", is_local=True, x=0, y=0, width_tiles=12, height_tiles=9,
                            realized=True, in_shortcut=False)
            preview = InstalledMapProvider(provider.game, provider.cache)
            region = preview.region("watcher", "SU")
            self.assertEqual(preview.regions("watcher")[0]["role"], "optional")
            self.assertEqual(region["rooms"]["A"]["preview_lines"], [[[0, 0], [9, 12]]])
            self.assertEqual(region["rooms"]["A"]["poi_point"], [1.5, 0.5])
            self.assertEqual(region["rifts"], [{"room": "A", "point": [4, 2],
                                                "target_region": "WAUA", "target_room": "WAUA_A"}])
            self.assertEqual(preview.resolve("watcher", "SU", player, preview.version)["precision"], "room")
            with TestClient(create_app(preview, Settings(udp_port=0))) as client:
                response = client.get("/api/maps/watcher/regions/SU/details", params={"rooms": "A"})
                self.assertEqual(response.status_code, 200)
                detail = response.json()["rooms"]["A"]
                self.assertEqual(detail["tags"], ["SHELTER"])
                den, = detail["spawns"]
                self.assertEqual(den["point"], [2, 1])
                self.assertNotIn("tile", den)
                common, lineage = den["entries"]
                self.assertEqual((common["creature"], common["count"], common["group"]), ("SmallMoth", 2, "flying"))
                self.assertTrue(common["precycle"])
                self.assertEqual(lineage["lineage"][0]["chance"], 0.25)
                self.assertTrue(lineage["lineage"][1]["night"])
                route = client.get("/api/route", params={"map_id": "watcher", "region": "SU", "start": "A", "target": "A"})
                self.assertEqual(route.status_code, 409)
                self.assertEqual(route.json()["detail"], "community_preview_no_route")
                packet = snapshot(provider, "watcher-test", 1, "SU", "A", "playing", 0, True)
                packet.update(campaign="Watcher", map_variant="downpour")
                udp_port = client.get("/api/health").json()["udp_port"]
                with client.websocket_connect("/ws/live") as websocket, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                    self.assertEqual(websocket.receive_json()["connection"], "disconnected")
                    udp.sendto(json.dumps(packet).encode(), ("127.0.0.1", udp_port))
                    state = websocket.receive_json()
                    self.assertEqual(state["map_id"], "watcher")
                    self.assertEqual(state["telemetry"]["players"][0]["mapping"]["precision"], "room")

            installed = provider.base.parent / "mods/watcher/world/su"
            installed.mkdir(parents=True)
            for filename in ("map_image_su.txt", "map_su.txt", "map_su.png", "world_su.txt"):
                copyfile(provider.base / "su" / filename, installed / filename)
            native = InstalledMapProvider(provider.game, provider.cache)
            self.assertEqual(native.region("watcher", "SU")["source"], "installed_game")
            self.assertEqual(native.resolve("watcher", "SU", player, native.version)["precision"], "position")

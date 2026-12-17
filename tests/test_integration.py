import json
import socket
import time
import tempfile
import unittest

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.app.main import Settings, create_app
from tests.test_core import make_provider, sample
from tools.simulator import snapshot


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.provider = make_provider(directory.name)
        self.app = create_app(self.provider, Settings(udp_port=0, stale=0.3, disconnect=0.7))
        self.client = self.enterContext(TestClient(self.app))
        self.udp = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))

    def send(self, value):
        self.udp.sendto(json.dumps(value).encode(), ("127.0.0.1", self.app.state.udp_port))

    def test_two_websockets_new_session_and_reconnect(self):
        with self.client.websocket_connect("/ws/live") as first:
            self.assertEqual(first.receive_json()["connection"], "disconnected")
            self.send(snapshot(self.provider, "fixed", 2, "SU", "A", "playing", 0, True))
            state = first.receive_json()
            self.assertEqual(state["telemetry"]["source"], "simulator")
            self.assertEqual(state["telemetry"]["players"][0]["mapping"]["precision"], "position")
            with self.client.websocket_connect("/ws/live") as second:
                self.assertEqual(second.receive_json()["telemetry"]["sequence"], 2)
                self.send(sample(3, "fixed", type="session_end", status="ended"))
                self.assertEqual(first.receive_json()["telemetry"]["status"], "ended")
                self.assertEqual(second.receive_json()["telemetry"]["status"], "ended")
            self.send(snapshot(self.provider, "new", 1, "SU", "B", "playing", 1, False))
            self.assertEqual(first.receive_json()["telemetry"]["session_id"], "new")
            with self.client.websocket_connect("/ws/live") as second:
                self.assertEqual(second.receive_json()["telemetry"]["players"][0]["room"], "B")
                self.assertEqual(second.receive_json()["connection"], "stale")
                self.assertEqual(second.receive_json()["connection"], "disconnected")
                self.send(snapshot(self.provider, "new", 2, "SU", "B", "paused", 1, False))
                self.assertEqual(second.receive_json()["connection"], "live")

    def test_ui_cache_revalidation(self):
        for path in ("/", "/web/index.html", "/web/styles/shell.css", "/web/src/app.js", "/web/src/chart.js"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["cache-control"], "no-cache")
                if path.endswith((".css", ".js")):
                    cached = self.client.get(path, headers={"If-None-Match": response.headers["etag"]})
                    self.assertEqual(cached.status_code, 304)
                    self.assertEqual(cached.headers["cache-control"], "no-cache")

    def test_flat_cache_restart(self):
        url = "/api/maps/white/regions/SU/layers/flat.svg"
        first = self.client.get(url)
        self.assertEqual(first.status_code, 200)
        self.assertIn("app;dur=", first.headers["server-timing"])
        with TestClient(create_app(self.provider, Settings(udp_port=0))) as other:
            self.assertEqual(other.get(url).content, first.content)
            self.assertEqual(other.get("/api/health").json()["flat_cache"]["disk_hits"], 1)

    def test_http_catalog_image_search_and_route(self):
        self.assertEqual(self.client.get("/api/health").json()["udp_bind"], "127.0.0.1")
        self.assertEqual(self.client.get("/api/maps").json()[0]["id"], "white")
        self.assertEqual(self.client.get("/api/maps/white/regions").json()[0]["id"], "SU")
        self.assertEqual(self.client.get("/api/maps/white/regions/SU").json()["rooms"]["B"]["layer"], 1)
        layer_url = "/api/maps/white/regions/SU/layers/0.png"
        image = self.client.get(layer_url)
        self.assertEqual(image.headers["content-type"], "image/png")
        self.assertEqual(image.headers["x-sluggps-wall-palette"], "light-walls")
        self.assertEqual(image.content[:8], b"\x89PNG\r\n\x1a\n")
        self.assertIn("private", image.headers["cache-control"])
        flat = self.client.get("/api/maps/white/regions/SU").json()
        height, width = flat["flat"]["bounds"][1]
        for room in flat["rooms"].values():
            y, x = room["flat"]
            self.assertLessEqual(x + room["width"], width)
            self.assertLessEqual(y + room["height"], height)
        image = self.client.get(flat["flat"]["image"])
        self.assertEqual(image.headers["content-type"], "image/svg+xml")
        self.assertIn(f'viewBox="0 0 {width} {height}"', image.text)
        inverse = self.client.get(flat["flat"]["image"] + "&palette=dark-walls")
        self.assertEqual(inverse.status_code, 200)
        self.assertEqual(inverse.headers["x-sluggps-wall-palette"], "dark-walls")
        self.assertEqual(self.client.get(layer_url, params={"palette": "typo"}).status_code, 422)
        self.assertEqual(self.client.get("/api/maps/white/search?q=Fixture").json()[0]["region"], "SU")
        route = self.client.get("/api/route", params={"map_id": "white", "region": "SU", "start": "A", "target": "C"})
        self.assertEqual(route.json()["rooms"], ["A", "B", "C"])
        self.assertEqual(self.client.get("/api/maps/white/regions/XX").status_code, 404)

    def test_hibernation_keeps_last_known_point_across_browser_connections(self):
        with self.client.websocket_connect("/ws/live") as stream:
            self.assertIsNone(stream.receive_json()["telemetry"])
            playing = snapshot(self.provider, "sleep", 1, "SU", "C", "playing", 0, False)
            self.send(playing)
            player = stream.receive_json()["telemetry"]["players"][0]
            self.assertEqual(player["mapping"]["precision"], "position")
            self.send(dict(playing, sequence=2, status="hibernating", rain_remaining_seconds=None, rain_state=None))
            recent = stream.receive_json()["telemetry"]
            self.assertEqual(recent["status"], "hibernating")
            self.assertEqual(recent["session_id"], "sleep")
            self.assertIsNone(recent["rain_remaining_seconds"])
            self.assertEqual(recent["players"][0]["mapping"], dict(player["mapping"], precision="held"))
            with self.client.websocket_connect("/ws/live") as opened_during_sleep:
                self.assertEqual(opened_during_sleep.receive_json()["telemetry"], recent)
            self.send(snapshot(self.provider, "awake", 1, "SU", "C", "playing", 1, False))
            self.assertEqual(stream.receive_json()["telemetry"]["players"][0]["mapping"]["precision"], "position")

    def test_websocket_refresh_cap_keeps_transition_immediate(self):
        with TestClient(create_app(self.provider, Settings(udp_port=0))) as limited:
            target = ("127.0.0.1", limited.get("/api/health").json()["udp_port"])
            with limited.websocket_connect("/ws/live?hz=2") as stream:
                self.assertEqual(stream.receive_json()["connection"], "disconnected")
                for sequence in range(1, 4):
                    packet = snapshot(self.provider, "rate", sequence, "SU", "A", "playing", sequence, False)
                    self.udp.sendto(json.dumps(packet).encode(), target)
                    if sequence == 1:
                        self.assertEqual(stream.receive_json()["telemetry"]["sequence"], 1)
                        start = time.monotonic()
                self.assertEqual(stream.receive_json()["telemetry"]["sequence"], 3)
                self.assertGreaterEqual(time.monotonic() - start, 0.40)
                start = time.monotonic()
                pause = snapshot(self.provider, "rate", 4, "SU", "A", "paused", 4, False)
                self.udp.sendto(json.dumps(pause).encode(), target)
                self.assertEqual(stream.receive_json()["telemetry"]["status"], "paused")
                self.assertLess(time.monotonic() - start, 0.42)

    def test_service_restart_accepts_ongoing_snapshot(self):
        self.send(sample(9, "same"))
        with TestClient(create_app(self.provider, Settings(udp_port=0))) as restarted:
            target = restarted.get("/api/health").json()["udp_port"]
            with restarted.websocket_connect("/ws/live") as ws:
                self.assertIsNone(ws.receive_json()["telemetry"])
                self.udp.sendto(json.dumps(sample(10, "same")).encode(), ("127.0.0.1", target))
                self.assertEqual(ws.receive_json()["telemetry"]["sequence"], 10)

    def test_token_and_same_origin(self):
        settings = Settings(udp_port=0, token="local_test_credential")
        with TestClient(create_app(self.provider, settings)) as private:
            self.assertEqual(private.get("/api/state").status_code, 401)
            headers = {"Authorization": "Bearer " + settings.token}
            self.assertEqual(private.get("/api/state", headers=headers).status_code, 200)
            self.assertEqual(private.get("/api/state", headers={**headers, "Origin": "http://elsewhere"}).status_code, 403)
            with self.assertRaises(WebSocketDisconnect):
                with private.websocket_connect("/ws/live"):
                    pass
            with self.assertRaises(WebSocketDisconnect):
                with private.websocket_connect("/ws/live", headers={"Origin": "http://elsewhere"},
                                               subprotocols=["token." + settings.token]):
                    pass
            with private.websocket_connect("/ws/live", headers={"Origin": "http://testserver"},
                                           subprotocols=["sluggps.v1", "token." + settings.token]) as client:
                self.assertEqual(client.accepted_subprotocol, "sluggps.v1")
                self.assertEqual(client.receive_json()["connection"], "disconnected")

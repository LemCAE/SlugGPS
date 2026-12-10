import json
from pathlib import Path
import socket
import tempfile
import unittest

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from server.app.live import Sessions
from server.app.main import Settings, create_app
from server.app.protocol import decode
from tests.test_core import make_provider, sample
from tools.simulator import chunk_creatures, creature_packets, snapshot


def creature_packet(session_id="test-session", sequence=1, frame_id=1, scope="realized",
                    source="simulator", region="SU", creatures=None, **overrides):
    return {
        "protocol_version": 1,
        "type": "creatures_snapshot",
        "source": source,
        "session_id": session_id,
        "sequence": sequence,
        "frame_id": frame_id,
        "scope": scope,
        "game_version": "fixture-version",
        "campaign": "White",
        "map_variant": "base",
        "status": "playing",
        "region": region,
        "part_index": 0,
        "part_count": 1,
        "complete": True,
        "truncated": False,
        "creatures": creatures if creatures is not None else [],
        **overrides,
    }


def make_creature(cid="creature-1-1", species="PinkLizard", room="A", region="SU", **overrides):
    return {
        "id": cid,
        "species": species,
        "room": room,
        "region": region,
        "x": 120.0,
        "y": 80.0,
        "vx": 20.0,
        "vy": -10.0,
        "width_tiles": 12,
        "height_tiles": 9,
        "alive": True,
        "realized": True,
        "in_shortcut": False,
        "in_den": False,
        "precision": "precise",
        **overrides,
    }


class CreatureProtocolTests(unittest.TestCase):
    def test_schema_accepts_creature_packets_and_rejects_invalid(self):
        schema = json.loads(Path("protocol/telemetry.schema.json").read_text(encoding="utf8"))
        validator = Draft202012Validator(schema)
        valid = creature_packet(creatures=[make_creature()])
        validator.validate(valid)
        self.assertEqual(decode(json.dumps(valid).encode()).type, "creatures_snapshot")

        bad_cases = [
            creature_packet(part_index=1, part_count=1),
            creature_packet(part_count=33),
            creature_packet(creatures=[make_creature(id="dup"), make_creature(id="dup")]),
            creature_packet(creatures=[make_creature(vx=float("nan"))]),
            creature_packet(creatures=[make_creature(precision="bogus")]),
        ]
        for bad in bad_cases:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                decode(json.dumps(bad).encode())

    def test_chunking_respects_datagram_limit_for_300_creatures(self):
        items = [make_creature(cid=f"creature-1-{i}", room="A", x=float(i % 200), y=40.0) for i in range(300)]
        template = creature_packet(sequence=10, frame_id=5, scope="abstract")
        parts = chunk_creatures(template, items)
        self.assertGreater(len(parts), 1)
        self.assertLessEqual(len(parts), 32)
        emitted = []
        for idx, part in enumerate(parts):
            encoded = json.dumps(part, separators=(",", ":")).encode()
            self.assertLessEqual(len(encoded), 8192)
            self.assertEqual(part["part_index"], idx)
            self.assertEqual(part["part_count"], len(parts))
            decoded = decode(encoded)
            emitted.extend(decoded.creatures)
        self.assertEqual(len(emitted), 300)


class CreatureStoreTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.sessions = Sessions(clock=lambda: self.now)

    def feed_player(self, **values):
        self.sessions.receive(json.dumps(sample(**values)).encode())

    def feed_creatures(self, **values):
        self.sessions.receive(json.dumps(creature_packet(**values)).encode())

    def test_creature_packets_do_not_create_session_or_overwrite_players(self):
        # Stray creature packet alone does not start a session
        self.feed_creatures(session_id="ghost", creatures=[make_creature()])
        self.assertEqual(self.sessions.state()["connection"], "disconnected")
        self.assertFalse(self.sessions.creatures_state()["available"])

        # Establish real session with player, then confirm creatures attach without overwriting player
        self.feed_player(session_id="s1", sequence=1, session_started_ms=1000,
                         players=[{"id": "p1", "is_local": True, "room": "A", "region": "SU"}])
        self.feed_creatures(session_id="s1", session_started_ms=1000, creatures=[make_creature()])
        self.assertEqual(self.sessions.state()["telemetry"]["players"][0]["id"], "p1")
        self.assertEqual(self.sessions.creatures_state()["realized_count"], 1)

        # Delayed creature packet from older session is ignored
        self.feed_creatures(session_id="old", session_started_ms=999, creatures=[make_creature(cid="old-1")])
        ids = [c["id"] for c in self.sessions.creatures_state()["creatures"]]
        self.assertEqual(ids, ["creature-1-1"])

    def test_out_of_order_reassembly_and_partial_drop_preserves_live_creatures(self):
        self.feed_player(session_id="s1", sequence=1, region="SU")
        c1 = make_creature(cid="c1")
        c2 = make_creature(cid="c2")
        c3 = make_creature(cid="c3")
        self.feed_creatures(session_id="s1", sequence=1, frame_id=1, creatures=[c1, c2])
        self.assertEqual({c["id"] for c in self.sessions.creatures_state()["creatures"]}, {"c1", "c2"})

        # Multi-part frame 2 arrives out of order (part 1 then part 0) -> commits cleanly
        self.feed_creatures(session_id="s1", sequence=3, frame_id=2, part_index=1, part_count=2, creatures=[c3])
        self.assertEqual({c["id"] for c in self.sessions.creatures_state()["creatures"]}, {"c1", "c2"})
        self.feed_creatures(session_id="s1", sequence=2, frame_id=2, part_index=0, part_count=2, creatures=[c1, c2])
        state_f2 = self.sessions.creatures_state()
        self.assertEqual({c["id"] for c in state_f2["creatures"]}, {"c1", "c2", "c3"})
        self.assertEqual(state_f2["sequence"], 3)

        # Frame 3 drops part 1 and times out -> previous complete frame creatures must remain!
        self.feed_creatures(session_id="s1", sequence=4, frame_id=3, part_index=0, part_count=2, creatures=[c1])
        self.now += 1.5
        state = self.sessions.creatures_state()
        self.assertEqual({c["id"] for c in state["creatures"]}, {"c1", "c2", "c3"})
        diag = self.sessions.creatures.diagnostics("simulator", "s1")
        self.assertEqual(diag["frames_timed_out"], 1)
        self.assertEqual(diag["parts_lost"], 1)

        # Empty complete snapshot clears the scope
        self.feed_creatures(session_id="s1", sequence=6, frame_id=4, creatures=[])
        self.assertEqual(self.sessions.creatures_state()["creatures"], [])

    def test_lifecycle_transitions_scopes_and_cleanup(self):
        self.feed_player(session_id="s1", sequence=1, region="SU")
        self.feed_creatures(session_id="s1", sequence=1, frame_id=1, scope="abstract",
                            creatures=[make_creature(cid="c1", realized=False, precision="tile",
                                                     tile_x=2, tile_y=3, x=None, y=None, vx=None, vy=None)])
        self.assertEqual(self.sessions.creatures_state()["abstract_count"], 1)
        self.assertEqual(self.sessions.creatures_state()["creatures"][0]["event"], "spawned")

        # Transition abstract -> realized in realized scope overrides abstract scope
        self.feed_creatures(session_id="s1", sequence=2, frame_id=1, scope="realized",
                            creatures=[make_creature(cid="c1", realized=True, precision="precise")])
        snap = self.sessions.creatures_state()
        self.assertEqual(snap["realized_count"], 1)
        self.assertEqual(snap["abstract_count"], 0)
        self.assertEqual(snap["creatures"][0]["event"], "realized")

        # Death keeps corpse with alive=False and event="died"
        self.feed_creatures(session_id="s1", sequence=3, frame_id=2, scope="realized",
                            creatures=[make_creature(cid="c1", alive=False)])
        self.assertEqual(self.sessions.creatures_state()["creatures"][0]["event"], "died")
        self.assertFalse(self.sessions.creatures_state()["creatures"][0]["alive"])

        # Menu / session_end clears creatures
        self.feed_player(session_id="s1", sequence=2, status="menu")
        self.assertFalse(self.sessions.creatures_state()["available"])


class CreatureMappingAndIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.provider = make_provider(self.directory.name)
        self.app = create_app(self.provider, Settings(udp_port=0, stale=0.3, disconnect=0.7))
        self.client = self.enterContext(TestClient(self.app))
        self.udp = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))

    def send(self, value):
        self.udp.sendto(json.dumps(value).encode(), ("127.0.0.1", self.app.state.udp_port))

    def test_creature_coordinate_mapping_variants_and_mismatch_protection(self):
        precise = self.provider.resolve_creature("white", "SU", make_creature(room="A", x=20, y=40), "fixture-version")
        self.assertEqual(precise["precision"], "precise")
        self.assertEqual(precise["point"], [12.0, 6.0])

        pipe = self.provider.resolve_creature(
            "white", "SU",
            make_creature(room="A", in_shortcut=True, shortcut_tile_x=3, shortcut_tile_y=4, precision="tile"),
            "fixture-version",
        )
        self.assertEqual(pipe["precision"], "tile")
        self.assertEqual(pipe["source_kind"], "shortcut")
        self.assertEqual(pipe["point"], [14.5, 8.5])

        # Waiting between rooms / in den -> room precision with NO point (never fakes room center)
        in_den = self.provider.resolve_creature(
            "white", "SU", make_creature(room="A", realized=False, in_den=True, precision="room"), "fixture-version"
        )
        self.assertEqual(in_den["precision"], "room")
        self.assertNotIn("point", in_den)

        # Region mismatch or version mismatch refuses wrong point
        mismatch = self.provider.resolve_creature(
            "white", "SU", make_creature(room="A", region="HI"), "fixture-version"
        )
        self.assertEqual(mismatch["precision"], "unavailable")
        wrong_ver = self.provider.resolve_creature("white", "SU", make_creature(room="A"), "other-version")
        self.assertEqual(wrong_ver["precision"], "room")
        self.assertNotIn("point", wrong_ver)

    def test_health_state_and_websocket_with_simulator_creatures_and_legacy_mode(self):
        # Legacy mode (no creature packets): players live, creatures unavailable
        with self.client.websocket_connect("/ws/live") as ws:
            self.assertEqual(ws.receive_json()["connection"], "disconnected")
            self.send(snapshot(self.provider, "legacy", 1, "SU", "A", "playing", 0, False))
            state = ws.receive_json()
            self.assertEqual(state["connection"], "live")
            self.assertFalse(state["creatures_state"]["available"])
            health = self.client.get("/api/health").json()
            self.assertFalse(health["creatures"]["available"])

            # Now send realized + abstract creature packets from simulator
            for pkt in creature_packets(self.provider, "legacy", 1, 1, "SU", "A", "playing", 2, scope="realized"):
                self.send(pkt)
            for pkt in creature_packets(self.provider, "legacy", 10, 1, "SU", "A", "playing", 2, scope="abstract"):
                self.send(pkt)

            # Drain until we receive the updated creatures_state
            latest = None
            for _ in range(5):
                latest = ws.receive_json()
                if latest["creatures_state"]["available"] and latest["creatures_state"]["abstract_count"] > 0:
                    break
            self.assertTrue(latest["creatures_state"]["available"])
            self.assertGreater(latest["creatures_state"]["realized_count"], 0)
            self.assertGreater(latest["creatures_state"]["abstract_count"], 0)
            health_after = self.client.get("/api/health").json()
            self.assertTrue(health_after["creatures"]["available"])
            self.assertGreaterEqual(health_after["creatures"]["packets_accepted"], 2)

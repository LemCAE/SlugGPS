import tempfile
import unittest

from fastapi.testclient import TestClient

from server.app.main import Settings, create_app
from server.app.route_data import NoReachability, load_planner, snapshot_topology
from server.app.route_planner import (
    Connection, CostWeights, Evidence, Goal, Location, Options, Planner, RoomId, Topology, Traversal,
)
from navigation_builder.dataset import Dataset
from tests.test_core import make_provider
from tests.test_navigation_geometry import SNAPSHOT

A, B, D = (RoomId("white", "SU", name) for name in ("A", "B", "D"))
T = RoomId("white", "HI", "B")
ORIGIN = Location(A)
TARGET = Goal(Location(T))
SOURCE = Evidence("fixture", "synthetic")
CROSS = Traversal("REACHABLE", SOURCE)


def port(room, slot, pose="portal"):
    return Location.portal(room, slot, pose)


def move(distance, *, duration=None, risk=None, estimated=False):
    return Traversal("REACHABLE", SOURCE, distance_gu=distance, duration_s=duration,
                     risk_points=risk, estimated=estimated)


class Fake:
    def __init__(self, moves):
        self.moves = moves
        self.calls = []

    def check(self, start, end):
        self.calls.append((start, end))
        return self.moves.get((start, end))


def world(reverse=False, gate=CROSS):
    edges = [Connection(port(A, 0), port(B, 0), CROSS), Connection(port(A, 1), port(D, 0), CROSS),
             Connection(port(B, 1), port(T, 0), gate), Connection(port(D, 1), port(T, 1), CROSS)]
    return Topology((A, B, D, T), edges[::-1] if reverse else edges, shelters=(T,), ports=(port(B, 2),))


def direct_and_detour(first=move(10), alternate=move(60)):
    return Fake({(ORIGIN, port(A, 0)): move(10), (ORIGIN, port(A, 1)): move(10),
                 (port(B, 0), port(B, 1)): first, (port(D, 0), port(D, 1)): alternate,
                 (port(B, 2), port(B, 1)): Traversal("BLOCKED", SOURCE, "separated")})


class PlannerTests(unittest.TestCase):
    def test_weighted_preference_and_deterministic_tie(self):
        fake = direct_and_detour(move(10, duration=80, risk=9), move(60, duration=1, risk=0))
        planner = Planner(world(), fake)
        distance = Options(weights=CostWeights(per_second=0, per_risk_point=0))
        route = planner.plan(ORIGIN, TARGET, distance)
        self.assertEqual(route["status"], "found")
        self.assertEqual(route["arrival"]["slot"], 0)
        self.assertEqual(route["crossings"], 2)
        self.assertEqual(route["metrics"]["distance_gu"]["known_subtotal"], 20)
        self.assertEqual(route["metrics"]["distance_gu"]["missing_segments"], 2)
        self.assertEqual(planner.plan(ORIGIN, TARGET)["arrival"]["slot"], 1)
        for estimated in (False, True):
            tied = direct_and_detour(move(8), move(8, estimated=estimated))
            first = Planner(world(), tied).plan(ORIGIN, TARGET, distance)
            second = Planner(world(True), tied).plan(ORIGIN, TARGET, distance)
            self.assertEqual(first, second)
            self.assertEqual(first["arrival"]["slot"], 0)

    def test_distance_can_beat_one_hop_and_crossing_cost_can_reverse_the_choice(self):
        direct = port(A, 2)
        crossing = Connection(direct, port(T, 2), CROSS)
        base = world()
        topology = Topology(base.rooms, [edge for room in base.departures.values() for edge in room.values()]
                                        + [crossing])
        provider = direct_and_detour()
        provider.moves[(ORIGIN, direct)] = move(120)
        planner = Planner(topology, provider)
        weights = CostWeights(per_second=0)
        self.assertEqual(planner.plan(ORIGIN, TARGET, Options(weights=weights))["crossings"], 2)
        weights = CostWeights(per_second=0, crossing_cost=20)
        self.assertEqual(planner.plan(ORIGIN, TARGET, Options(weights=weights))["crossings"], 1)
        blocked_topology = Topology((A, T), [Connection(direct, port(T, 2), Traversal("BLOCKED", SOURCE))])
        self.assertEqual(Planner(blocked_topology, provider).plan(ORIGIN, TARGET, Options(allow_unknown=True))["status"],
                         "no_route")

    def test_arrival_slot_affects_answer_and_room_goal_does_not_imply_location(self):
        planner = Planner(world(), direct_and_detour())
        self.assertEqual(planner.plan(port(B, 0), TARGET)["status"], "found")
        self.assertEqual(planner.plan(port(B, 2), TARGET, Options(allow_unknown=True))["status"], "no_route")
        same_name = planner.plan(Location(B), TARGET, Options(allow_unknown=True))
        self.assertEqual(same_name["arrival"]["room"]["region"], "HI")
        self.assertEqual(same_name["crossings"], 1)
        self.assertEqual(planner.plan(port(B, 0), Goal(Location(B)))["segments"], [])
        self.assertEqual(planner.plan(Location(T), Goal(Location(A)), Options(allow_unknown=True))["status"],
                         "no_route")

    def test_one_way_link_with_unmapped_arrival_requires_new_evidence_to_continue(self):
        missing = Location(B, "unmapped_arrival")
        topology = Topology((A, B, T), [Connection(port(A, 0), missing, CROSS),
                                        Connection(port(B, 1), port(T, 0), CROSS)])
        provider = Fake({(ORIGIN, port(A, 0)): move(5), (port(B, 0), port(B, 1)): move(5)})
        planner = Planner(topology, provider)
        entered = planner.plan(ORIGIN, Goal(Location(B)))
        self.assertEqual(entered["status"], "found")
        self.assertEqual(entered["arrival"]["kind"], "unmapped_arrival")
        onward = planner.plan(ORIGIN, TARGET)
        self.assertEqual(onward["status"], "unconfirmed")
        self.assertEqual(onward["blockers"][0]["start"]["kind"], "unmapped_arrival")
        self.assertEqual(planner.plan(Location(B), Goal(Location(A)), Options(allow_unknown=True))["status"],
                         "no_route")

    def test_unknown_defaults_to_unconfirmed_preview_is_explicit(self):
        fake = direct_and_detour(Traversal.unknown("coverage_gap", SOURCE), Traversal("BLOCKED", SOURCE))
        planner = Planner(world(), fake)
        strict = planner.plan(ORIGIN, TARGET)
        self.assertEqual(strict["status"], "unconfirmed")
        self.assertNotIn("segments", strict)
        self.assertEqual(strict["blockers"][0]["reason"], "coverage_gap")
        preview = planner.plan(ORIGIN, TARGET, Options(allow_unknown=True))
        self.assertEqual(preview["status"], "preview")
        self.assertEqual([s["status"] for s in preview["segments"]],
                         ["REACHABLE", "REACHABLE", "UNKNOWN", "REACHABLE"])
        fake.moves[(port(D, 0), port(D, 1))] = move(5000)
        self.assertEqual(planner.plan(ORIGIN, TARGET, Options(allow_unknown=True))["status"], "found")

    def test_conditions_and_consumption_across_room_boundaries(self):
        gate = Traversal("CONDITIONAL", SOURCE, requires=("gate_open",))
        spend = Traversal("CONDITIONAL", SOURCE, throwables_required=1, throwables_consumed=1)
        fake = Fake({(ORIGIN, port(A, 0)): spend, (port(B, 0), port(B, 1)): spend,
                     (ORIGIN, port(A, 1)): Traversal("BLOCKED", SOURCE)})
        planner = Planner(world(gate=gate), fake)
        self.assertEqual(planner.plan(ORIGIN, TARGET, Options(allow_unknown=True, throwables=2))["status"],
                         "unconfirmed")
        one = planner.plan(ORIGIN, TARGET, Options(conditions=frozenset({"gate_open"}), throwables=1))
        self.assertTrue(any(b["insufficient_throwables"] for b in one["blockers"]))
        two = planner.plan(ORIGIN, TARGET, Options(conditions=frozenset({"gate_open"}), throwables=2))
        self.assertEqual(two["status"], "conditional")
        self.assertEqual(two["remaining_throwables"], 0)
        self.assertEqual(two["segments"][-1]["requires"], ("gate_open",))

    def test_position_pose_precise_port_and_shelter(self):
        floor = Location(B, "position", tile=(1, 2), pose="stand")
        crouch = Location(B, "position", tile=(1, 2), pose="crawl")
        fake = direct_and_detour()
        fake.moves[(floor, port(B, 1))] = move(5)
        fake.moves[(port(B, 0), crouch)] = move(4)
        planner = Planner(world(), fake)
        self.assertEqual(planner.plan(floor, TARGET)["status"], "found")
        self.assertEqual(planner.plan(crouch, TARGET)["status"], "unconfirmed")
        local = planner.plan(port(B, 0), Goal(crouch))
        self.assertEqual(local["arrival"]["pose"], "crawl")
        self.assertEqual(local["crossings"], 0)
        specific = planner.plan(ORIGIN, Goal(port(T, 1)))
        self.assertEqual(specific["arrival"]["slot"], 1)
        nearest = planner.plan(ORIGIN, Goal(Location(T), nearest_shelter=True))
        self.assertEqual(nearest["arrival"]["room"], {"map_id": "white", "region": "HI", "room": "B"})


class RouteHttpTests(unittest.TestCase):
    def test_http_mode_is_opt_in_and_accepts_precise_endpoints(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(make_provider(directory), Settings(udp_port=0),
                             route_planner=Planner(world(), direct_and_detour()))
            with TestClient(app) as client:
                legacy = client.get("/api/route", params={"map_id": "white", "region": "SU",
                                                          "start": "A", "target": "C"})
                self.assertEqual(legacy.json()["rooms"], ["A", "B", "C"])
                params = {"map_id": "white", "region": "su", "target_region": "hi",
                          "start": "b", "target": "b", "mode": "experimental", "target_slot": 0}
                response = client.get("/api/route", params={**params, "start_slot": 0})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["arrival"]["slot"], 0)
                self.assertEqual(response.json()["segments"][0]["start"]["pose"], "portal")
                wrong = client.get("/api/route", params={**params, "start_slot": 2, "allow_unknown": True})
                self.assertEqual(wrong.json()["status"], "no_route")
                invalid = client.get("/api/route", params={**params, "start_slot": 0, "start_tile_x": 1})
                self.assertEqual(invalid.status_code, 422)
                missing = client.get("/api/route", params={**params, "start_slot": 999})
                self.assertEqual(missing.json()["detail"], "unknown_portal_slot")


@unittest.skipUnless((SNAPSHOT / "dataset.json.gz").is_file(), "Phase 0 snapshot not unpacked")
class SnapshotRouteTests(unittest.TestCase):
    def test_snapshot_gate_and_directed_topology_with_missing_provider(self):
        dataset = Dataset(SNAPSHOT)
        topology = snapshot_topology(dataset)
        planner = Planner(topology, NoReachability())
        su = RoomId("white", "SU", "GATE_SU_HI")
        hi = RoomId("white", "HI", "GATE_SU_HI")
        edge = topology.departures[su][port(su, 1)]
        self.assertEqual(edge.arrival, port(hi, 0))
        self.assertEqual(edge.traversal.requires, ("allow_region_gates",))
        room = RoomId("white", "SU", "SU_A20")
        destination = RoomId("white", "SU", "SU_A35")
        self.assertEqual(topology.departures[room][port(room, 3)].arrival, port(destination, 1))
        strict = planner.plan(Location(room), Goal(Location(destination)))
        self.assertEqual(strict["status"], "unconfirmed")
        preview = planner.plan(Location(room), Goal(Location(destination)), Options(allow_unknown=True))
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(preview["crossings"], 1)

    def test_readonly_p7_provider_consumes_a_real_offline_witness(self):
        database = SNAPSHOT.parent / "p7/full.sqlite"
        if not database.is_file():
            self.skipTest("P7 database not compiled")
        planner = load_planner(SNAPSHOT, database)
        start = port(RoomId("white", "SI", "SI_C04"), 0)
        target = RoomId("white", "SI", "SI_B10")
        route = planner.plan(start, Goal(Location(target)))
        self.assertEqual(route["status"], "found")
        self.assertEqual([(step["kind"], step["evidence"]["source"]) for step in route["segments"]],
                         [("in_room", "p7_sqlite"), ("crossing", "phase0_world_links")])
        self.assertEqual(route["segments"][0]["end"]["slot"], 2)
        self.assertIsNone(route["metrics"]["distance_gu"]["known_subtotal"])

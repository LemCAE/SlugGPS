from collections import Counter
import unittest

from navigation_builder.dataset import Dataset, Room, content_hash
from navigation_builder.graph import PORTAL, Edge, State
from navigation_builder.motion import Resources
from navigation_builder.reachability import Exit, Query, RoomSolver, analyze_room, environment_case
from tests.test_navigation_collision import from_rows
from tests.test_navigation_geometry import SNAPSHOT


def portal_room(*rows):
    geometry = from_rows(*rows)
    links = [{"slot": i, "node_tile": pipe["end"], "entrances": [pipe["start"]],
              "target": f"fixture/TEST/TARGET_{i}", "status": "exported"}
             for i, pipe in enumerate(geometry.terrain["shortcuts"]) if pipe["kind"] == "exit"]
    instance = {"map_id": "fixture", "region": "TEST", "room": "PORTALS",
                "terrain": content_hash(geometry.terrain), "room_asset": "fixture", "settings": None,
                "excluded_placed_object_indices": [], "spawns": [], "issues": [], "links": links}
    return Room(instance, geometry.terrain, {"water_level_tile": -1, "water_in_front": False,
                                            "level_items": [], "issues": []}, None)


class ReachabilityTests(unittest.TestCase):
    def test_safe_witness_and_opt_in_hazard(self):
        open_room = portal_room("################", "#..............#",
                                "E:O..........O:E", "################")
        safe = analyze_room(open_room)
        self.assertEqual([p["status"] for p in safe["pairs"]], ["REACHABLE", "REACHABLE"])
        for pair in safe["pairs"]:
            actions = [edge["action"] for edge in pair["path"]]
            self.assertEqual((actions[0], actions[-1]), ("shortcut_exit", "shortcut_enter"))
        risky = portal_room("################", "#..............#",
                            "E:O..........O:E", "######!!!!######")
        self.assertEqual([p["status"] for p in analyze_room(risky)["pairs"]], ["UNKNOWN"] * 2)
        conditions = analyze_room(risky, Query(allow_hazard=True))
        self.assertEqual([p["status"] for p in conditions["pairs"]], ["CONDITIONAL"] * 2)
        self.assertTrue(all(p["conditions"]["accept_wormgrass_exposure"] for p in conditions["pairs"]))

    def test_blocked_requires_sealed_isolation(self):
        disconnected = portal_room("################", "#......##......#",
                                   "E:O....##....O:E", "################")
        self.assertEqual([p["status"] for p in analyze_room(disconnected)["pairs"]], ["BLOCKED"] * 2)
        open_border = portal_room(".......##.......", "#......##......#",
                                  "E:O....##....O:E", "################")
        self.assertEqual([p["status"] for p in analyze_room(open_border)["pairs"]], ["UNKNOWN"] * 2)

    def test_resource_condition_is_jointly_satisfiable(self):
        a, b, c = [State(i, 1, PORTAL) for i in range(3)]
        spend = Resources(1, 1, 1)

        class Chain:
            def has_portal_attachment(self, state):
                return state in (a, c)

            def edges(self, state):
                return {a: (Edge(a, b, "throw_once", resources=spend),),
                        b: (Edge(b, c, "throw_again", resources=spend),)}.get(state, ())

        geometry = from_rows("....", "....", "####")
        exits = [Exit(i, None, "exported", (state.cell,)) for i, state in enumerate((a, c))]
        current_case = (-1, False, ())
        first = RoomSolver(geometry, -1, Query(1), graph=Chain()).solve(exits, current_case)
        self.assertEqual(first[0]["status"], "UNKNOWN")
        second = RoomSolver(geometry, -1, Query(2), graph=Chain()).solve(exits, current_case)
        self.assertEqual(second[0]["status"], "CONDITIONAL")
        self.assertEqual(second[0]["conditions"], {"initial_throwables": 2})
        self.assertEqual(second[0]["throwables_consumed"], 2)
        self.assertEqual(second[1]["status"], "UNKNOWN")

    def test_unresolved_visual_effect_remains_an_assumption(self):
        room = portal_room("################", "#..............#",
                           "E:O..........O:E", "################")
        specks = Room(room.instance, room.terrain, room.room_asset,
                      {"lines": ["Effects: ZeroGSpecks-1-0-0, "]})
        altered = Room(room.instance, room.terrain, room.room_asset,
                       {"lines": ["Effects: ZeroG-1-0-0, "]})
        self.assertEqual(environment_case(specks), (-1, False, ("settings_effects_unresolved",)))
        self.assertTrue(environment_case(altered)[1])

    def test_invalid_exit_mapping_is_unknown(self):
        room = portal_room("################", "#..............#",
                           "E:O..........O:E", "################")
        room.instance["links"][0]["entrances"] = []
        self.assertEqual({pair["reason"] for pair in analyze_room(room)["pairs"]}, {"exit_mapping_unresolved"})


@unittest.skipUnless((SNAPSHOT / "dataset.json.gz").is_file(), "Phase 0 snapshot not unpacked")
class SnapshotReachabilityTests(unittest.TestCase):
    def test_regression_rooms_produce_ordered_results_reproducibly(self):
        dataset = Dataset(SNAPSHOT)
        for key, pair_count in (("white/SB/SB_H02", 12), ("white/LF/LF_H01", 6), ("white/SU/SU_A20", 12)):
            with self.subTest(room=key):
                room = dataset.room(key)
                first, second = analyze_room(room), analyze_room(room)
                self.assertEqual(first["result_sha256"], second["result_sha256"])
                self.assertEqual(len(first["pairs"]), pair_count)
                self.assertEqual(len({(p["from_slot"], p["to_slot"]) for p in first["pairs"]}), pair_count)
                statuses = Counter(p["status"] for p in first["pairs"])
                self.assertTrue(set(statuses) <= {"REACHABLE", "CONDITIONAL", "BLOCKED", "UNKNOWN"})
                for pair in first["pairs"]:
                    if pair["status"] == "BLOCKED":
                        self.assertIn("scope", pair["proof"])
                    if pair["status"] in ("REACHABLE", "CONDITIONAL"):
                        self.assertTrue(pair["path"])

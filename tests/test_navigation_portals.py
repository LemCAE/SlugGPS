import unittest
from collections import Counter
from xml.etree.ElementTree import fromstring

from navigation_builder.dataset import Dataset, Room, decode_geometry
from navigation_builder.debug import ascii_room
from navigation_builder.geometry import extract, geometry_svg
from navigation_builder.portals import classify_portals
from navigation_builder.reachability import analyze_room
from tests.test_navigation_geometry import SNAPSHOT


def fixture(*rows):
    legend = {".": "0", "#": "1", "O": "4,3", ":": "1,3", "E": "1,3,4",
              "D": "1,3,5", "N": "1,3,9", "T": "1,3,12"}
    width, height = len(rows[0]), len(rows)
    cells = "|".join(legend[row[x]] for x in range(width) for row in rows)
    terrain, _ = decode_geometry(["test", f"{width}*{height}|-1|0", *([""] * 9), cells])
    instance = {"links": []}
    return Room(instance, terrain, {"water_level_tile": -1}, None)


def link(slot, pipe, status="exported", target="fixture/TEST/SHELTER", entrances=None):
    return {"slot": slot, "node_tile": pipe["end"],
            "entrances": [pipe["start"]] if entrances is None else entrances, "status": status, "target": target}


class PortalTests(unittest.TestCase):
    def test_raw_mouths_classify_with_world_evidence(self):
        room = fixture("E:O...E:O...E:O...D:O...N:O...T:O...#:O...O:O")
        first, sealed, mismapped = [p for p in room.terrain["shortcuts"] if p["kind"] == "exit"]
        room.instance["links"].extend((link(0, first), link(1, sealed, "disconnected", None),
                                       link(2, mismapped, entrances=[first["start"]])))
        geometry = extract(room.terrain)
        report = classify_portals(room, geometry, {"fixture/TEST/SHELTER": {"tags": ["SHELTER"]}})
        self.assertEqual(report["counts"], {"player_endpoint": 1, "player_internal": 2,
                                           "creature_only": 2, "inactive_exit": 1, "unclassified": 3})
        self.assertEqual(report["player_internal_passages"], 1)
        self.assertEqual(report["unconfirmed_exported_slots"], [2])
        self.assertEqual(report["ordered_exported_slot_pairs"], 2)
        self.assertEqual(report["ordered_player_endpoint_pairs"], 0)
        endpoint = next(row for row in report["shortcuts"] if row["role"] == "player_endpoint")
        self.assertEqual(endpoint["target_tags"], ["SHELTER"])
        self.assertEqual(tuple(endpoint["end_code"]), (1, 3, 4))
        for mark, role in (("@", "player_endpoint"), ("o", "player_internal"), ("c", "creature_only"),
                           ("x", "inactive_exit"), ("?", "unclassified")):
            self.assertIn(mark, ascii_room(room, report["shortcuts"]))
            svg = fromstring(geometry_svg(room, geometry, report["shortcuts"]))
            self.assertTrue(svg.findall(f".//{{*}}g[@data-shortcut-role='{role}']"))

    def test_ambiguous_world_identity_and_branched_internal_path(self):
        room = fixture(".......:...", "E:O...O:O..")
        pipe = next(p for p in room.terrain["shortcuts"] if p["kind"] == "exit")
        room.instance["links"].extend((link(0, pipe), link(1, pipe)))
        report = classify_portals(room, extract(room.terrain))
        self.assertFalse(report["counts"]["player_endpoint"])
        self.assertFalse(report["player_internal_passages"])
        self.assertEqual(report["unclassified_reasons"], {"internal_shortcut_trace_unresolved": 2,
                                                           "ambiguous_exported_world_slot": 1})


@unittest.skipUnless((SNAPSHOT / "dataset.json.gz").is_file(), "Phase 0 snapshot not unpacked")
class SnapshotPortalTests(unittest.TestCase):
    def test_su_a20_slots_and_raw_mouths_are_separate(self):
        dataset = Dataset(SNAPSHOT)
        room = dataset.room("white/SU/SU_A20")
        report = classify_portals(room, extract(room.terrain), dataset.rooms)
        self.assertEqual(report["raw_mouths"], 17)
        self.assertEqual(report["counts"], {"player_endpoint": 4, "player_internal": 2,
                                           "creature_only": 7, "inactive_exit": 0, "unclassified": 4})
        self.assertEqual(report["ordered_player_endpoint_pairs"], 12)
        self.assertEqual(report["unconfirmed_exported_slots"], [])
        self.assertEqual({row["slot"]: (tuple(row["start"]), row["target"].split("/")[-1])
                          for row in report["shortcuts"] if row["role"] == "player_endpoint"},
                         {0: ((47, 28), "SU_A33"), 1: ((5, 20), "SU_A29"),
                          2: ((49, 12), "SU_A34"), 3: ((3, 2), "SU_A35")})
        self.assertEqual({tuple(row["start"]): tuple(row["end"]) for row in report["shortcuts"]
                          if row["role"] == "player_internal"}, {(41, 20): (49, 14), (49, 14): (41, 20)})
        self.assertEqual(Counter(row["kind"] for row in report["shortcuts"] if row["role"] == "creature_only"),
                         {"den": 3, "npc": 4})
        pairs = analyze_room(room)["pairs"]
        self.assertEqual({(pair["from_slot"], pair["to_slot"]) for pair in pairs},
                         {(a, b) for a in range(4) for b in range(4) if a != b})

    def test_real_shelter_connection_keeps_player_endpoint(self):
        dataset = Dataset(SNAPSHOT)
        room = dataset.room("white/HI/HI_B04")
        result = classify_portals(room, extract(room.terrain), dataset.rooms)
        shelter = next(row for row in result["shortcuts"] if row.get("target") == "white/HI/HI_S03")
        self.assertEqual(shelter["role"], "player_endpoint")
        self.assertIn("SHELTER", shelter["target_tags"])

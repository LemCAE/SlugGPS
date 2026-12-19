import unittest
from itertools import combinations

from server.app.flat_guides import GUIDES, apply_guide
from server.app.flat_placement import touches
from server.app.maps import flat_layout


class FlatPlacementTests(unittest.TestCase):
    def test_wiki_guides_are_disjoint_and_preserve_atlas_coordinates(self):
        for (code, downpour), guide in GUIDES.items():
            with self.subTest(region=code, downpour=downpour):
                rooms = {k: dict(x=10, y=20, width=w, height=h) for k, (_, _, w, h) in guide.items()}
                view = apply_guide(code, "downpour-white" if downpour else "white", rooms)
                height, width = view[1]
                boxes = {}
                for k, room in rooms.items():
                    self.assertEqual((room["x"], room["y"]), (10, 20))
                    y, x = room["flat"]
                    boxes[k] = (x, y, x + room["width"], y + room["height"])
                    self.assertTrue(0 <= x and 0 <= y and boxes[k][2] <= width and boxes[k][3] <= height)
                for a, b in combinations(boxes, 2):
                    self.assertFalse(touches(boxes[a], boxes[b], 6), (a, b))

    def test_unrecognized_map_stays_on_automatic_layout(self):
        guide = GUIDES["SU", False]
        rooms = {k: dict(width=w, height=h) for k, (_, _, w, h) in guide.items()}
        self.assertIsNone(apply_guide("SU", "downpour-white", rooms))
        rooms["SU_A22"]["height"] += 1
        self.assertIsNone(apply_guide("SU", "white", rooms))
        self.assertFalse(any("flat" in room for room in rooms.values()))

    def test_competing_shelters_and_stable_anchor(self):
        specs = {
            "GATE": ((0, 0), "gate", 15, 15),
            "MAIN": ((40, 50), None, 30, 25),
            "S1": ((130, 120), "shelter", 12, 10),
            "S2": ((155, 120), "shelter", 12, 10),
            "UNKNOWN": ((180, 120), "shelter", 12, 10),
        }
        edges = {
            "MAIN": [
                {"target": "S1", "exit": [4, 2], "arrival": [6, 11], "direction": 2, "arrival_direction": 0},
                {"target": "S2", "exit": [5, 2], "arrival": [6, 11], "direction": 2, "arrival_direction": 0},
                {"target": "UNKNOWN", "exit": None, "arrival": None},
            ]
        }

        def layout(order, reverse=False):
            rooms = {name: {"x": 0, "y": 0, "poi": specs[name][1],
                            "width": specs[name][2], "height": specs[name][3]} for name in order}
            view = flat_layout(rooms, {name: spec[0] for name, spec in specs.items()},
                               {"MAIN": edges["MAIN"][::-1] if reverse else edges["MAIN"]})
            return view, rooms

        view, rooms = layout(specs)
        self.assertEqual((view, rooms), layout(reversed(specs), True))
        self.assertEqual(rooms["GATE"]["flat"], [0, 0])
        self.assertEqual(rooms["UNKNOWN"]["flat"], [120, 180])
        # MAIN has an unresolved link and retains its original display box.
        self.assertEqual(rooms["MAIN"]["flat"], [50, 40])
        for shelter in ("S1", "S2"):
            y, x = rooms[shelter]["flat"]
            self.assertLess(abs(x + 11 - 42) + abs(y + 6 - 54), 45)
        a, b = (rooms[key]["flat"] for key in ("S1", "S2"))
        self.assertTrue(abs(a[0] - b[0]) >= 10 or abs(a[1] - b[1]) >= 12)
        self.assertTrue(all((room["x"], room["y"]) == (0, 0) for room in rooms.values()))

    def test_multi_connection_room_moves_locally_and_shortens_chain(self):
        rooms = {name: {"x": 0, "y": 0, "width": 12, "height": 12, "poi": poi}
                 for name, poi in (("A", "gate"), ("B", None), ("C", "gate"))}
        origins = {"A": (0, 0), "B": (55, 42), "C": (110, 0)}
        links = {
            "A": [{"target": "B", "exit": [6, 11], "arrival": [6, 1], "direction": 0, "arrival_direction": 2}],
            "B": [{"target": "C", "exit": [6, 11], "arrival": [6, 1], "direction": 0, "arrival_direction": 2}],
        }
        flat_layout(rooms, origins, links)
        self.assertEqual(rooms["A"]["flat"], [0, 0])
        self.assertEqual(rooms["C"]["flat"], [0, 110])
        self.assertLess(rooms["B"]["flat"][0], 42)
        self.assertGreaterEqual(rooms["B"]["flat"][0], 26)

import sqlite3
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import closing
from pathlib import Path

from navigation_builder.calibrated_batch import DEFAULT_ACTIONS_PATH, load_calibrated_actions
from navigation_builder.dataset import Room, content_hash, decode_geometry
from navigation_builder.geometry import extract
from navigation_builder.hybrid_solver import (
    ABLATION_PRESETS,
    HybridMotionIndex,
    HybridRoomSolver,
    render_hybrid_diagnostic_svg,
    run_hybrid_batch,
)
from navigation_builder.hybrid_topology import BASELINE_RULES, DEFAULT_RULES, TopologyRules, attach_portals, extract_topology
from navigation_builder.portals import classify_portals
from navigation_builder.reachability import exits_for
from tests.test_navigation_collision import from_rows
from tests.test_navigation_geometry import SNAPSHOT
from tests.test_navigation_reachability import portal_room


def _room_with_exits(*rows):
    return portal_room(*rows)


def _pole_room(*rows):
    legend = {".": "0", "#": "1", "=": "3", "s": "2", "|": "0,1", "O": "4,3", ":": "1,3", "E": "1,3,4"}
    width = len(rows[0])
    cells = "|".join(legend[row[x]] for x in range(width) for row in rows)
    terrain, _ = decode_geometry(["test", f"{width}*{len(rows)}|-1|0", *([""] * 9), cells])
    geometry = extract(terrain)
    links = [
        {"slot": i, "node_tile": pipe["end"], "entrances": [pipe["start"]],
         "target": f"fixture/TEST/TARGET_{i}", "status": "exported"}
        for i, pipe in enumerate(terrain["shortcuts"]) if pipe["kind"] == "exit"
    ]
    inst = {
        "map_id": "fixture", "region": "TEST", "room": "POLE_TEST", "terrain": content_hash(terrain),
        "room_asset": "fixture", "settings": None, "excluded_placed_object_indices": [],
        "spawns": [], "issues": [], "links": links,
    }
    return Room(inst, terrain, {"water_level_tile": -1, "water_in_front": False, "level_items": [], "issues": []}, None), geometry


@unittest.skipUnless(DEFAULT_ACTIONS_PATH.is_file(), "Derived actions.json not present")
class HybridTopologyAndSolverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_calibrated_actions(DEFAULT_ACTIONS_PATH)
        cls.motion_index = HybridMotionIndex(cls.catalog)

    def test_one_way_drop_is_not_merged_into_bidirectional_region(self):
        # Upper platform drops down 4 tiles to lower platform; no climb or jump back up.
        room = _room_with_exits(
            "................",
            "E:O.............",
            "#####...........",
            "................",
            "................",
            "................",
            ".............O:E",
            "################",
        )
        geom = from_rows(
            "................",
            "E:O.............",
            "#####...........",
            "................",
            "................",
            "................",
            ".............O:E",
            "################",
        )
        topo = extract_topology(geom)
        self.assertGreaterEqual(len(topo.regions), 2)
        solver = HybridRoomSolver(geom, -1, self.motion_index)
        solved = solver.solve(exits_for(room), (-1, False, ()))
        by_pair = {(p["from_slot"], p["to_slot"]): p for p in solved["pairs"]}
        self.assertEqual(by_pair[0, 1]["hybrid_status"], "REACHABLE")
        self.assertEqual(by_pair[0, 1]["hybrid_tier"], "pure_topology")
        self.assertEqual(by_pair[1, 0]["hybrid_status"], "UNKNOWN")

    def test_simplified_portal_attaches_one_tile_lip_and_ceiling_asymmetry(self):
        # Slot 0: horizontal mouth with only 1-tile lip at y=2 (reachable via jump from y=1 floor).
        # Slot 1: upward ceiling mouth at y=5 with NO pole underneath (exit works by drop, entry blocked).
        rows = (
            "#########E######",
            "#########O######",
            "................",
            "................",
            "E:O.............",
            "###.............",
            "################",
        )
        room = _room_with_exits(*rows)
        geom = from_rows(*rows)
        topo = extract_topology(geom)
        atts = attach_portals(geom, topo, exits_for(room))
        # Slot 0 has only a 1-tile lip below (2,4): both exit and entry attach locally.
        self.assertTrue(atts[0].exit_regions)
        self.assertTrue(atts[0].entry_regions)
        # Slot 1 ceiling pipe at (9,5): exit drops to floor, while entry has no pole/stand reach.
        self.assertTrue(atts[1].exit_regions)
        self.assertFalse(atts[1].entry_regions)

        solver = HybridRoomSolver(geom, -1, self.motion_index)
        solved = solver.solve(exits_for(room), (-1, False, ()))
        by_pair = {(p["from_slot"], p["to_slot"]): p for p in solved["pairs"]}
        self.assertEqual(by_pair[1, 0]["hybrid_status"], "REACHABLE")
        self.assertEqual(by_pair[0, 1]["hybrid_status"], "UNKNOWN")

    def test_breakpoint_jump_and_throw_pounce_and_sealed_counterexample(self):
        # 6-tile gap requires throw_pounce from x=3 -> x=11.
        rows = (
            "......................",
            "......................",
            "E:O................O:E",
            "#####......###########",
        )
        room = _room_with_exits(*rows)
        geom = from_rows(*rows)
        solver = HybridRoomSolver(geom, -1, self.motion_index)
        solved = solver.solve(exits_for(room), (-1, False, ()))
        p01 = next(p for p in solved["pairs"] if p["from_slot"] == 0 and p["to_slot"] == 1)
        self.assertEqual(p01["hybrid_status"], "CONDITIONAL")
        self.assertEqual(p01["hybrid_tier"], "topology_plus_throw")
        self.assertGreaterEqual(p01["conditions"]["initial_throwables"], 1)

        # Sealed wall barrier must remain BLOCKED (no wall-clipping).
        blocked_rows = (
            "################",
            "#......##......#",
            "E:O....##....O:E",
            "################",
        )
        blocked_room = _room_with_exits(*blocked_rows)
        blocked_geom = from_rows(*blocked_rows)
        b_solved = HybridRoomSolver(blocked_geom, -1, self.motion_index).solve(exits_for(blocked_room), (-1, False, ()))
        self.assertEqual([p["hybrid_status"] for p in b_solved["pairs"]], ["BLOCKED", "BLOCKED"])

        svg = render_hybrid_diagnostic_svg(room, geom, classify_portals(room, geom), solver, solved)
        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))

    def test_submerged_floor_portal_is_not_attached_as_dry(self):
        rows = (
            "................",
            "E:O.............",
            "###.............",
            "................",
            "#######O########",
            "#######E########",
        )
        room = _room_with_exits(*rows)
        geom = from_rows(*rows)
        # Water at y=1 submerges mouth (7, 1) even though y=2 is dry above it.
        topo = extract_topology(geom, water=1)
        atts = attach_portals(geom, topo, exits_for(room))
        self.assertFalse(atts[1].exit_regions)
        self.assertFalse(atts[1].entry_regions)
        self.assertEqual(atts[1].exit_reason, "portal_submerged_in_water")

    def test_corridor_v_strict_rejects_isolated_pit_bridge_and_bridges_t_junction(self):
        # 1) Floating 1-tile bridge between two ledges over open air pit must not merge into one pure_topology region.
        pit_rows = (
            "................",
            "E:O..........O:E",
            "#####.##########",
            "................",
            "................",
            "################",
        )
        geom_pit = from_rows(*pit_rows)
        topo_strict = extract_topology(geom_pit, rules=TopologyRules(strict_corridor_v=True))
        self.assertNotIn((5, 3), topo_strict.corridor_v_cells)
        self.assertNotEqual(topo_strict.cell_region[3, 4], topo_strict.cell_region[12, 4])

        # 2) Vertical 1-tile shaft split by a 1-tile side opening (left open at y=4, WALL_RIGHT solid).
        tj_rows = (
            "######.O:E######",
            "######.#########",
            "######.#########",
            ".......#########",
            "######.#########",
            "######.#########",
            "E:O.............",
            "################",
        )
        room_tj = _room_with_exits(*tj_rows)
        geom_tj = from_rows(*tj_rows)
        topo_tj_base = extract_topology(geom_tj, rules=BASELINE_RULES)
        topo_tj_strict = extract_topology(geom_tj, rules=DEFAULT_RULES)
        self.assertNotEqual(topo_tj_base.cell_region[6, 2], topo_tj_base.cell_region[6, 5])
        self.assertEqual(topo_tj_strict.cell_region[6, 2], topo_tj_strict.cell_region[6, 5])
        solved = HybridRoomSolver(geom_tj, -1, self.motion_index).solve(exits_for(room_tj), (-1, False, ()))
        p01 = next(p for p in solved["pairs"] if p["from_slot"] == 0 and p["to_slot"] == 1)
        self.assertEqual(p01["hybrid_status"], "REACHABLE")
        self.assertEqual(p01["hybrid_tier"], "pure_topology")

    def test_chimney_opposing_wall_width_bounds_and_portals(self):
        # 3-tile wide opposing-wall chimney (x=8..10, y=3..7; 2-tile floor doorway at y=1..2) -> top ledge.
        ch3_rows = (
            "................O:E",
            ".......#...########",
            ".......#...########",
            ".......#...########",
            ".......#...########",
            ".......#...########",
            "...........########",
            "E:O........########",
            "###################",
        )
        room3 = _room_with_exits(*ch3_rows)
        geom3 = from_rows(*ch3_rows)
        by_y3 = {ex.portal.y: ex.slot for ex in exits_for(room3)}
        solved3 = HybridRoomSolver(geom3, -1, self.motion_index).solve(exits_for(room3), (-1, False, ()))
        p01 = next(p for p in solved3["pairs"] if p["from_slot"] == by_y3[1] and p["to_slot"] == by_y3[8])
        self.assertEqual(p01["hybrid_status"], "REACHABLE")
        self.assertEqual(p01["hybrid_tier"], "topology_plus_jump")
        self.assertTrue(any(e["traversal_type"] == "chimney_wall_jump" for e in p01["path"]))
        self.assertFalse(p01["tier_reach"]["pure_topology"])

        # Same shaft widened to 5 tiles (x=8..12, 100u): White net climb is negative (-0.13 t/jump) -> UNKNOWN.
        ch5_rows = (
            "..................O:E",
            ".......#.....########",
            ".......#.....########",
            ".......#.....########",
            ".......#.....########",
            ".......#.....########",
            ".............########",
            "E:O..........########",
            "#####################",
        )
        room5 = _room_with_exits(*ch5_rows)
        geom5 = from_rows(*ch5_rows)
        by_y5 = {ex.portal.y: ex.slot for ex in exits_for(room5)}
        solved5 = HybridRoomSolver(geom5, -1, self.motion_index).solve(exits_for(room5), (-1, False, ()))
        p01_5 = next(p for p in solved5["pairs"] if p["from_slot"] == by_y5[1] and p["to_slot"] == by_y5[8])
        self.assertEqual(p01_5["hybrid_status"], "UNKNOWN")

    def test_single_wall_jump_reach_and_ceiling_block(self):
        # Jump from left floor up to right wall at x=6 (3t gap), then WallJump back onto elevated left ledge (y=4 -> +4t)!
        wj_rows = (
            "................",
            "E:O.............",
            "###.............",
            "......#.........",
            "......#.........",
            "E:O...#.........",
            "################",
        )
        room = _room_with_exits(*wj_rows)
        geom = from_rows(*wj_rows)
        solved_no_wj = HybridRoomSolver(geom, -1, self.motion_index, rules=BASELINE_RULES).solve(
            exits_for(room), (-1, False, ())
        )
        by_y = {ex.portal.y: ex.slot for ex in exits_for(room)}
        lo, hi = by_y[1], by_y[5]
        p_base = next(p for p in solved_no_wj["pairs"] if p["from_slot"] == lo and p["to_slot"] == hi)
        self.assertEqual(p_base["hybrid_status"], "UNKNOWN")

        solved_wj = HybridRoomSolver(geom, -1, self.motion_index, rules=DEFAULT_RULES).solve(
            exits_for(room), (-1, False, ())
        )
        p_wj = next(p for p in solved_wj["pairs"] if p["from_slot"] == lo and p["to_slot"] == hi)
        self.assertEqual(p_wj["hybrid_status"], "REACHABLE")
        self.assertEqual(p_wj["hybrid_tier"], "topology_plus_jump")
        self.assertTrue(any(e["traversal_type"].startswith("wall_jump") for e in p_wj["path"]))

        # Ceiling block across gap prevents WallJump from crossing back to elevated ledge.
        ceil_rows = (
            "######..........",
            "E:O..#..........",
            "###..#..........",
            "......#.........",
            "......#.........",
            "E:O...#.........",
            "################",
        )
        room_blk = _room_with_exits(*ceil_rows)
        geom_blk = from_rows(*ceil_rows)
        by_yb = {ex.portal.y: ex.slot for ex in exits_for(room_blk)}
        solved_blk = HybridRoomSolver(geom_blk, -1, self.motion_index, rules=DEFAULT_RULES).solve(
            exits_for(room_blk), (-1, False, ())
        )
        p_blk = next(p for p in solved_blk["pairs"] if p["from_slot"] == by_yb[1] and p["to_slot"] == by_yb[5])
        self.assertEqual(p_blk["hybrid_status"], "UNKNOWN")

    def test_ledge_grab_3tile_and_pole_leap(self):
        # 3-tile SOLID wall step (wall y=1..3, top crawlable y=4) unlocked by LedgeGrab.
        lg_rows = (
            "................",
            ".............O:E",
            ".......#########",
            ".......#########",
            "E:O....#########",
            "################",
        )
        room_lg = _room_with_exits(*lg_rows)
        geom_lg = from_rows(*lg_rows)
        by_y = {ex.portal.y: ex.slot for ex in exits_for(room_lg)}
        lo, hi = by_y[1], by_y[4]
        p_no = next(
            p for p in HybridRoomSolver(geom_lg, -1, self.motion_index, rules=ABLATION_PRESETS["plus_wall_jump"])
            .solve(exits_for(room_lg), (-1, False, ()))["pairs"]
            if p["from_slot"] == lo and p["to_slot"] == hi
        )
        self.assertEqual(p_no["hybrid_status"], "UNKNOWN")
        p_lg = next(
            p for p in HybridRoomSolver(geom_lg, -1, self.motion_index, rules=ABLATION_PRESETS["plus_ledge_grab"])
            .solve(exits_for(room_lg), (-1, False, ()))["pairs"]
            if p["from_slot"] == lo and p["to_slot"] == hi
        )
        self.assertEqual(p_lg["hybrid_status"], "REACHABLE")
        self.assertTrue(any(e["traversal_type"] == "ledge_grab" for e in p_lg["path"]))

        # Vertical BEAM_V pole (x=4) separated by 3-tile pit (x=5..7) from elevated ledge (x=8..13, y=3).
        pole_high_rows = (
            "................",
            "................",
            "................",
            "....|...........",
            "....|......O:E..",
            "....|...######..",
            "E:O.|...........",
            "#####...........",
        )
        room_pl, geom_pl = _pole_room(*pole_high_rows)
        by_xp = {ex.portal.x: ex.slot for ex in exits_for(room_pl)}
        left_s, right_s = by_xp[2], by_xp[11]
        p_pl_off = next(
            p for p in HybridRoomSolver(geom_pl, -1, self.motion_index, rules=ABLATION_PRESETS["plus_ledge_grab"])
            .solve(exits_for(room_pl), (-1, False, ()))["pairs"]
            if p["from_slot"] == left_s and p["to_slot"] == right_s
        )
        self.assertEqual(p_pl_off["hybrid_status"], "UNKNOWN")
        p_pl_on = next(
            p for p in HybridRoomSolver(geom_pl, -1, self.motion_index, rules=DEFAULT_RULES)
            .solve(exits_for(room_pl), (-1, False, ()))["pairs"]
            if p["from_slot"] == left_s and p["to_slot"] == right_s
        )
        self.assertEqual(p_pl_on["hybrid_status"], "REACHABLE")
        self.assertTrue(any(e["traversal_type"] == "pole_leap" for e in p_pl_on["path"]))


@unittest.skipUnless(
    DEFAULT_ACTIONS_PATH.is_file() and (SNAPSHOT / "dataset.json.gz").is_file(),
    "Derived actions.json or Phase 0 snapshot not present",
)
class HybridSnapshotTests(unittest.TestCase):
    def test_representative_rooms_and_svg_and_resume(self):
        keys = (
            "white/SU/SU_A02",
            "white/SU/SU_B07",
            "white/SU/SU_A34",
            "white/HI/HI_C04",
            "white/SI/SI_C04",
            "downpour-artificer/VS/VS_B08",
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db1 = tmp_path / "serial.sqlite"
            db2 = tmp_path / "parallel.sqlite"
            svg_dir = tmp_path / "svgs"
            r1 = run_hybrid_batch(
                SNAPSHOT, db1, actions_path=DEFAULT_ACTIONS_PATH,
                workers=1, keys=keys, svg_dir=svg_dir, progress=False,
            )
            r2 = run_hybrid_batch(
                SNAPSHOT, db2, actions_path=DEFAULT_ACTIONS_PATH,
                workers=2, keys=keys, progress=False,
            )
            self.assertEqual(r1["metadata"]["result_content_sha256"], r2["metadata"]["result_content_sha256"])
            self.assertEqual(r1["counts"]["exit_attach_rate"], 1.0)
            self.assertEqual(r1["counts"]["entry_attach_rate"], 1.0)
            self.assertEqual(r1["validation_checks"]["vs_b08_isolated_false_positives"], 0)
            self.assertEqual(r1["validation_checks"]["path_audit"]["violation_count"], 0)
            # SU_A34 0->1 pure_topology, HI_C04 0->2 pure_topology & 1->2 throw, SI_C04 0->2 pure_topology.
            hi_pairs = {(p["from_slot"], p["to_slot"]): p for p in r1["sample_rooms"]["white/HI/HI_C04"]["pairs"]}
            self.assertEqual(hi_pairs[0, 2]["hybrid_tier"], "pure_topology")
            self.assertEqual(hi_pairs[2, 0]["hybrid_tier"], "topology_plus_jump")
            self.assertEqual(hi_pairs[1, 2]["hybrid_tier"], "topology_plus_throw")
            # SU_A02 preserves capture evidence without hardcoding hybrid_status=REACHABLE.
            self.assertEqual(r1["sample_rooms"]["white/SU/SU_A02"]["capture_evidence"]["observed_portal_traversal"]["capture"], "024742")
            # SVGs generated and parseable.
            for k in keys:
                svg_file = svg_dir / (k.replace("/", "_") + ".svg")
                self.assertTrue(svg_file.is_file())
                ET.fromstring(svg_file.read_text(encoding="utf-8"))
            # Resume test.
            with closing(sqlite3.connect(db2)) as conn:
                conn.execute("DELETE FROM completed_terrains WHERE terrain=(SELECT terrain FROM rooms WHERE room=?)", ("white/SI/SI_C04",))
                conn.commit()
            r_resumed = run_hybrid_batch(
                SNAPSHOT, db2, actions_path=DEFAULT_ACTIONS_PATH,
                workers=2, keys=keys, resume=True, progress=False,
            )
            self.assertEqual(r_resumed["runtime"]["resume_skipped_terrains"], 5)
            self.assertEqual(r_resumed["metadata"]["result_content_sha256"], r1["metadata"]["result_content_sha256"])

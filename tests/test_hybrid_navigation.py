import sqlite3
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import closing
from pathlib import Path

from navigation_builder.calibrated_batch import DEFAULT_ACTIONS_PATH, load_calibrated_actions
from navigation_builder.dataset import Room, content_hash
from navigation_builder.hybrid_solver import (
    HybridMotionIndex,
    HybridRoomSolver,
    render_hybrid_diagnostic_svg,
    run_hybrid_batch,
)
from navigation_builder.hybrid_topology import attach_portals, extract_topology
from navigation_builder.portals import classify_portals
from navigation_builder.reachability import exits_for
from tests.test_navigation_collision import from_rows
from tests.test_navigation_geometry import SNAPSHOT
from tests.test_navigation_reachability import portal_room


def _room_with_exits(*rows):
    return portal_room(*rows)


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

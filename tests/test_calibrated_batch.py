import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from navigation_builder.calibrated_batch import (
    DEFAULT_ACTIONS_PATH,
    CalibratedRoomSolver,
    PrecomputedIndex,
    evaluate_synthetic_regressions_from_catalog,
    load_calibrated_actions,
    lookup_batch,
    run_batch,
)
from navigation_builder.dataset import Dataset, Room, content_hash
from navigation_builder.reachability import exits_for
from tests.test_navigation_collision import from_rows
from tests.test_navigation_geometry import SNAPSHOT
from tests.test_navigation_reachability import portal_room


@unittest.skipUnless(DEFAULT_ACTIONS_PATH.is_file(), "Derived actions.json not present")
class CalibratedCatalogTests(unittest.TestCase):
    def test_loads_calibrated_actions_and_excludes_anomaly(self):
        catalog = load_calibrated_actions(DEFAULT_ACTIONS_PATH)
        self.assertEqual(catalog.capture_count, 7)
        self.assertEqual(catalog.total_effective_ticks, 8355)
        self.assertEqual(catalog.extracted_action_count, 18)
        self.assertEqual(catalog.transition_count, 11)
        by_id = {f.id: f for f in catalog.families}
        self.assertIn("throw_pounce_single_spear_left", by_id)
        self.assertIn("throw_pounce_spear_then_rock_right", by_id)
        self.assertIn("throw_pounce_double_rock_left", by_id)
        self.assertEqual(by_id["throw_pounce_single_spear_left"].throwables, ("Spear",))
        self.assertEqual(by_id["throw_pounce_spear_then_rock_right"].throwables, ("Spear", "Rock"))
        self.assertEqual(by_id["throw_pounce_double_rock_left"].throwables, ("Rock", "Rock"))
        self.assertEqual(len(catalog.excluded_anomalies), 1)
        self.assertEqual(catalog.excluded_anomalies[0]["capture"], "032112")

    def test_synthetic_regressions_margin_and_criticality(self):
        catalog = load_calibrated_actions(DEFAULT_ACTIONS_PATH)
        regressions = evaluate_synthetic_regressions_from_catalog(catalog)
        self.assertEqual(regressions["wide_landing"]["status"], "ROBUST_IN_FIXTURE")
        self.assertEqual(regressions["wide_landing"]["accepted"], 9)
        self.assertGreaterEqual(regressions["wide_landing"]["min_margin_world"], 10.0)
        self.assertEqual(regressions["narrow_landing"]["status"], "CRITICAL")
        self.assertEqual(regressions["narrow_landing"]["accepted"], 6)
        self.assertEqual(regressions["landing_shifted_one_tile"]["status"], "CRITICAL")
        self.assertEqual(regressions["landing_shifted_one_tile"]["accepted"], 3)
        self.assertEqual(regressions["overhead_collision"]["status"], "CANDIDATE_REJECTED")
        self.assertEqual(regressions["overhead_collision"]["accepted"], 0)

    def test_room_solver_separates_no_throw_and_with_throws(self):
        catalog = load_calibrated_actions(DEFAULT_ACTIONS_PATH)
        index = PrecomputedIndex(catalog)
        # Gap of 6 tiles (x=5..10 open): standard pounce (dx~7) cannot cross from x=3 to x=11 (dx=8),
        # while throw_pounce_spear_then_rock crosses with margin.
        wide_gap = portal_room(
            "......................",
            "......................",
            "E:O................O:E",
            "#####......###########",
        )
        solver = CalibratedRoomSolver(
            from_rows(
                "......................",
                "......................",
                "E:O................O:E",
                "#####......###########",
            ),
            -1,
            index,
        )
        pairs = solver.solve(exits_for(wide_gap), (-1, False, ()))
        forward = next(p for p in pairs if p["from_slot"] == 0 and p["to_slot"] == 1)
        self.assertEqual(forward["status"], "CONDITIONAL")
        self.assertEqual(forward["classification"], "conditional_candidate")
        self.assertEqual(forward["no_throw"]["status"], "UNKNOWN")
        self.assertEqual(forward["with_throws"]["status"], "CONDITIONAL")
        self.assertGreaterEqual(forward["conditions"]["initial_throwables"], 1)
        self.assertTrue(forward["conditions"]["throwable_sequences"])

    def test_internal_shortcuts_not_counted_as_exported_endpoints(self):
        catalog = load_calibrated_actions(DEFAULT_ACTIONS_PATH)
        index = PrecomputedIndex(catalog)
        geometry = from_rows(
            "####################",
            "#.......####.......#",
            "E:O...O::::::O...O:E",
            "####################",
        )
        links = [
            {"slot": i, "node_tile": pipe["end"], "entrances": [pipe["start"]],
             "target": f"fixture/TEST/T_{i}", "status": "exported"}
            for i, pipe in enumerate(geometry.terrain["shortcuts"])
            if pipe["kind"] == "exit"
        ]
        instance = {
            "map_id": "fixture", "region": "TEST", "room": "PIPE",
            "terrain": content_hash(geometry.terrain), "room_asset": "fixture", "settings": None,
            "excluded_placed_object_indices": [], "spawns": [], "issues": [], "links": links,
        }
        room = Room(
            instance, geometry.terrain,
            {"water_level_tile": -1, "water_in_front": False, "level_items": [], "issues": []},
            None,
        )
        solver = CalibratedRoomSolver(geometry, -1, index)
        pairs = solver.solve(exits_for(room), (-1, False, ()))
        self.assertEqual(len(pairs), 2)
        for p in pairs:
            self.assertEqual(p["status"], "REACHABLE")
            self.assertEqual(p["classification"], "model_candidate_with_margin")
            self.assertIn("shortcut_transit", [e["action"] for e in p["path"]])


@unittest.skipUnless(
    DEFAULT_ACTIONS_PATH.is_file() and (SNAPSHOT / "dataset.json.gz").is_file(),
    "Derived actions.json or Phase 0 snapshot not present",
)
class CalibratedBatchSnapshotTests(unittest.TestCase):
    def test_su_a02_and_su_b07_preserve_capture_evidence_without_hardcoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "su_pair.sqlite"
            report = run_batch(
                SNAPSHOT, db,
                actions_path=DEFAULT_ACTIONS_PATH,
                workers=1,
                keys=("white/SU/SU_A02", "white/SU/SU_B07"),
                progress=False,
            )
            su_a02 = lookup_batch(db, "white/SU/SU_A02")
            self.assertEqual(
                [(p["from_slot"], p["to_slot"], p["status"], p["reason"]) for p in su_a02["pairs"]],
                [
                    (0, 1, "UNKNOWN", "portal_approach_out_of_model"),
                    (1, 0, "UNKNOWN", "portal_approach_out_of_model"),
                ],
            )
            self.assertEqual(su_a02["capture_evidence"]["observed_portal_traversal"]["capture"], "024742")
            self.assertEqual(su_a02["capture_evidence"]["observed_portal_traversal"]["from_slot"], 1)
            self.assertEqual(su_a02["capture_evidence"]["observed_portal_traversal"]["to_slot"], 0)

            su_b07 = lookup_batch(db, "white/SU/SU_B07")
            self.assertEqual(su_b07["capture_evidence"]["observed_throw_pounce_contact"]["formal_samples"], 5)
            self.assertEqual(su_b07["capture_evidence"]["observed_throw_pounce_contact"]["first_descending_contact_passed"], 4)
            self.assertEqual(report["counts"]["room_instances_selected"], 2)

    def test_serial_parallel_parity_and_resume(self):
        keys = ("white/SU/SU_A02", "white/SU/SU_B07", "white/SI/SI_C04")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_serial = tmp_path / "serial.sqlite"
            db_parallel = tmp_path / "parallel.sqlite"
            r_serial = run_batch(
                SNAPSHOT, db_serial,
                actions_path=DEFAULT_ACTIONS_PATH,
                workers=1, keys=keys, progress=False,
            )
            r_parallel = run_batch(
                SNAPSHOT, db_parallel,
                actions_path=DEFAULT_ACTIONS_PATH,
                workers=2, keys=keys, progress=False,
            )
            self.assertEqual(
                r_serial["metadata"]["result_content_sha256"],
                r_parallel["metadata"]["result_content_sha256"],
            )
            self.assertEqual(r_serial["statuses"], r_parallel["statuses"])
            self.assertEqual(r_serial["calibrated_classifications"], r_parallel["calibrated_classifications"])

            # Simulate interruption by deleting one terrain from completed_terrains, then resume.
            with closing(sqlite3.connect(db_parallel)) as conn:
                conn.execute("DELETE FROM completed_terrains WHERE terrain=(SELECT terrain FROM rooms WHERE room=?)", ("white/SI/SI_C04",))
                conn.commit()
            r_resumed = run_batch(
                SNAPSHOT, db_parallel,
                actions_path=DEFAULT_ACTIONS_PATH,
                workers=2, keys=keys, resume=True, progress=False,
            )
            self.assertEqual(r_resumed["runtime"]["resume_skipped_terrains"], 2)
            self.assertEqual(
                r_resumed["metadata"]["result_content_sha256"],
                r_serial["metadata"]["result_content_sha256"],
            )

            # Policy mismatch must refuse unsafe resume.
            with self.assertRaisesRegex(ValueError, "cache key"):
                run_batch(
                    SNAPSHOT, db_parallel,
                    actions_path=DEFAULT_ACTIONS_PATH,
                    workers=1, keys=keys, allow_hazard=True, resume=True, progress=False,
                )

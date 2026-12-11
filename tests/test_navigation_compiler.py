import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from navigation_builder.compiler import compile_database, lookup_database
from navigation_builder.dataset import Dataset, json_bytes
from navigation_builder.reachability import analyze_room
from tests.test_navigation_geometry import SNAPSHOT


@unittest.skipUnless((SNAPSHOT / "dataset.json.gz").is_file(), "Phase 0 snapshot not unpacked")
class CompilerTests(unittest.TestCase):
    def test_build_repeat_lookup_and_direct_solver_match(self):
        dataset = Dataset(SNAPSHOT)
        key = "white/SB/SB_H02"
        digest = dataset.rooms[key]["terrain"]
        shared = next(k for k, r in dataset.rooms.items() if k != key and r["terrain"] == digest)
        with tempfile.TemporaryDirectory() as directory:
            first, second = (Path(directory) / name for name in ("first.sqlite", "second.sqlite"))
            report = compile_database(dataset, first, keys=(key, shared))
            repeat = compile_database(dataset, second, keys=(shared, key))
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(report["metadata"], repeat["metadata"])
            self.assertEqual(report["metadata"]["unique_terrains"], 1)
            self.assertEqual(report["metadata"]["room_instances"], 2)
            self.assertEqual(sum(report["statuses"].values()), report["exported_slot_pairs"])
            self.assertGreater(report["reuse"]["pair_cache_hits"] + report["reuse"]["graph_cache_hits"], 0)
            self.assertEqual(json_bytes(lookup_database(first, key)["pairs"]),
                             json_bytes(analyze_room(dataset.room(key))["pairs"]))
            with closing(sqlite3.connect(first)) as connection:
                self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            with self.assertRaisesRegex(ValueError, "Room not in database"):
                lookup_database(first, "white/NO/NO")
            with self.assertRaises(KeyError):
                compile_database(dataset, first, keys=("white/NO/NO",))
            self.assertEqual(first.read_bytes(), second.read_bytes())

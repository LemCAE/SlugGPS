"""Compile or query a deterministic, versioned offline reachability database."""

from collections import Counter, defaultdict
from dataclasses import asdict
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from time import perf_counter

from .dataset import Room, VERSION, content_hash, json_bytes
from .geometry import extract
from .motion import motion_library
from .reachability import ENVIRONMENT_SCOPE, MODEL_VERSIONS, Query, RoomSolver, environment_case, exits_for

DATABASE_VERSION = 1
STATUSES = ("REACHABLE", "CONDITIONAL", "BLOCKED", "UNKNOWN")
SCHEMA = """
CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE rooms (
    room TEXT PRIMARY KEY,
    terrain TEXT NOT NULL,
    details TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE pairs (
    room TEXT NOT NULL REFERENCES rooms(room),
    src INTEGER NOT NULL,
    dst INTEGER NOT NULL,
    status TEXT NOT NULL,
    details TEXT NOT NULL,
    PRIMARY KEY(room, src, dst)
) WITHOUT ROWID;
"""


def _json(value):
    return json_bytes(value).decode("utf-8")


def _source_hash():
    from research.movement import profiles, sim

    package = Path(__file__).resolve().parent
    paths = [package / f"{name}.py" for name in (
        "compiler", "collision", "dataset", "geometry", "envelope", "motion", "graph", "reachability")]
    paths.extend(Path(module.__file__) for module in (profiles, sim))
    return content_hash({path.name: sha256(path.read_bytes()).hexdigest() for path in paths})


def _peak_rss():
    try:
        import resource
        import sys
    except ImportError:
        return None
    amount = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return amount if sys.platform == "darwin" else amount * 1024


def compile_database(dataset, output, query=Query(), *, keys=(), code_revision=None):
    """Publish the complete database atomically. Metrics are returned separately."""
    started = perf_counter()
    selected = sorted(set(keys) if keys else dataset.rooms)
    groups = defaultdict(list)
    for key in selected:
        groups[dataset.rooms[key]["terrain"]].append(key)
    metadata = {"database_version": DATABASE_VERSION, "dataset_schema": VERSION,
                "dataset_sha256": dataset.manifest["content_sha256"],
                "game_version": dataset.manifest["game_version"], "model_versions": MODEL_VERSIONS,
                "model_source_sha256": _source_hash(), "code_revision": code_revision,
                "motion_sha256": motion_library().digest, "profile": "white", "query": asdict(query),
                "environment_scope": ENVIRONMENT_SCOPE, "room_selection_sha256": content_hash(selected),
                "room_instances": len(selected), "unique_terrains": len(groups), "full_dataset": not keys}
    counts = Counter(dict.fromkeys(STATUSES, 0))
    unknown, blocks, links, actions, geometry_issues, motion_issues, reuse = (Counter() for _ in range(7))
    anomalies = {}
    topology_pairs = mapped_pairs = 0
    content = sha256()
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, suffix=".sqlite", delete=False) as temp:
        staged = Path(temp.name)
    try:
        with closing(sqlite3.connect(staged, isolation_level=None)) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.executescript(SCHEMA)
            connection.execute(f"PRAGMA user_version={DATABASE_VERSION}")
            connection.execute("BEGIN")
            for digest, room_keys in sorted(groups.items()):
                terrain = dataset.terrain(digest)
                geometry = extract(terrain)
                exit_count = sum(pipe["kind"] == "exit" for pipe in terrain["shortcuts"])
                topology_pairs += len(room_keys) * exit_count * (exit_count - 1)
                if geometry.anomalies:
                    geometry_issues.update(geometry.anomalies.keys())
                solvers, results = {}, {}
                for key in room_keys:
                    instance = dataset.rooms[key]
                    room = Room(instance, terrain, dataset.manifest["room_assets"][instance["room_asset"]],
                                dataset.manifest["settings"].get(instance["settings"]))
                    exits = exits_for(room)
                    links.update(portal.status for portal in exits)
                    case = environment_case(room)
                    water, nonstandard, unresolved = case
                    # Slot and mouth mappings affect graph queries. Destinations identify exits but
                    # cannot affect an in-room path once its slot has been validated.
                    identity = case, tuple((ex.slot, ex.mouths) for ex in exits if ex.status == "exported")
                    if identity not in results:
                        if len(identity[1]) < 2:
                            pairs = []
                            reuse["skipped_fewer_than_two_exported_slots"] += 1
                        else:
                            if water not in solvers:
                                solvers[water] = RoomSolver(geometry, water, query)
                                reuse["graphs_built"] += 1
                            else:
                                reuse["graph_cache_hits"] += 1
                            pairs = solvers[water].solve(exits, case)
                            reuse["pair_solves"] += 1
                        results[identity] = pairs
                    else:
                        reuse["pair_cache_hits"] += 1
                        pairs = results[identity]
                    env_issues = [*unresolved]
                    if water != -1:
                        env_issues.append("water_model_missing")
                    if nonstandard:
                        env_issues.append("nonstandard_environment")
                    issues = {"geometry": sorted(geometry.anomalies), "environment": env_issues,
                              "source": instance["issues"]}
                    if any(issues.values()):
                        anomalies[key] = issues
                    details = {"portals": [asdict(ex) for ex in exits], "issues": issues,
                               "water_level_tile": water}
                    connection.execute("INSERT INTO rooms VALUES (?, ?, ?)", (key, digest, _json(details)))
                    connection.executemany("INSERT INTO pairs VALUES (?, ?, ?, ?, ?)",
                                           ((key, p["from_slot"], p["to_slot"], p["status"], _json(p)) for p in pairs))
                    content.update(json_bytes([key, digest, details, pairs]) + b"\n")
                    for pair in pairs:
                        status = pair["status"]
                        counts[status] += 1
                        if status == "UNKNOWN":
                            unknown[pair["reason"]] += 1
                        if status == "BLOCKED":
                            blocks[pair["proof"]["reason"]] += 1
                        if pair.get("reason") not in ("exit_mapping_unresolved", "shared_portal_identity_unresolved"):
                            mapped_pairs += 1
                        actions.update(edge["action"] for edge in pair.get("path", ()))
                for solver in solvers.values():
                    motion_issues.update(solver.graph.diagnostics)
            metadata["result_content_sha256"] = content.hexdigest()
            connection.executemany("INSERT INTO metadata VALUES (?, ?)",
                                   ((key, _json(value)) for key, value in sorted(metadata.items())))
            connection.execute("COMMIT")
            verified, = connection.execute("PRAGMA quick_check").fetchone()
            if verified != "ok":
                raise ValueError(f"SQLite quick_check: {verified}")
        staged.replace(output)
    finally:
        staged.unlink(missing_ok=True)
    return {"metadata": metadata, "statuses": counts, "unknown_reasons": unknown,
            "blocked_proofs": blocks, "link_statuses": links, "witness_actions": actions,
            "phase0_directed_mouth_pairs": topology_pairs, "exported_slot_pairs": sum(counts.values()),
            "uniquely_mapped_slot_pairs": mapped_pairs, "excluded_room_instances": len(dataset.rooms) - len(selected),
            "snapshot_rejected_rooms": dataset.manifest["rejected"], "anomalous_instances": anomalies,
            "geometry_issue_terrains": geometry_issues, "motion_diagnostics": motion_issues, "reuse": reuse, "elapsed_seconds": perf_counter() - started,
            "peak_process_rss_bytes": _peak_rss(), "database_bytes": output.stat().st_size}


def lookup_database(path, room):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        version, = connection.execute("PRAGMA user_version").fetchone()
        if version != DATABASE_VERSION:
            raise ValueError(f"Unsupported reachability database version: {version}")
        metadata = {key: json.loads(value) for key, value in connection.execute("SELECT key, value FROM metadata")}
        row = connection.execute("SELECT terrain, details FROM rooms WHERE room=?", (room,)).fetchone()
        if row is None:
            raise ValueError(f"Room not in database: {room}")
        digest, details = row
        pairs = [json.loads(value) for value, in connection.execute(
            "SELECT details FROM pairs WHERE room=? ORDER BY src, dst", (room,))]
        return {"metadata": metadata, "room": room, "terrain_sha256": digest, **json.loads(details), "pairs": pairs}
    finally:
        connection.close()

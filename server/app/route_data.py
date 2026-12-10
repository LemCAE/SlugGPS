"""Offline adapters for snapshot topology and optional P7 room reachability."""

from contextlib import closing
from functools import lru_cache
import json
from pathlib import Path
import sqlite3

from navigation_builder.compiler import DATABASE_VERSION, lookup_database
from navigation_builder.dataset import Dataset

from .route_planner import Connection, Evidence, Location, Planner, RoomId, Topology, Traversal


def snapshot_topology(dataset):
    rooms = {key: RoomId(*key.split("/")) for key in dataset.rooms}
    links = {key: {link["slot"]: link for link in record["links"]}
             for key, record in dataset.rooms.items()}
    ports = {(key, slot) for key, by_slot in links.items() for slot, link in by_slot.items()
             if link["status"] == "exported" and link["target"] in rooms
             and link["node_tile"] is not None and len(link["entrances"]) == 1}

    @lru_cache(maxsize=128)
    def bounds(room):
        terrain = dataset.terrain(dataset.rooms[room.key]["terrain"])
        return terrain["width"], terrain["height"]

    # A region gate arrives by the other copy's return gate. Phase 0 target_slots
    # for a gate name the onward room slot, which isn't the incoming side.
    gate_slots = {}
    for key, slot in sorted(ports):
        link = links[key][slot]
        if link["kind"] == "gate" and link["status"] == "exported":
            gate_slots.setdefault((key, link["target"]), []).append(slot)

    edges = []
    for key, slot in sorted(ports):
        link = links[key][slot]
        target_key = link["target"]
        if link["status"] != "exported" or target_key not in rooms:
            continue
        source, target = rooms[key], rooms[target_key]
        if target.map_id != source.map_id:
            continue
        gate = link["kind"] == "gate"
        candidates = gate_slots.get((target_key, key), ()) if gate else link["target_slots"]
        arrivals = [candidate for candidate in candidates if (target_key, candidate) in ports
                    and links[target_key][candidate]["target"] == key]
        arrival = (Location.portal(target, arrivals[0]) if len(arrivals) == 1
                   else Location(target, "unmapped_arrival"))
        requires = ("allow_region_gates",) if gate else ()
        evidence = Evidence("phase0_world_links", "declared_topology",
                            f"{dataset.manifest['content_sha256']}:{key}:{slot}")
        data = Traversal("CONDITIONAL" if gate else "REACHABLE", evidence,
                         reason="arrival_slot_unresolved" if len(arrivals) != 1 else None, requires=requires)
        edges.append(Connection(Location.portal(source, slot), arrival, data))
    shelters = [rooms[key] for key, room in dataset.rooms.items()
                if set(room["tags"]) & {"SHELTER", "ANCIENTSHELTER"}]
    return Topology(rooms.values(), edges, shelters=shelters, bounds=bounds,
                    ports=(Location.portal(rooms[key], slot) for key, slot in ports),
                    source=f"phase0:{dataset.manifest['content_sha256']}")


class NoReachability:
    def check(self, start, target):
        return Traversal.unknown("room_reachability_provider_not_configured")


class SQLiteReachability:
    def __init__(self, path, dataset):
        self.path = Path(path).resolve()
        self.dataset = dataset
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as connection:
            version, = connection.execute("PRAGMA user_version").fetchone()
            if version != DATABASE_VERSION:
                raise ValueError(f"Unsupported reachability database version: {version}")
            metadata = {key: json.loads(value) for key, value in connection.execute("SELECT key, value FROM metadata")}
        if metadata.get("dataset_sha256") != dataset.manifest["content_sha256"]:
            raise ValueError("Reachability database and route snapshot hashes differ")
        if metadata.get("profile") != "white":
            raise ValueError("Unsupported reachability database profile")
        self.revision = metadata.get("result_content_sha256")
        if not self.revision:
            raise ValueError("Reachability database result hash is missing")

    @lru_cache(maxsize=256)
    def _pairs(self, room):
        try:
            data = lookup_database(self.path, room.key)
        except ValueError as error:
            if str(error) == f"Room not in database: {room.key}":
                return {}
            raise
        if (data["metadata"]["result_content_sha256"] != self.revision
                or data["terrain_sha256"] != self.dataset.rooms[room.key]["terrain"]):
            return {}
        return {(pair["from_slot"], pair["to_slot"]): pair for pair in data["pairs"]}

    def check(self, start, target):
        evidence = Evidence("p7_sqlite", "offline_model",
                            f"{self.revision}:{start.room.key}:{start.slot}:{target.slot}")
        if start.room.map_id not in ("white", "downpour-white"):
            return Traversal.unknown("profile_out_of_scope", evidence)
        if start.kind != "slot" or target.kind != "slot":
            return Traversal.unknown("p7_requires_two_portal_slots", evidence)
        if start.pose != "portal" or target.pose not in ("portal", None):
            return Traversal.unknown("p7_portal_pose_required", evidence)
        pair = self._pairs(start.room).get((start.slot, target.slot))
        if pair is None:
            return Traversal.unknown("p7_pair_missing", evidence)
        status = pair["status"]
        conditions = pair.get("conditions", {})
        requires = tuple(conditions.keys() - {"initial_throwables"})
        reason = pair.get("reason") or pair.get("proof", {}).get("reason")
        return Traversal(status, evidence, reason, requires=tuple(sorted(requires)),
                         throwables_required=conditions.get("initial_throwables", 0),
                         throwables_consumed=pair.get("throwables_consumed", 0),
                         condition_details=conditions or None)


def load_planner(snapshot, database=None):
    dataset = Dataset(snapshot)
    provider = NoReachability() if database is None else SQLiteReachability(database, dataset)
    return Planner(snapshot_topology(dataset), provider)

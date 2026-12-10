"""Plan through directed room connections using explicit local movement evidence."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from math import isfinite
from typing import Literal, Protocol

from .route_search import shortest_path

ReachStatus = Literal["REACHABLE", "CONDITIONAL", "BLOCKED", "UNKNOWN"]
ROUTE_SCHEMA = 1


@dataclass(frozen=True, order=True)
class RoomId:
    map_id: str
    region: str
    room: str

    @property
    def key(self):
        return "/".join((self.map_id, self.region, self.room))


@dataclass(frozen=True)
class Location:
    room: RoomId
    kind: Literal["room", "slot", "position", "unmapped_arrival"] = "room"
    slot: int | None = None
    tile: tuple[int, int] | None = None
    pose: str | None = None

    def __post_init__(self):
        if self.kind not in ("room", "slot", "position", "unmapped_arrival"):
            raise ValueError("invalid_route_location")
        if self.kind == "slot":
            if type(self.slot) is not int or self.slot < 0 or self.tile is not None:
                raise ValueError("invalid_route_location")
        elif self.kind == "position":
            if self.slot is not None or self.tile is None or len(self.tile) != 2:
                raise ValueError("invalid_route_location")
        elif self.slot is not None or self.tile is not None or self.pose is not None:
            raise ValueError("invalid_route_location")

    @classmethod
    def portal(cls, room, slot, pose="portal"):
        return cls(room, "slot", slot=slot, pose=pose)


@dataclass(frozen=True)
class Goal:
    location: Location
    nearest_shelter: bool = False


@dataclass(frozen=True)
class Evidence:
    source: str
    level: str
    reference: str | None = None


@dataclass(frozen=True)
class Traversal:
    status: ReachStatus
    evidence: Evidence
    reason: str | None = None
    distance_gu: float | None = None
    duration_s: float | None = None
    risk_points: float | None = None
    estimated: bool = False
    requires: tuple[str, ...] = ()
    throwables_required: int = 0
    throwables_consumed: int = 0
    condition_details: dict | None = None

    def __post_init__(self):
        if self.status not in ("REACHABLE", "CONDITIONAL", "BLOCKED", "UNKNOWN"):
            raise ValueError("invalid_reachability_status")
        if any(v is not None and (not isfinite(v) or v < 0)
               for v in (self.distance_gu, self.duration_s, self.risk_points)):
            raise ValueError("invalid_traversal_metrics")
        if not 0 <= self.throwables_consumed <= self.throwables_required <= 2:
            raise ValueError("invalid_traversal_resources")
        if self.status == "REACHABLE" and (self.requires or self.throwables_required):
            raise ValueError("reachable_traversal_has_conditions")

    @classmethod
    def unknown(cls, reason, evidence=Evidence("provider", "missing")):
        return cls("UNKNOWN", evidence, reason)


class ReachabilityProvider(Protocol):
    def check(self, start: Location, target: Location) -> Traversal | None:
        """Evaluate this ordered in-room movement, including the requested endpoint poses."""


@dataclass(frozen=True)
class Connection:
    departure: Location
    arrival: Location
    traversal: Traversal


class Topology:
    def __init__(self, rooms, connections, *, shelters=(), ports=(), bounds=None, source="provided"):
        self.rooms = frozenset(rooms)
        self.shelters = frozenset(shelters)
        self.source = source
        self._bounds = bounds
        self.ports = {(port.room, port.slot) for port in ports}
        self.departures = defaultdict(dict)
        for edge in sorted(connections, key=lambda e: (e.departure.room, e.departure.slot or 0, e.departure.pose or "")):
            start, end = edge.departure, edge.arrival
            if (start.kind != "slot" or end.kind not in ("slot", "unmapped_arrival")
                    or start.room not in self.rooms or end.room not in self.rooms
                    or start.room.map_id != end.room.map_id):
                raise ValueError("invalid_connection")
            if start in self.departures[start.room]:
                raise ValueError("duplicate_departure")
            self.departures[start.room][start] = edge
            self.ports.add((start.room, start.slot))
            if end.kind == "slot":
                self.ports.add((end.room, end.slot))

    def validate(self, location):
        if location.room not in self.rooms:
            raise ValueError("unknown_room")
        if location.kind == "slot":
            if (location.room, location.slot) not in self.ports:
                raise ValueError("unknown_portal_slot")
        if location.kind == "position":
            size = self._bounds(location.room) if self._bounds else None
            if (location.tile is None or any(x < 0 for x in location.tile)
                    or size and any(x >= limit for x, limit in zip(location.tile, size))):
                raise ValueError("invalid_route_position")


@dataclass(frozen=True)
class CostWeights:
    per_game_unit: float = 0.05
    per_second: float = 1.0
    per_risk_point: float = 4.0
    crossing_cost: float = 1.0
    missing_metrics_cost: float = 2.0
    estimated_cost: float = 1.0
    unknown_cost: float = 25.0

    def __post_init__(self):
        if any(not isfinite(v) or v < 0 for v in asdict(self).values()):
            raise ValueError("invalid_route_cost")

    def score(self, traversal, crossing):
        return {
            "distance": self.per_game_unit * (traversal.distance_gu or 0),
            "duration": self.per_second * (traversal.duration_s or 0),
            "risk": self.per_risk_point * (traversal.risk_points or 0),
            "crossing": self.crossing_cost if crossing else 0,
            "missing_metrics": self.missing_metrics_cost if not crossing and (
                (self.per_game_unit > 0 and traversal.distance_gu is None)
                or (self.per_second > 0 and traversal.duration_s is None)
            ) else 0,
            "estimated": self.estimated_cost if traversal.estimated else 0,
            "unknown": self.unknown_cost if traversal.status == "UNKNOWN" else 0,
        }


@dataclass(frozen=True)
class Options:
    allow_unknown: bool = False
    conditions: frozenset[str] = frozenset()
    throwables: int = 0
    weights: CostWeights = CostWeights()

    def __post_init__(self):
        if not 0 <= self.throwables <= 2:
            raise ValueError("invalid_route_resources")


@dataclass(frozen=True)
class Node:
    location: Location
    ready_to_cross: bool
    remaining: int


class Planner:
    def __init__(self, topology, provider: ReachabilityProvider):
        self.topology = topology
        self.provider = provider

    def plan(self, start, goal, options=Options()):
        self.topology.validate(start)
        target = goal.location
        if goal.nearest_shelter:
            if not any((r.map_id, r.region) == (target.room.map_id, target.room.region)
                       for r in self.topology.rooms):
                raise ValueError("unknown_room")
        else:
            self.topology.validate(target)
        if start.room.map_id != target.room.map_id:
            raise ValueError("cross_campaign_route")
        evaluated = {}
        initial = Node(start, False, options.throwables)

        def matches(node):
            here = node.location
            if goal.nearest_shelter:
                return here.room in self.topology.shelters and here.room.region == target.room.region
            return here.room == target.room and (target.kind == "room" or
                (here.kind, here.slot, here.tile) == (target.kind, target.slot, target.tile)
                and (target.pose is None or here.pose == target.pose))

        def local_options(here):
            departures = self.topology.departures.get(here.room, {})
            for out in departures:
                yield out, True
            if target.room == here.room and target.kind == "position":
                yield target, False
            if target.room == here.room and target.kind == "slot":
                # An inbound-only port can also be a precise destination.
                if not any(out.slot == target.slot and (target.pose is None or target.pose == out.pose)
                           for out in departures):
                    yield target, False

        def search(*, allow_unknown=False, diagnostic=False):
            def expand(node):
                here = node.location
                if node.ready_to_cross:
                    cross = self.topology.departures[here.room][here]
                    candidates = [(cross.arrival, False, "crossing", cross.traversal)]
                else:
                    candidates = []
                    for end, ready in local_options(here):
                        pair = here, end
                        if pair not in evaluated:
                            evaluated[pair] = self.provider.check(here, end) or Traversal.unknown(
                                "missing_room_reachability")
                        candidates.append((end, ready, "in_room", evaluated[pair]))
                for end, ready, kind, data in candidates:
                    if data.status == "BLOCKED" or (data.status == "UNKNOWN" and not allow_unknown):
                        continue
                    unmet = sorted(set(data.requires) - options.conditions)
                    unavailable = node.remaining < data.throwables_required
                    if data.status == "CONDITIONAL" and not (data.requires or data.throwables_required):
                        unmet.append("unresolved_condition")
                    if (unmet or unavailable) and not diagnostic:
                        continue
                    remaining = max(0, node.remaining - data.throwables_consumed)
                    step = Node(end, ready, remaining)
                    costs = options.weights.score(data, kind == "crossing")
                    weight = sum(costs.values())
                    segment = {"kind": kind, "start": asdict(here), "end": asdict(end),
                               **asdict(data), "cost_components": costs, "cost": weight,
                               "unmet_conditions": unmet, "insufficient_throwables": unavailable}
                    yield step, weight, segment

            end, before = shortest_path(initial, matches, expand)
            if end is None:
                return None
            path = []
            node = end
            while before[node] is not None:
                node, segment = before[node]
                path.append(segment)
            return end, path[::-1]

        result = {"schema_version": ROUTE_SCHEMA, "mode": "experimental", "topology": self.topology.source,
                  "start": asdict(start), "goal": asdict(goal), "weights": asdict(options.weights),
                  "accepted_conditions": sorted(options.conditions), "initial_throwables": options.throwables}
        found = search()
        if found is None and options.allow_unknown:
            found = search(allow_unknown=True)
        if found is None:
            diagnostic = search(allow_unknown=True, diagnostic=True)
            if diagnostic is None:
                return {**result, "status": "no_route", "reason": "no_path_in_supplied_topology_and_model"}
            blockers = []
            for step in diagnostic[1]:
                if step["status"] == "UNKNOWN" or step["unmet_conditions"] or step["insufficient_throwables"]:
                    blockers.append({key: step[key] for key in (
                        "kind", "start", "end", "status", "reason", "evidence", "unmet_conditions",
                        "condition_details", "throwables_required", "insufficient_throwables")})
            return {**result, "status": "unconfirmed", "reason": "route_requires_unconfirmed_segments",
                    "blockers": blockers}
        end, segments = found
        preview = any(step["status"] == "UNKNOWN" for step in segments)
        conditional = any(step["status"] == "CONDITIONAL" for step in segments)
        metrics = {}
        for field in ("distance_gu", "duration_s", "risk_points"):
            known = [s[field] for s in segments if s[field] is not None]
            metrics[field] = {"known_subtotal": sum(known) if known else None,
                              "missing_segments": len(segments) - len(known)}
        return {**result, "status": "preview" if preview else "conditional" if conditional else "found",
                "arrival": asdict(end.location), "segments": segments, "metrics": metrics,
                "cost": sum(step["cost"] for step in segments), "remaining_throwables": end.remaining,
                "crossings": sum(step["kind"] == "crossing" for step in segments)}

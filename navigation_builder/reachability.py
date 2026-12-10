"""Solve ordered exit pairs and retain explicit evidence or uncertainty."""

from collections import Counter, deque
from dataclasses import asdict, dataclass
from functools import cached_property

from .collision import COLLISION_VERSION
from .dataset import content_hash
from .envelope import ENVELOPE_VERSION
from .geometry import GEOMETRY_VERSION, Feature, environment, extract
from .graph import GRAPH_VERSION, PORTAL, RoomGraph, State, search, witness
from .motion import STANDARD, motion_library

SOLVER_VERSION = 1
MODEL_VERSIONS = {"geometry": GEOMETRY_VERSION, "envelope": ENVELOPE_VERSION,
                  "collision": COLLISION_VERSION, "graph": GRAPH_VERSION, "solver": SOLVER_VERSION}
ENVIRONMENT_SCOPE = "static_terrain_standard_gravity_and_no_scripted_movement"


@dataclass(frozen=True)
class Query:
    throw_budget: int = 0
    allow_hazard: bool = False

    def __post_init__(self):
        if not 0 <= self.throw_budget <= 2:
            raise ValueError("Throw budget must be between 0 and 2")


@dataclass(frozen=True)
class Exit:
    slot: int
    target: str | None
    status: str
    mouths: tuple[tuple[int, int], ...]

    @property
    def portal(self):
        return State(*self.mouths[0], PORTAL) if len(self.mouths) == 1 and self.status == "exported" else None


def exits_for(room):
    pipes = {tuple(p["start"]): tuple(p["end"]) for p in room.terrain["shortcuts"] if p["kind"] == "exit"}
    exits = []
    for link in sorted(room.instance["links"], key=lambda row: row["slot"]):
        node = link["node_tile"]
        entrances = tuple(sorted({tuple(cell) for cell in link["entrances"]
                                  if node is not None and pipes.get(tuple(cell)) == tuple(node)}))
        exits.append(Exit(link["slot"], link["target"], link["status"], entrances))
    return exits


def _edge_payload(edge):
    value = asdict(edge)
    value["hazards"] = sorted(edge.hazards)
    return value


class Isolation:
    """Over-approximate geometric connectivity using every non-solid cell and verified pipes."""

    def __init__(self, geometry):
        self.geometry = geometry

    @cached_property
    def components(self):
        g = self.geometry
        if any(g.anomalies.get(kind) for kind in ("unknown_tile_code", "unresolved_internal_shortcut", "dead_shortcut")):
            return {}
        if any(not g.at(x, y) & Feature.SOLID.value
               for x in range(g.width) for y in (0, g.height - 1)):
            return {}
        if any(not g.at(x, y) & Feature.SOLID.value
               for y in range(g.height) for x in (0, g.width - 1)):
            return {}
        pipes = {tuple(p["start"]): tuple(p["end"]) for p in g.terrain["shortcuts"] if p["kind"] == "normal"}
        # Non-player, non-exit abstract transit is unresolved in an isolation proof.
        if any(p["kind"] not in ("exit", "normal", "den") for p in g.terrain["shortcuts"]):
            return {}
        remaining = {g.index(*cell) for flag in (Feature.OPEN, Feature.SLOPE) for cell in g.points(flag)}
        components = {}
        origin = 0
        for index in range(len(g.masks)):
            if index not in remaining:
                continue
            origin += 1
            remaining.remove(index)
            pending = deque([index])
            while pending:
                current = pending.popleft()
                x, y = current // g.height, g.height - 1 - current % g.height
                components[x, y] = origin
                neighbors = [(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]
                if (x, y) in pipes:
                    neighbors.append(pipes[x, y])
                for cell in neighbors:
                    idx = g.index(*cell)
                    if idx in remaining:
                        remaining.remove(idx)
                        pending.append(idx)
        return components

    def evidence(self, start, end):
        a, b = self.components.get(start), self.components.get(end)
        if a is not None and b is not None and a != b:
            return {"reason": "disjoint_static_geometry", "source_component": a, "target_component": b,
                    "scope": "sealed_static_grid_with_internal_player_shortcuts"}


def environment_case(room):
    info = environment(room)
    effects = {token.partition("-")[0].strip().lower() for line in info["effects"]
               for token in line.split(",")}
    objects = {obj["kind"].lower() for i, obj in enumerate(info["placed_objects"])
               if i not in info["excluded_placed_object_indices"]}
    keys = {line.partition(":")[0].strip().lower() for line in info["environment_settings"]}
    gravity = {"zerog", "brokenzerog", "lowgravity", "antigravity", "gravitydisruptor"}
    known_nonstandard = bool(gravity & (effects | objects | keys)
                             or any(name.startswith("waterflux") for name in effects | objects | keys))
    prerequisites = tuple(reason for reason in info["unresolved"] if reason != "water_model_missing")
    return info["water_level_tile"], known_nonstandard, prerequisites


class RoomSolver:
    def __init__(self, geometry, water, query, *, graph=None):
        self.graph = graph if graph is not None else RoomGraph(geometry, water=water, throws=query.throw_budget > 0)
        self.isolation = Isolation(geometry)
        self.query = query

    def _source_paths(self, start, targets):
        # Explore one source once per policy. Optional conditions only run for unresolved targets.
        remaining = set(targets)
        found = {}
        policies = [(0, False)]
        if self.query.throw_budget:
            policies.append((self.query.throw_budget, False))
        if self.query.allow_hazard:
            policies.append((0, True))
            if self.query.throw_budget:
                policies.append((self.query.throw_budget, True))
        for budget, risk in policies:
            if not remaining:
                break
            paths = search(self.graph, (start,), budget, allow_hazard=risk, goals=remaining)
            for state, resource in paths:
                if state in remaining:
                    found[state] = witness(paths, (state, resource))
                    remaining.remove(state)
        return found

    def solve(self, exits, case):
        water, nonstandard, prerequisites = case
        active = [exit for exit in exits if exit.status == "exported"]
        distinct_mouths = Counter(exit.portal for exit in active if exit.portal)
        portal_targets = {exit.portal for exit in active if distinct_mouths[exit.portal] == 1}
        usable = {portal for portal in portal_targets if self.graph.has_portal_attachment(portal)} if not nonstandard else set()
        pairs = []
        for a in active:
            others = usable - {a.portal}
            start = a.portal
            paths = self._source_paths(start, others) if start in usable and others else {}
            for b in active:
                if a.slot == b.slot:
                    continue
                end = b.portal
                pair = {"from_slot": a.slot, "to_slot": b.slot}
                if start is None or end is None:
                    result = {"status": "UNKNOWN", "reason": "exit_mapping_unresolved"}
                elif start not in portal_targets or end not in portal_targets:
                    result = {"status": "UNKNOWN", "reason": "shared_portal_identity_unresolved"}
                elif end in paths:
                    path = paths[end]
                    used = needed = 0
                    for edge in path:
                        needed = max(needed, used + edge.resources.required)
                        used += edge.resources.consumed
                    hazards = sorted({cell for edge in path for cell in edge.hazards})
                    conditions = {}
                    if needed:
                        conditions["initial_throwables"] = needed
                    if hazards:
                        conditions["accept_wormgrass_exposure"] = hazards
                    if prerequisites:
                        conditions["assume_standard_environment"] = prerequisites
                    result = {"status": "CONDITIONAL" if conditions else "REACHABLE",
                              "conditions": conditions, "throwables_consumed": used,
                              "evidence": "offline_model_witness", "path": [_edge_payload(edge) for edge in path]}
                elif not nonstandard and (proof := self.isolation.evidence(start.cell, end.cell)):
                    result = {"status": "BLOCKED", "proof": proof}
                else:
                    reason = "no_model_witness"
                    if nonstandard:
                        reason = "nonstandard_environment"
                    elif start not in usable or end not in usable:
                        reason = "portal_approach_out_of_model"
                    elif water != -1:
                        reason = "water_model_missing"
                    elif prerequisites:
                        reason = "unresolved_environment_or_motion"
                    result = {"status": "UNKNOWN", "reason": reason}
                pairs.append({**pair, **result})
        return pairs


def analyze_room(room, query=Query()):
    exits = exits_for(room)
    case = environment_case(room)
    solver = RoomSolver(extract(room.terrain), case[0], query)
    pairs = solver.solve(exits, case)
    return {"room": "/".join(room.instance[k] for k in ("map_id", "region", "room")),
            "terrain_sha256": room.instance["terrain"], "environment": environment(room),
            "versions": MODEL_VERSIONS, "motion_sha256": motion_library().digest,
            "model": ENVIRONMENT_SCOPE, "environment_model": STANDARD,
            "profile": "white", "query": asdict(query), "portals": [asdict(exit) for exit in exits],
            "pairs": pairs, "diagnostics": dict(solver.graph.diagnostics),
            "result_sha256": content_hash(pairs)}

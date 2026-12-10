"""Lazy directed graph of checked, stable body states in one room."""

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from functools import lru_cache
from math import cos, pi, sin

from .collision import body_segments, check_sweep, make_sweep, supported, validate_prefix
from .envelope import TILE, Prefix, landing_envelope
from .geometry import Feature as F
from .motion import CORRIDOR, CRAWL, HANG, POLE, STAND, Frame, Resources, motion_library

GRAPH_VERSION = 1
PORTAL = "portal"


@dataclass(frozen=True, order=True)
class State:
    x: int
    y: int
    pose: str
    facing: int = 0

    @property
    def cell(self):
        return self.x, self.y


@dataclass(frozen=True)
class Edge:
    source: State
    target: State
    action: str
    hazards: frozenset = frozenset()
    resources: Resources = Resources()
    prefix: Prefix | None = None


@lru_cache(maxsize=4)
def _launch_options(profile_id):
    groups = defaultdict(list)
    trajectories = {trajectory.id: trajectory for trajectory in motion_library(profile_id).trajectories}
    for (pose, facing, offset), prefixes in landing_envelope(profile_id).items():
        # A resting upright state can turn before applying either horizontal input.
        for prefix in prefixes:
            groups[pose, 0 if pose == STAND else facing].append((offset, trajectories[prefix.trajectory], prefix))
    return {key: tuple(options) for key, options in groups.items()}


ZERO = (0., 0.)


def _stationary(head, hips):
    return Frame(head, hips, ZERO, ZERO)


@lru_cache(maxsize=8192)
def _local_sweep(frames, profile, floors):
    return make_sweep(tuple(segment for a, b in zip(frames, frames[1:])
                            for segment in body_segments(a, b, profile, floors=floors)))


class RoomGraph:
    def __init__(self, geometry, *, water=-1, profile_id="white", throws=False, ballistic=True):
        self.geometry = geometry
        self.water = water
        self.profile = motion_library(profile_id).profile
        self.throws = throws
        self.ballistic = ballistic
        self.candidates = _launch_options(profile_id)
        self.diagnostics = Counter()
        self._edges = {}
        self._valid = {}
        self._mouths = defaultdict(list)
        self._attachments = defaultdict(list)
        self._pipes = {}
        self._prepare_portals()

    def _prepare_portals(self):
        unresolved = set(self.geometry.anomalies.get("unresolved_internal_shortcut", []))
        for pipe in self.geometry.terrain["shortcuts"]:
            start = tuple(pipe["start"])
            if pipe["kind"] == "normal" and start not in unresolved:
                self._pipes[start] = tuple(pipe["end"])
            if pipe["kind"] not in ("exit", "normal") or len(pipe["path"]) < 2:
                continue
            x, y = start
            inside_x, inside_y = pipe["path"][1]
            direction = inside_x - x
            if not direction or inside_y != y:
                self.diagnostics["unsupported_portal_approach"] += 1
                continue
            portal = State(x, y, PORTAL)
            # The leading chunk reaches the mouth from outside. Transport owns the pipe interior.
            ground = State(x - 2 * direction, y, CRAWL, direction)
            if self.valid(ground):
                body = self.frame(ground)
                advance = (x - ground.x) * TILE + TILE / 2 - body.head[0]
                entered = _stationary((body.head[0] + advance, body.head[1]),
                                      (body.hips[0] + advance, body.hips[1]))
                result = self._check(ground.cell, (body, entered))
                if result.reason is None and supported(
                    self.geometry, ground.cell, entered.hips, self.profile.chunk1_rad
                ):
                    self._mouths[portal].append(Edge(portal, ground, "shortcut_exit", result.hazards))
                    self._attachments[ground].append(Edge(ground, portal, "shortcut_enter", result.hazards))
            if not self._mouths[portal]:
                self.diagnostics["no_valid_portal_alignment"] += 1

    def frame(self, state, origin=None):
        x, y = origin or state.cell
        dx, dy = (state.x - x) * TILE, (state.y - y) * TILE
        middle = TILE / 2
        r0, r1, d = self.profile.chunk0_rad, self.profile.chunk1_rad, self.profile.chunk_distance
        head, hips = {
            STAND: ((middle, r1 + d), (middle, r1)),
            CRAWL: ((middle + state.facing * d, r0), (middle, r1)),
            POLE: ((middle, middle), (middle, middle - d)),
            HANG: ((middle, middle), (middle, middle - d)),
            CORRIDOR: ((middle, middle + state.facing * d), (middle, middle)),
        }[state.pose]
        return _stationary((head[0] + dx, head[1] + dy), (hips[0] + dx, hips[1] + dy))

    def _check(self, origin, frames, *, floors=True):
        sweep = _local_sweep(frames, self.profile, floors)
        return check_sweep(self.geometry, origin, sweep, self.water)

    def valid(self, state):
        cached = self._valid.get(state)
        if cached is not None:
            return cached
        mask = self.geometry.at(*state.cell)
        if state.pose in (STAND, CRAWL):
            suitable = bool(mask & F.SUPPORT.value)
        else:
            suitable = bool(mask & {POLE: F.BEAM_V.value, HANG: F.BEAM_H.value,
                                    CORRIDOR: F.CORRIDOR_V.value}[state.pose])
        if suitable:
            frame = self.frame(state)
            if state.pose == CRAWL:
                suitable = supported(self.geometry, state.cell, frame.head, self.profile.chunk0_rad)
            if state.pose == CORRIDOR:
                suitable = bool(self.geometry.at(state.x, state.y + state.facing) & F.CORRIDOR_V.value)
            if suitable:
                suitable = self._check(state.cell, (frame, frame)).reason is None
        self._valid[state] = bool(suitable)
        return bool(suitable)

    def _local(self, source, target, action, frames=None):
        if not self.valid(target):
            return
        if frames is None:
            frames = self.frame(source), self.frame(target, source.cell)
        result = self._check(source.cell, frames, floors=source.pose != CORRIDOR)
        if result.reason is None:
            yield Edge(source, target, action, result.hazards)
        else:
            self.diagnostics[result.reason] += 1

    def _ground_edges(self, state):
        x, y = state.cell
        for dx in (-1, 1):
            yield from self._local(state, State(x + dx, y, state.pose, state.facing),
                                   "walk" if state.pose == STAND else "crawl")
        for direction in ((-1, 1) if state.pose == STAND else (state.facing,)):
            standing, crouched = State(x, y, STAND), State(x, y, CRAWL, direction)
            r0, r1, d = self.profile.chunk0_rad, self.profile.chunk1_rad, self.profile.chunk_distance
            middle = TILE / 2
            ends = tuple(_stationary((middle + direction * d * sin(i * pi / 12),
                                      max(r0, r1 + d * cos(i * pi / 12))), (middle, r1))
                         for i in range(1, 6))
            frames = (self.frame(standing), *ends, self.frame(crouched))
            if state.pose == STAND:
                yield from self._local(state, crouched, "crouch", frames)
            else:
                yield from self._local(state, standing, "stand_up", frames[::-1])
        if state.pose == STAND:
            for pose in (POLE, HANG):
                yield from self._local(state, State(x, y + 1, pose), "grab_beam")
            # Vertical corridors only connect where the body enters the axis from a supported pose.
            yield from self._local(state, State(x, y, CORRIDOR, 1), "enter_corridor")

    def _flight_edges(self, state):
        x, y = state.cell
        emitted = set()
        for (dx, dy), trajectory, prefix in self.candidates[state.pose, state.facing]:
            if trajectory.resources.required and not self.throws:
                continue
            target = State(x + dx, y + dy, state.pose, state.facing)
            key = target, trajectory.resources
            if target == state or (*key, False) in emitted or not self.valid(target):
                continue
            result = validate_prefix(self.geometry, state.cell, trajectory, prefix, self.profile, self.water)
            if result.reason:
                self.diagnostics[result.reason] += 1
                continue
            rest = self.frame(target, state.cell)
            # Model a small supported settling movement before permitting the next action.
            landing = _stationary(result.head, result.hips)
            if any(sum((a - b) ** 2 for a, b in zip(p, q)) > 12 ** 2 for p, q in
                   ((landing.head, rest.head), (landing.hips, rest.hips))):
                self.diagnostics["settling_out_of_model"] += 1
                continue
            if not supported(self.geometry, state.cell, rest.hips, self.profile.chunk1_rad):
                continue
            settled = self._check(target.cell, tuple(
                _stationary(tuple(v - offset * TILE for v, offset in zip(frame.head, (dx, dy))),
                            tuple(v - offset * TILE for v, offset in zip(frame.hips, (dx, dy))))
                for frame in (landing, rest)))
            if settled.reason:
                self.diagnostics[settled.reason] += 1
                continue
            hazards = result.hazards | settled.hazards
            # Prefer retaining separate safe and risky possibilities between the same states.
            key = target, trajectory.resources, bool(hazards)
            if key not in emitted:
                emitted.add(key)
                yield Edge(state, target, trajectory.id, hazards, trajectory.resources, prefix)

    def _outgoing(self, state):
        if state.pose == PORTAL:
            yield from self._mouths.get(state, ())
            if end := self._pipes.get(state.cell):
                target = State(*end, PORTAL)
                if self._mouths.get(state) and self._mouths.get(target):
                    yield Edge(state, target, "shortcut_transit")
            return
        if not self.valid(state):
            return
        yield from self._attachments.get(state, ())
        x, y = state.cell
        if state.pose in (STAND, CRAWL):
            yield from self._ground_edges(state)
            if self.ballistic:
                yield from self._flight_edges(state)
        elif state.pose in (HANG, POLE):
            for delta in (-1, 1):
                target = State(x + (delta if state.pose == HANG else 0),
                               y + (delta if state.pose == POLE else 0), state.pose)
                yield from self._local(state, target, "hang_move" if state.pose == HANG else "climb_pole")
            yield from self._local(state, State(x, y - 1, STAND), "release_beam_to_floor")
        elif state.pose == CORRIDOR:
            if state.facing == 1:
                yield from self._local(state, State(x, y, STAND), "leave_corridor")
            for delta in (-1, 1):
                yield from self._local(state, State(x, y + delta, CORRIDOR, state.facing), "corridor_step")

    def has_portal_attachment(self, state):
        return bool(self._mouths.get(state))

    def edges(self, state):
        if state not in self._edges:
            self._edges[state] = tuple(self._outgoing(state))
        return self._edges[state]


def search(graph, starts, budget=0, *, allow_hazard=False, goals=None):
    """Track remaining resource per visit and retain predecessors for witness reconstruction."""
    parents = {(state, budget): None for state in starts}
    pending = deque(parents)
    remaining_goals = set(goals) if goals is not None else None
    while pending:
        state, remaining = visit = pending.popleft()
        if remaining_goals is not None:
            remaining_goals.discard(state)
            if not remaining_goals:
                break
        for edge in graph.edges(state):
            if remaining < edge.resources.required or (edge.hazards and not allow_hazard):
                continue
            next_visit = edge.target, remaining - edge.resources.consumed
            if next_visit not in parents:
                parents[next_visit] = visit, edge
                pending.append(next_visit)
    return parents


def witness(parents, target):
    path = []
    while parents[target] is not None:
        target, edge = parents[target]
        path.append(edge)
    return path[::-1]

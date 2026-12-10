"""Continuous swept disks for the linear segments of the offline reference model."""

from dataclasses import dataclass
from functools import lru_cache
from math import floor

from server.app.room_geometry import FLOOR, SLOPE, SOLID

from .envelope import TILE
from .geometry import Feature

COLLISION_VERSION = 1
EPS = 1e-7
RECT = ((0, 0), (TILE, 0), (TILE, TILE), (0, TILE))
TRIANGLES = {
    "lower_left": (RECT[0], RECT[1], RECT[3]),
    "lower_right": RECT[:3],
    "upper_left": (RECT[0], RECT[2], RECT[3]),
    "upper_right": RECT[1:],
}


def lerp(a, b, fraction):
    return tuple(x + (y - x) * fraction for x, y in zip(a, b))


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _point_segment_sq(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = max(0., min(1., ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length)) if length else 0.
    return (p[0] - a[0] - t * dx) ** 2 + (p[1] - a[1] - t * dy) ** 2


def _segments_cross(a, b, c, d):
    for axis in (0, 1):
        if max(min(a[axis], b[axis]), min(c[axis], d[axis])) > min(max(a[axis], b[axis]), max(c[axis], d[axis])):
            return False
    return _cross(a, b, c) * _cross(a, b, d) <= 0 and _cross(c, d, a) * _cross(c, d, b) <= 0


def _segments_sq(a, b, c, d):
    if _segments_cross(a, b, c, d):
        return 0.
    return min(_point_segment_sq(p, c, d) for p in (a, b)) if a == b else min(
        _point_segment_sq(a, c, d), _point_segment_sq(b, c, d),
        _point_segment_sq(c, a, b), _point_segment_sq(d, a, b))


def _polygon_sq(a, b, polygon):
    edges = tuple(zip(polygon, (*polygon[1:], polygon[0])))
    if any(all(_cross(c, d, p) >= 0 for c, d in edges) for p in (a, b)):
        return 0.
    return min(_segments_sq(a, b, c, d) for c, d in edges)


@lru_cache(maxsize=8192)
def disk_cells(a, b, radius):
    """Return contacted cells and strict overlap for a reference segment."""
    found = []
    r2 = (radius + EPS) ** 2
    inner = (radius - EPS) ** 2
    for x in range(floor((min(a[0], b[0]) - radius - EPS) / TILE),
                   floor((max(a[0], b[0]) + radius + EPS) / TILE) + 1):
        for y in range(floor((min(a[1], b[1]) - radius - EPS) / TILE),
                       floor((max(a[1], b[1]) + radius + EPS) / TILE) + 1):
            start = a[0] - x * TILE, a[1] - y * TILE
            end = b[0] - x * TILE, b[1] - y * TILE
            d2 = _polygon_sq(start, end, RECT)
            if d2 <= r2:
                found.append((x, y, d2 < inner))
    return tuple(found)


def floor_events(a, b, radius, previous_lowest_center):
    """Crossings of finite one-way tops, including their exposed corners."""
    if b[1] >= a[1]:
        return
    for x, y, _ in disk_cells(a, b, radius):
        top = (y + 1) * TILE
        if previous_lowest_center < top or b[1] - radius >= top - EPS:
            continue
        start = max(0., (a[1] - top - radius) / (a[1] - b[1]))
        stop = min(1., (a[1] - top) / (a[1] - b[1]))
        if start >= stop:
            continue
        p, q = lerp(a, b, start), lerp(a, b, stop)
        c, d = (x * TILE, top), ((x + 1) * TILE, top)
        if _segments_sq(p, q, c, d) < (radius - EPS) ** 2:
            yield x, y


@dataclass(frozen=True)
class Sweep:
    strict: tuple
    contact: tuple
    floors: tuple
    segments: tuple


def make_sweep(segments):
    strict, contact, floors = set(), set(), set()
    for a, b, radius, floor_ref in segments:
        for x, y, penetrating in disk_cells(a, b, radius):
            (strict if penetrating else contact).add((x, y))
        if floor_ref is not None:
            floors.update(floor_events(a, b, radius, floor_ref))
    return Sweep(tuple(sorted(strict)), tuple(sorted(contact - strict)), tuple(sorted(floors)), tuple(segments))


@dataclass(frozen=True)
class Check:
    reason: str | None = None
    hazards: frozenset = frozenset()
    head: tuple | None = None
    hips: tuple | None = None


def check_sweep(geometry, origin, sweep, water=-1):
    sx, sy = origin
    hazards = set()
    slopes = []
    for x, y in sweep.strict:
        xx, yy = sx + x, sy + y
        mask = geometry.at(xx, yy)
        if not mask & (Feature.OPEN.value | Feature.SOLID.value | Feature.SLOPE.value):
            return Check("unknown_or_outside_tile")
        if mask & Feature.SOLID:
            return Check("solid_penetration")
        if mask & Feature.SLOPE:
            slope = geometry.slopes[geometry.index(xx, yy)]
            if slope is None:
                return Check("unresolved_slope")
            slopes.append((x, y, slope))
        if water != -1 and yy <= water:
            return Check("water_model_missing")
    for x, y, orientation in slopes:
        for a, b, radius, _ in sweep.segments:
            if not any((xx, yy) == (x, y) for xx, yy, _ in disk_cells(a, b, radius)):
                continue
            local_a, local_b = [(p[0] - x * TILE, p[1] - y * TILE) for p in (a, b)]
            if _polygon_sq(local_a, local_b, TRIANGLES[orientation]) < (radius - EPS) ** 2:
                return Check("slope_penetration")
    for x, y in sweep.floors:
        raw = geometry.raw(sx + x, sy + y)
        if raw and raw[0] == FLOOR:
            return Check("one_way_interception")
    if geometry.hazard_cells:
        for x, y in (*sweep.strict, *sweep.contact):
            for dy in (0, 1, 2):
                cell = sx + x, sy + y - dy
                if cell in geometry.hazard_cells:
                    hazards.add(cell)
    return Check(hazards=frozenset(hazards))


def body_segments(a, b, profile, *, floors=True):
    lowest = min(a.head[1], a.hips[1]) if floors and not a.pass_floors else None
    return ((a.head, b.head, profile.chunk0_rad, lowest),
            (a.hips, b.hips, profile.chunk1_rad, lowest))


def supported(geometry, origin, position, radius):
    x, y = position
    row = round((y - radius) / TILE)
    raw = geometry.raw(origin[0] + floor(x / TILE), origin[1] + row - 1)
    return abs(y - radius - row * TILE) <= EPS and raw and raw[0] in (SOLID, FLOOR)


@lru_cache(maxsize=1024)
def prefix_sweep(trajectory, prefix, profile):
    previous = trajectory.frames[prefix.tick - 1]
    current = trajectory.frames[prefix.tick]
    last = type(previous)(lerp(previous.head, current.head, prefix.fraction),
                          lerp(previous.hips, current.hips, prefix.fraction), current.v_head, current.v_hips)
    path = (trajectory.pre_launch, *trajectory.frames[:prefix.tick], last)
    return make_sweep(tuple(segment for a, b in zip(path, path[1:])
                            for segment in body_segments(a, b, profile))), last


def validate_prefix(geometry, origin, trajectory, prefix, profile, water=-1):
    if prefix.trajectory != trajectory.id or not 1 <= prefix.tick < len(trajectory.frames) or not 0 < prefix.fraction <= 1:
        return Check("invalid_prefix")
    start = trajectory.pre_launch
    if start.v_head != (0, 0) or start.v_hips != (0, 0):
        return Check("unsupported_start_velocity")
    if not supported(geometry, origin, start.hips, profile.chunk1_rad):
        return Check("start_support_missing")
    if trajectory.pose == "crawl" and not supported(geometry, origin, start.head, profile.chunk0_rad):
        return Check("start_support_missing")
    sweep, last = prefix_sweep(trajectory, prefix, profile)
    landing = (floor(last.hips[0] / TILE), round((last.hips[1] - profile.chunk1_rad) / TILE))
    if landing != prefix.offset or trajectory.frames[prefix.tick - 1].hips[1] <= last.hips[1]:
        return Check("invalid_prefix")
    if not supported(geometry, origin, last.hips, profile.chunk1_rad):
        return Check("end_support_missing")
    before = trajectory.frames[prefix.tick - 1]
    if before.pass_floors or min(before.head[1], before.hips[1]) < landing[1] * TILE:
        raw = geometry.raw(origin[0] + landing[0], origin[1] + landing[1] - 1)
        if raw[0] == FLOOR:
            return Check("one_way_not_caught")
    impact = (before.hips[1] - trajectory.frames[prefix.tick].hips[1])
    if impact > profile.fall_stun_speed:
        return Check("landing_impact_out_of_model")
    checked = check_sweep(geometry, origin, sweep, water)
    if checked.reason:
        return checked
    return Check(hazards=checked.hazards, head=last.head, hips=last.hips)

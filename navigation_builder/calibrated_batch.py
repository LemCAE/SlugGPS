"""Optional calibrated motion batch analysis with multiprocessing and resumable SQLite cache."""

from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import closing
from dataclasses import asdict, dataclass
from hashlib import sha256
import heapq
import json
from math import ceil, floor
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import NamedTemporaryFile
from time import perf_counter

from research.movement.profiles import PROFILES
from research.movement.sim import FreeSpaceEnv, simulate_action
from server.app.room_geometry import FLOOR, SOLID

from .collision import (
    COLLISION_VERSION,
    EPS,
    body_segments,
    check_sweep,
    lerp,
    make_sweep,
    supported,
)
from .compiler import DATABASE_VERSION, STATUSES
from .dataset import Dataset, Room, VERSION, content_hash, json_bytes, write_json
from .envelope import ENVELOPE_VERSION, TILE, Prefix
from .geometry import GEOMETRY_VERSION, Feature, environment, extract
from .graph import (
    GRAPH_VERSION,
    PORTAL,
    Edge,
    RoomGraph,
    State,
    _stationary,
)
from .motion import (
    CORRIDOR,
    CRAWL,
    HANG,
    LOCAL_RULES,
    POLE,
    STAND,
    STANDARD,
    Control,
    Frame,
    Resources,
    Trajectory,
    motion_library,
)
from .portals import classify_portals
from .reachability import (
    ENVIRONMENT_SCOPE,
    SOLVER_VERSION,
    Isolation,
    environment_case,
    exits_for,
)

CALIBRATED_BATCH_VERSION = 1
START_OFFSETS_WORLD = (-3, 0, 3)
WIDE_MARGIN_WORLD = TILE / 2  # 10.0 world units = 0.5 tiles (matches calibration.py)
DEFAULT_ACTIONS_PATH = Path("runtime/navigation-builder/calibration/actions.json")
PROFILE_ID = "white"

CATEGORY_LABELS = {
    "model_candidate_with_margin": "有余量的模型候选",
    "conditional_candidate": "有条件候选",
    "critical_candidate": "临界",
    "unknown": "未知",
    "evidenced_blocked": "有证据的阻断",
}


@dataclass(frozen=True)
class VariantSpec:
    offset_world: int
    throw_ticks: tuple[int, ...]
    trajectory: Trajectory
    is_nominal: bool


@dataclass(frozen=True)
class ActionFamily:
    id: str
    action_kind: str
    pose: str
    facing: int
    throwables: tuple[str, ...]
    resources: Resources
    throw_window: tuple[tuple[int, ...], ...]
    launch_window_world: tuple[int, ...]
    environment: str
    profile_id: str
    calibration_sources: tuple[str, ...]
    variants: tuple[VariantSpec, ...]


@dataclass(frozen=True)
class CalibratedCatalog:
    actions_sha256: str
    capture_count: int
    total_effective_ticks: int
    extracted_action_count: int
    transition_count: int
    families: tuple[ActionFamily, ...]
    excluded_anomalies: tuple[dict, ...]
    capture_notes: dict
    catalog_sha256: str


@dataclass(frozen=True)
class PrecomputedPrefix:
    family: ActionFamily
    variant_index: int
    variant: VariantSpec
    prefix: Prefix
    sweep: object
    last: Frame
    before_frame: Frame
    impact_speed: float
    contact_chunk: str = "hips"


# Per-worker state populated by _init_worker (or lazily in serial mode).
_WORKER_STATE = {}


def _git_revision():
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return out or None
    except (OSError, subprocess.SubprocessError):
        return None


def _source_hash():
    from research.movement import profiles, sim

    package = Path(__file__).resolve().parent
    paths = [
        package / f"{name}.py"
        for name in (
            "calibrated_batch",
            "calibration",
            "compiler",
            "collision",
            "dataset",
            "geometry",
            "envelope",
            "motion",
            "graph",
            "portals",
            "reachability",
        )
    ]
    paths.extend(Path(module.__file__) for module in (profiles, sim))
    return content_hash({path.name: sha256(path.read_bytes()).hexdigest() for path in paths})


def _simulate_trajectory(template_id, profile, action_kind, direction, *, input_x, hold_jump=True, throw_ticks=(), resources=Resources()):
    sim = simulate_action(
        template_id=template_id,
        profile=profile,
        env=FreeSpaceEnv(),
        action_kind=action_kind,
        facing=direction,
        hold_x=input_x,
        hold_jump=hold_jump,
        max_ticks=48,
        throw_ticks=throw_ticks,
    )
    start = sim["initial_state"]
    pre = Frame(
        start["pre_impulse_p0"],
        start["pre_impulse_p1"],
        start["pre_impulse_v0"],
        start["pre_impulse_v1"],
    )
    frames = tuple(
        Frame(f["p0"], f["p1"], f["v0"], f["v1"], f["go_through_floors"])
        for f in sim["frames"]
    )
    controls = tuple(
        Control(c["x"], c["y"], c["jmp"], c["throw_count"])
        for c in sim["control_sequence"]
    )
    pose = CRAWL if action_kind in ("crouch_jump", "pounce") else STAND
    prep = "stationary_crouch_charge" if action_kind == "pounce" else "stationary_supported"
    return Trajectory(
        template_id,
        pose,
        direction,
        prep,
        pre,
        frames,
        controls,
        resources,
    )


def _shift_frame(frame, offset_x):
    if not offset_x:
        return frame
    return Frame(
        (frame.head[0] + offset_x, frame.head[1]),
        (frame.hips[0] + offset_x, frame.hips[1]),
        frame.v_head,
        frame.v_hips,
        frame.pass_floors,
    )


def _shift_trajectory(trajectory, offset_x, suffix):
    if not offset_x:
        return trajectory
    return Trajectory(
        f"{trajectory.id}_off{suffix}",
        trajectory.pose,
        trajectory.facing,
        trajectory.preparation,
        _shift_frame(trajectory.pre_launch, offset_x),
        tuple(_shift_frame(f, offset_x) for f in trajectory.frames),
        trajectory.controls,
        trajectory.resources,
        trajectory.environment,
        trajectory.termination,
    )


def load_calibrated_actions(actions_path):
    """Parse derived actions.json into calibrated action families without fabricating unrecorded physics."""
    actions_path = Path(actions_path)
    raw_bytes = actions_path.read_bytes()
    actions_sha256 = sha256(raw_bytes).hexdigest()
    observations = json.loads(raw_bytes.decode("utf-8"))
    if observations.get("schema") != 1:
        raise ValueError("Unsupported movement observation schema")

    captures = observations["captures"]
    total_ticks = sum(c["ticks"] for c in captures)
    total_actions = sum(len(c["actions"]) for c in captures)
    total_transitions = sum(len(c["transitions"]) for c in captures)

    formal_throws = defaultdict(list)
    excluded_anomalies = []
    local_sources = defaultdict(list)
    for capture in captures:
        cid = capture["capture"]
        for act in capture["actions"]:
            kind = act["kind"]
            if act.get("timing_anomaly"):
                excluded_anomalies.append({
                    "capture": cid,
                    "room": act["room"],
                    "kind": kind,
                    "direction": act["direction"],
                    "throws": act["throws"],
                    "reason": "operator_reported_timing_anomaly_only_for_timing_reference",
                })
                continue
            local_sources[kind].append(f"{cid}:{act['room']}:{act['start_tick']}..{act['end_tick']}")
            if kind == "throw_pounce" and act.get("throws"):
                types = tuple(t["type"] for t in act["throws"])
                ticks = tuple(int(t["ticks_after_launch"]) for t in act["throws"])
                formal_throws[types].append((cid, act["room"], act["direction"], ticks))

    profile = PROFILES[PROFILE_ID]
    families = []

    def add_unarmed(family_id, action_kind, pose, direction, *, input_x, hold_jump=True, sources=()):
        base = _simulate_trajectory(
            family_id, profile, action_kind, direction, input_x=input_x, hold_jump=hold_jump
        )
        variants = tuple(
            VariantSpec(
                offset_world=offset,
                throw_ticks=(),
                trajectory=_shift_trajectory(base, offset, f"{offset:+d}"),
                is_nominal=(offset == 0),
            )
            for offset in START_OFFSETS_WORLD
        )
        families.append(
            ActionFamily(
                id=family_id,
                action_kind=action_kind,
                pose=pose,
                facing=direction,
                throwables=(),
                resources=Resources(),
                throw_window=(),
                launch_window_world=START_OFFSETS_WORLD,
                environment=STANDARD,
                profile_id=PROFILE_ID,
                calibration_sources=tuple(sources),
                variants=variants,
            )
        )

    jump_sources = tuple(local_sources.get("ordinary_jump", ()))
    pounce_sources = tuple(local_sources.get("pounce", ()))
    add_unarmed("stand_tap", "stand_jump", STAND, 0, input_x=0, hold_jump=False, sources=jump_sources)
    add_unarmed("stand_hold", "stand_jump", STAND, 0, input_x=0, hold_jump=True, sources=jump_sources)
    for direction, suffix in ((-1, "left"), (1, "right")):
        add_unarmed(f"stand_jump_{suffix}", "stand_jump", STAND, direction, input_x=direction, sources=jump_sources)
        add_unarmed(f"crouch_jump_{suffix}", "crouch_jump", CRAWL, direction, input_x=direction)
        add_unarmed(f"pounce_{suffix}", "pounce", CRAWL, direction, input_x=direction, sources=pounce_sources)

    # Formal throw_pounce families derived from SU_B07 non-anomalous captures.
    throw_specs = (
        ("throw_pounce_single_spear", ("Spear",), (4,), ((3,), (4,), (5,))),
        ("throw_pounce_spear_then_rock", ("Spear", "Rock"), (4, 9), ((3, 8), (4, 9), (5, 10))),
        ("throw_pounce_double_rock", ("Rock", "Rock"), (4, 10), ((3, 9), (4, 10), (5, 11))),
    )
    for base_id, item_types, nominal_ticks, schedule_window in throw_specs:
        obs_list = formal_throws.get(item_types, ())
        if not obs_list:
            continue
        obs_schedules = tuple(sorted({item[3] for item in obs_list}))
        sources = tuple(f"{cid}:{room}:{direction}:{ticks}" for cid, room, direction, ticks in obs_list)
        count = len(item_types)
        resources = Resources(count, count, count)
        for direction, suffix in ((-1, "left"), (1, "right")):
            by_schedule = {}
            for schedule in schedule_window:
                by_schedule[schedule] = _simulate_trajectory(
                    f"{base_id}_{suffix}_t{'_'.join(map(str, schedule))}",
                    profile,
                    "pounce",
                    direction,
                    input_x=direction,
                    throw_ticks=schedule,
                    resources=resources,
                )
            variants = []
            for schedule in schedule_window:
                traj = by_schedule[schedule]
                for offset in START_OFFSETS_WORLD:
                    variants.append(
                        VariantSpec(
                            offset_world=offset,
                            throw_ticks=schedule,
                            trajectory=_shift_trajectory(traj, offset, f"{offset:+d}"),
                            is_nominal=(offset == 0 and schedule == nominal_ticks),
                        )
                    )
            families.append(
                ActionFamily(
                    id=f"{base_id}_{suffix}",
                    action_kind="throw_pounce",
                    pose=CRAWL,
                    facing=direction,
                    throwables=item_types,
                    resources=resources,
                    throw_window=obs_schedules,
                    launch_window_world=START_OFFSETS_WORLD,
                    environment=STANDARD,
                    profile_id=PROFILE_ID,
                    calibration_sources=sources,
                    variants=tuple(variants),
                )
            )

    # Preserve non-upgraded calibration notes separately from model statuses.
    capture_notes = {
        "su_a02_observed_traversal": {
            "capture": "024742",
            "room": "white/SU/SU_A02",
            "from_slot": 1,
            "to_slot": 0,
            "in_room_ticks": [722, 1011],
            "note": "Observed in-game traversal preserved alongside offline model UNKNOWN status; not hardcoded.",
        },
        "su_b07_throw_pounce_contact": {
            "formal_samples": 5,
            "first_descending_contact_passed": 4,
            "full_landing_replay_differs": 5,
            "note": "Descending contact is not settled stance or chainable next action.",
        },
        "excluded_timing_anomalies": excluded_anomalies,
    }
    family_summary = [
        {
            "id": f.id,
            "action_kind": f.action_kind,
            "pose": f.pose,
            "facing": f.facing,
            "throwables": f.throwables,
            "resources": asdict(f.resources),
            "throw_window": f.throw_window,
            "launch_window_world": f.launch_window_world,
            "variant_count": len(f.variants),
        }
        for f in families
    ]
    catalog_sha256 = content_hash({"actions_sha256": actions_sha256, "families": family_summary})
    return CalibratedCatalog(
        actions_sha256=actions_sha256,
        capture_count=len(captures),
        total_effective_ticks=total_ticks,
        extracted_action_count=total_actions,
        transition_count=total_transitions,
        families=tuple(families),
        excluded_anomalies=tuple(excluded_anomalies),
        capture_notes=capture_notes,
        catalog_sha256=catalog_sha256,
    )


class PrecomputedIndex:
    """Room-independent precomputed envelopes and continuous swept-disk masks."""

    def __init__(self, catalog):
        self.catalog = catalog
        self.profile = PROFILES[PROFILE_ID]
        # (pose, facing_key) -> list[(offset, family, nominal_pre, variants_by_offset)]
        self.family_candidates = defaultdict(list)
        # (family.id, offset_dx_dy, variant_index) -> list[PrecomputedPrefix]
        self.variant_prefixes = defaultdict(list)
        self._build()

    def _build(self):
        r0 = self.profile.chunk0_rad
        r1 = self.profile.chunk1_rad
        for family in self.catalog.families:
            pose_facing_key = (family.pose, 0 if family.pose == STAND else family.facing)
            offsets_seen = set()
            for v_idx, variant in enumerate(family.variants):
                traj = variant.trajectory
                frames = traj.frames
                for tick, (previous, current) in enumerate(zip(frames, frames[1:]), 1):
                    row_hits = {}
                    for chunk, a, b, rad in (
                        ("hips", previous.hips, current.hips, r1),
                        ("head", previous.head, current.head, r0),
                    ):
                        if b[1] >= a[1]:
                            continue
                        y0, y1 = a[1] - rad, b[1] - rad
                        for row in range(ceil(y1 / TILE), ceil(y0 / TILE)):
                            if a[1] < row * TILE + rad:
                                continue
                            fraction = (row * TILE - y0) / (y1 - y0)
                            if not 0 < fraction <= 1:
                                continue
                            prev_hit = row_hits.get(row)
                            if prev_hit is None or fraction < prev_hit[0]:
                                row_hits[row] = (fraction, chunk)
                    for row, (fraction, chunk) in row_hits.items():
                        last = Frame(
                            lerp(previous.head, current.head, fraction),
                            lerp(previous.hips, current.hips, fraction),
                            current.v_head,
                            current.v_hips,
                        )
                        offset = (floor(last.hips[0] / TILE), row)
                        prefix = Prefix(traj.id, tick, fraction, offset)
                        path = (traj.pre_launch, *frames[:tick], last)
                        sweep = make_sweep(
                            tuple(
                                segment
                                for a, b in zip(path, path[1:])
                                for segment in body_segments(a, b, self.profile)
                            )
                        )
                        impact = max(previous.head[1] - current.head[1], previous.hips[1] - current.hips[1])
                        item = PrecomputedPrefix(
                            family=family,
                            variant_index=v_idx,
                            variant=variant,
                            prefix=prefix,
                            sweep=sweep,
                            last=last,
                            before_frame=previous,
                            impact_speed=impact,
                            contact_chunk=chunk,
                        )
                        self.variant_prefixes[family.id, offset, v_idx].append(item)
                        offsets_seen.add(offset)
            for offset in sorted(offsets_seen):
                self.family_candidates[pose_facing_key].append((offset, family))
        self.family_candidates = {k: tuple(v) for k, v in self.family_candidates.items()}


def _horizontal_support_margin(geometry, origin, position, radius):
    """Compute minimum horizontal distance to any exposed drop-off edge of the supporting span."""
    x_world = origin[0] * TILE + position[0]
    cx = floor(x_world / TILE)
    cy = round((position[1] - radius) / TILE) + origin[1]
    raw_center = geometry.raw(cx, cy - 1)
    if not raw_center or raw_center[0] not in (SOLID, FLOOR):
        return None
    lx = cx
    while lx > 0:
        left_below = geometry.raw(lx - 1, cy - 1)
        if not left_below or left_below[0] not in (SOLID, FLOOR):
            break
        if geometry.at(lx - 1, cy) & Feature.SOLID.value:
            break
        lx -= 1
    rx = cx
    while rx + 1 < geometry.width:
        right_below = geometry.raw(rx + 1, cy - 1)
        if not right_below or right_below[0] not in (SOLID, FLOOR):
            break
        if geometry.at(rx + 1, cy) & Feature.SOLID.value:
            break
        rx += 1
    margins = []
    if not (lx > 0 and (geometry.at(lx - 1, cy) & Feature.SOLID.value)):
        margins.append(x_world - lx * TILE)
    if not (rx + 1 < geometry.width and (geometry.at(rx + 1, cy) & Feature.SOLID.value)):
        margins.append((rx + 1) * TILE - x_world)
    if not margins:
        return TILE  # Bounded by walls on both sides; wall clearance already checked by sweep.
    return min(margins)


def _check_precomputed_prefix(geometry, origin, item, profile, water=-1):
    """Validate start support, precomputed continuous sweep, landing support, impact, and settling."""
    traj = item.variant.trajectory
    start = traj.pre_launch
    if start.v_head != (0, 0) or start.v_hips != (0, 0):
        return None, "unsupported_start_velocity", None
    if not supported(geometry, origin, start.hips, profile.chunk1_rad):
        return None, "start_support_missing", None
    if traj.pose == CRAWL and not supported(geometry, origin, start.head, profile.chunk0_rad):
        return None, "start_support_missing", None
    last = item.last
    if item.contact_chunk == "head":
        contact_pos, contact_rad = last.head, profile.chunk0_rad
        if item.before_frame.head[1] <= last.head[1]:
            return None, "invalid_prefix", None
    else:
        contact_pos, contact_rad = last.hips, profile.chunk1_rad
        if item.before_frame.hips[1] <= last.hips[1]:
            return None, "invalid_prefix", None
    contact_tile = (floor(contact_pos[0] / TILE), round((contact_pos[1] - contact_rad) / TILE))
    if contact_tile[1] != item.prefix.offset[1]:
        return None, "invalid_prefix", None
    if not supported(geometry, origin, contact_pos, contact_rad):
        return None, "end_support_missing", None
    before = item.before_frame
    if before.pass_floors or min(before.head[1], before.hips[1]) < contact_tile[1] * TILE:
        raw = geometry.raw(origin[0] + contact_tile[0], origin[1] + contact_tile[1] - 1)
        if raw and raw[0] == FLOOR:
            return None, "one_way_not_caught", None
    if item.impact_speed > profile.fall_stun_speed:
        return None, "landing_impact_out_of_model", None
    checked = check_sweep(geometry, origin, item.sweep, water)
    if checked.reason:
        return None, checked.reason, None
    start_m = _horizontal_support_margin(geometry, origin, start.hips, profile.chunk1_rad)
    if traj.pose == CRAWL:
        head_m = _horizontal_support_margin(geometry, origin, start.head, profile.chunk0_rad)
        if head_m is not None:
            start_m = head_m if start_m is None else min(start_m, head_m)
    land_m = _horizontal_support_margin(geometry, origin, contact_pos, contact_rad)
    if start_m is None or land_m is None:
        return None, "support_margin_unavailable", None
    return (last, checked.hazards), None, min(start_m, land_m)


@dataclass(frozen=True)
class CalibratedEdge:
    source: State
    target: State
    action: str
    hazards: frozenset = frozenset()
    resources: Resources = Resources()
    prefix: Prefix | None = None
    throwables: tuple[str, ...] = ()
    throw_window: tuple[tuple[int, ...], ...] = ()
    margin_status: str = "LOCAL_GEOMETRY_RULE"  # LOCAL_GEOMETRY_RULE | ROBUST_CANDIDATE | CRITICAL
    accepted_variants: int = 1
    total_variants: int = 1
    min_margin_world: float | None = None


class CalibratedRoomGraph(RoomGraph):
    """RoomGraph extended with calibrated action families, precomputed sweeps, and margin checks."""

    def __init__(self, geometry, index, *, water=-1):
        self.index = index
        super().__init__(geometry, water=water, profile_id=PROFILE_ID, throws=True, ballistic=True)

    def _ground_edges(self, state):
        for edge in super()._ground_edges(state):
            yield CalibratedEdge(
                edge.source,
                edge.target,
                edge.action,
                edge.hazards,
                edge.resources,
                edge.prefix,
            )

    def _local(self, source, target, action, frames=None):
        for edge in super()._local(source, target, action, frames):
            yield CalibratedEdge(
                edge.source,
                edge.target,
                edge.action,
                edge.hazards,
                edge.resources,
                edge.prefix,
            )

    def _prepare_portals(self):
        super()._prepare_portals()
        # Wrap portal edges in CalibratedEdge for uniform metadata.
        for portal, edges in list(self._mouths.items()):
            self._mouths[portal] = [
                CalibratedEdge(e.source, e.target, e.action, e.hazards, e.resources, e.prefix)
                for e in edges
            ]
        for ground, edges in list(self._attachments.items()):
            self._attachments[ground] = [
                CalibratedEdge(e.source, e.target, e.action, e.hazards, e.resources, e.prefix)
                for e in edges
            ]

    def _outgoing(self, state):
        if state.pose == PORTAL:
            yield from self._mouths.get(state, ())
            if end := self._pipes.get(state.cell):
                target = State(*end, PORTAL)
                if self._mouths.get(state) and self._mouths.get(target):
                    yield CalibratedEdge(state, target, "shortcut_transit")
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
                target = State(
                    x + (delta if state.pose == HANG else 0),
                    y + (delta if state.pose == POLE else 0),
                    state.pose,
                )
                yield from self._local(state, target, "hang_move" if state.pose == HANG else "climb_pole")
            yield from self._local(state, State(x, y - 1, STAND), "release_beam_to_floor")
        elif state.pose == CORRIDOR:
            if state.facing == 1:
                yield from self._local(state, State(x, y, STAND), "leave_corridor")
            for delta in (-1, 1):
                yield from self._local(state, State(x, y + delta, CORRIDOR, state.facing), "corridor_step")

    def _flight_edges(self, state):
        x, y = state.cell
        best_by_key = {}
        for (dx, dy), family in self.index.family_candidates.get((state.pose, state.facing), ()):
            target = State(x + dx, y + dy, state.pose, state.facing)
            if target == state or not self.valid(target):
                continue
            rest = self.frame(target, state.cell)
            if not supported(self.geometry, state.cell, rest.hips, self.profile.chunk1_rad):
                continue
            total_variants = len(family.variants)
            accepted = 0
            min_margin = None
            chosen = None
            chosen_hazards = None
            first_reason = None
            for v_idx in range(total_variants):
                candidates = self.index.variant_prefixes.get((family.id, (dx, dy), v_idx), ())
                if not candidates:
                    if first_reason is None:
                        first_reason = "no_offset_landing"
                    continue
                variant_ok = False
                for item in candidates:
                    ok_data, reason, margin = _check_precomputed_prefix(
                        self.geometry, state.cell, item, self.profile, self.water
                    )
                    if ok_data is None:
                        if first_reason is None:
                            first_reason = reason
                        continue
                    last, sweep_hazards = ok_data
                    landing = _stationary(last.head, last.hips)
                    if any(
                        sum((a - b) ** 2 for a, b in zip(p, q)) > 12 ** 2
                        for p, q in ((landing.head, rest.head), (landing.hips, rest.hips))
                    ):
                        if first_reason is None:
                            first_reason = "settling_out_of_model"
                        continue
                    settled = self._check(
                        target.cell,
                        tuple(
                            _stationary(
                                tuple(v - off * TILE for v, off in zip(frame.head, (dx, dy))),
                                tuple(v - off * TILE for v, off in zip(frame.hips, (dx, dy))),
                            )
                            for frame in (landing, rest)
                        ),
                    )
                    if settled.reason:
                        if first_reason is None:
                            first_reason = settled.reason
                        continue
                    hazards = sweep_hazards | settled.hazards
                    variant_ok = True
                    if chosen is None or (item.variant.is_nominal and not chosen.variant.is_nominal):
                        chosen = item
                        chosen_hazards = hazards
                    min_margin = margin if min_margin is None else min(min_margin, margin)
                    break
                if variant_ok:
                    accepted += 1
            if not accepted:
                if first_reason:
                    self.diagnostics[first_reason] += 1
                continue
            robust = accepted == total_variants and min_margin is not None and min_margin >= WIDE_MARGIN_WORLD
            margin_status = "ROBUST_CANDIDATE" if robust else "CRITICAL"
            key = (target, family.resources, bool(chosen_hazards))
            candidate_edge = CalibratedEdge(
                source=state,
                target=target,
                action=family.id,
                hazards=chosen_hazards,
                resources=family.resources,
                prefix=chosen.prefix,
                throwables=family.throwables,
                throw_window=family.throw_window,
                margin_status=margin_status,
                accepted_variants=accepted,
                total_variants=total_variants,
                min_margin_world=round(min_margin, 3),
            )
            prev = best_by_key.get(key)
            # Prefer robust over critical, and higher accepted count / margin.
            if prev is None or (
                (candidate_edge.margin_status == "ROBUST_CANDIDATE", candidate_edge.accepted_variants, candidate_edge.min_margin_world or 0.0)
                > (prev.margin_status == "ROBUST_CANDIDATE", prev.accepted_variants, prev.min_margin_world or 0.0)
            ):
                best_by_key[key] = candidate_edge
        yield from best_by_key.values()


def _dijkstra_search(graph, starts, budget, *, allow_hazard=False, goals=None):
    """Lowest-criticality, lowest-resource-use, shortest-step directed search."""
    remaining_goals = set(goals) if goals is not None else None
    best_cost = {(state, budget): (0, 0, 0) for state in starts}
    parents = {(state, budget): None for state in starts}
    heap = [(0, 0, 0, idx, state, budget) for idx, state in enumerate(starts)]
    heapq.heapify(heap)
    seq = len(heap)
    found_goals = {}
    while heap:
        crit, used, steps, _, state, remaining = heapq.heappop(heap)
        visit = (state, remaining)
        if (crit, used, steps) > best_cost.get(visit, (999999, 999999, 999999)):
            continue
        if remaining_goals is not None and state in remaining_goals and state not in found_goals:
            found_goals[state] = visit
            if len(found_goals) == len(remaining_goals):
                break
        for edge in graph.edges(state):
            if remaining < edge.resources.required or (edge.hazards and not allow_hazard):
                continue
            next_visit = (edge.target, remaining - edge.resources.consumed)
            next_cost = (
                crit + (1 if edge.margin_status == "CRITICAL" else 0),
                used + edge.resources.consumed,
                steps + 1,
            )
            if next_cost < best_cost.get(next_visit, (999999, 999999, 999999)):
                best_cost[next_visit] = next_cost
                parents[next_visit] = (visit, edge)
                heapq.heappush(heap, (*next_cost, seq, edge.target, next_visit[1]))
                seq += 1
    out = {}
    for goal, target_visit in found_goals.items():
        path = []
        cur = target_visit
        while parents[cur] is not None:
            cur, edge = parents[cur]
            path.append(edge)
        out[goal] = path[::-1]
    return out


def _edge_payload(edge):
    return {
        "source": asdict(edge.source),
        "target": asdict(edge.target),
        "action": edge.action,
        "hazards": sorted(edge.hazards),
        "resources": asdict(edge.resources),
        "prefix": asdict(edge.prefix) if edge.prefix is not None else None,
        "throwables": list(edge.throwables),
        "throw_window": [list(w) for w in edge.throw_window],
        "margin_status": edge.margin_status,
        "accepted_variants": edge.accepted_variants,
        "total_variants": edge.total_variants,
        "min_margin_world": edge.min_margin_world,
    }


def _summarize_path(path, prerequisites):
    used = needed = 0
    throw_steps = []
    critical_edges = []
    min_margin = None
    for idx, edge in enumerate(path):
        needed = max(needed, used + edge.resources.required)
        used += edge.resources.consumed
        if edge.throwables:
            throw_steps.append({
                "step": idx,
                "action": edge.action,
                "throwables": list(edge.throwables),
                "throw_window": [list(w) for w in edge.throw_window],
            })
        if edge.margin_status == "CRITICAL":
            critical_edges.append({
                "step": idx,
                "action": edge.action,
                "accepted_variants": edge.accepted_variants,
                "total_variants": edge.total_variants,
                "min_margin_world": edge.min_margin_world,
            })
        if edge.min_margin_world is not None:
            min_margin = edge.min_margin_world if min_margin is None else min(min_margin, edge.min_margin_world)
    hazards = sorted({cell for edge in path for cell in edge.hazards})
    conditions = {}
    if needed:
        conditions["initial_throwables"] = needed
        conditions["throwable_sequences"] = throw_steps
    if hazards:
        conditions["accept_wormgrass_exposure"] = hazards
    if prerequisites:
        conditions["assume_standard_environment"] = list(prerequisites)
    status = "CONDITIONAL" if conditions else "REACHABLE"
    margin_status = "CRITICAL" if critical_edges else "ROBUST_CANDIDATE"
    if status == "REACHABLE":
        classification = "critical_candidate" if critical_edges else "model_candidate_with_margin"
    else:
        classification = "conditional_candidate"
    return {
        "status": status,
        "classification": classification,
        "classification_zh": CATEGORY_LABELS[classification],
        "margin_status": margin_status,
        "critical_edges": critical_edges,
        "min_margin_world": min_margin,
        "conditions": conditions,
        "throwables_consumed": used,
        "evidence": "calibrated_offline_model_witness",
        "path": [_edge_payload(edge) for edge in path],
    }


def _missing_gap_detail(reason):
    return {
        "portal_approach_out_of_model": "Missing horizontal near-lip/turnaround or vertical portal approach state",
        "nonstandard_environment": "Nonstandard gravity or waterflux environment not covered by white standard model",
        "water_model_missing": "Submerged/water physics model not covered in standard dry batch",
        "unresolved_environment_or_motion": "Room template/effects unresolved or missing motion state (e.g. slope/ledge drop/midair pole grab)",
        "no_model_witness": "Portals attached but no supported path found within modeled walk/pole/jump/throw-pounce templates",
        "exit_mapping_unresolved": "World exit link slot or entrance mouth mapping unresolved",
        "shared_portal_identity_unresolved": "Multiple exported slots share the same entrance mouth",
    }.get(reason, reason)


class CalibratedRoomSolver:
    """Solve all exported directed exit pairs, separating no-throw baseline and throw-budget routes."""

    def __init__(self, geometry, water, index, *, allow_hazard=False):
        self.graph = CalibratedRoomGraph(geometry, index, water=water)
        self.isolation = Isolation(geometry)
        self.allow_hazard = allow_hazard

    def solve(self, exits, case):
        water, nonstandard, prerequisites = case
        active = [ex for ex in exits if ex.status == "exported"]
        distinct_mouths = Counter(ex.portal for ex in active if ex.portal)
        portal_targets = {ex.portal for ex in active if distinct_mouths[ex.portal] == 1}
        usable = {p for p in portal_targets if self.graph.has_portal_attachment(p)} if not nonstandard else set()

        # Run policy-independent baseline (0 throws) first, then conditional (up to 2 throws).
        paths_zero = {}
        paths_two = {}
        for a in active:
            start = a.portal
            others = usable - {start}
            if start in usable and others:
                paths_zero[start] = _dijkstra_search(self.graph, (start,), 0, allow_hazard=False, goals=others)
                paths_two[start] = _dijkstra_search(self.graph, (start,), 2, allow_hazard=False, goals=others)
                if self.allow_hazard:
                    missing0 = others - set(paths_zero[start])
                    if missing0:
                        paths_zero[start].update(_dijkstra_search(self.graph, (start,), 0, allow_hazard=True, goals=missing0))
                    missing2 = others - set(paths_two[start])
                    if missing2:
                        paths_two[start].update(_dijkstra_search(self.graph, (start,), 2, allow_hazard=True, goals=missing2))

        pairs = []
        for a in active:
            start = a.portal
            for b in active:
                if a.slot == b.slot:
                    continue
                end = b.portal
                base = {"from_slot": a.slot, "to_slot": b.slot}
                if start is None or end is None:
                    res = {
                        "status": "UNKNOWN",
                        "classification": "unknown",
                        "classification_zh": CATEGORY_LABELS["unknown"],
                        "reason": "exit_mapping_unresolved",
                        "missing_state": _missing_gap_detail("exit_mapping_unresolved"),
                        "no_throw": {"status": "UNKNOWN", "reason": "exit_mapping_unresolved"},
                        "with_throws": {"status": "UNKNOWN", "reason": "exit_mapping_unresolved"},
                    }
                elif start not in portal_targets or end not in portal_targets:
                    res = {
                        "status": "UNKNOWN",
                        "classification": "unknown",
                        "classification_zh": CATEGORY_LABELS["unknown"],
                        "reason": "shared_portal_identity_unresolved",
                        "missing_state": _missing_gap_detail("shared_portal_identity_unresolved"),
                        "no_throw": {"status": "UNKNOWN", "reason": "shared_portal_identity_unresolved"},
                        "with_throws": {"status": "UNKNOWN", "reason": "shared_portal_identity_unresolved"},
                    }
                else:
                    p0 = paths_zero.get(start, {}).get(end)
                    p2 = paths_two.get(start, {}).get(end)
                    if p0 is not None or p2 is not None:
                        s0 = _summarize_path(p0, prerequisites) if p0 is not None else None
                        s2 = _summarize_path(p2, prerequisites) if p2 is not None else None
                        # Prefer unconditional no-throw baseline if available; else conditional with-throws.
                        primary = s0 if s0 is not None else s2
                        res = {
                            **primary,
                            "no_throw": {
                                "status": s0["status"] if s0 else "UNKNOWN",
                                "classification": s0["classification"] if s0 else "unknown",
                                "margin_status": s0["margin_status"] if s0 else None,
                            },
                            "with_throws": {
                                "status": s2["status"] if s2 else "UNKNOWN",
                                "classification": s2["classification"] if s2 else "unknown",
                                "margin_status": s2["margin_status"] if s2 else None,
                                "initial_throwables": s2["conditions"].get("initial_throwables", 0) if s2 else 0,
                                "throwable_sequences": s2["conditions"].get("throwable_sequences", []) if s2 else [],
                            },
                        }
                    elif not nonstandard and (proof := self.isolation.evidence(start.cell, end.cell)):
                        res = {
                            "status": "BLOCKED",
                            "classification": "evidenced_blocked",
                            "classification_zh": CATEGORY_LABELS["evidenced_blocked"],
                            "proof": proof,
                            "no_throw": {"status": "BLOCKED", "proof": proof},
                            "with_throws": {"status": "BLOCKED", "proof": proof},
                        }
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
                        res = {
                            "status": "UNKNOWN",
                            "classification": "unknown",
                            "classification_zh": CATEGORY_LABELS["unknown"],
                            "reason": reason,
                            "missing_state": _missing_gap_detail(reason),
                            "no_throw": {"status": "UNKNOWN", "reason": reason},
                            "with_throws": {"status": "UNKNOWN", "reason": reason},
                        }
                pairs.append({**base, **res})
        return pairs


def _init_worker(dataset_dir, actions_path, allow_hazard):
    dataset = Dataset(dataset_dir)
    catalog = load_calibrated_actions(actions_path)
    index = PrecomputedIndex(catalog)
    _WORKER_STATE.clear()
    _WORKER_STATE["dataset"] = dataset
    _WORKER_STATE["catalog"] = catalog
    _WORKER_STATE["index"] = index
    _WORKER_STATE["allow_hazard"] = allow_hazard


def _process_terrain_task(task):
    digest, room_keys = task
    started = perf_counter()
    dataset = _WORKER_STATE["dataset"]
    index = _WORKER_STATE["index"]
    allow_hazard = _WORKER_STATE["allow_hazard"]

    terrain = dataset.terrain(digest)
    geometry = extract(terrain)
    exit_count = sum(pipe["kind"] == "exit" for pipe in terrain["shortcuts"])
    topology_pairs = len(room_keys) * exit_count * (exit_count - 1)

    solvers = {}
    results = {}
    room_rows = []
    pair_rows = []
    anomalies = {}
    reuse = Counter()
    motion_issues = Counter()
    capture_notes = index.catalog.capture_notes

    for key in room_keys:
        instance = dataset.rooms[key]
        room = Room(
            instance,
            terrain,
            dataset.manifest["room_assets"][instance["room_asset"]],
            dataset.manifest["settings"].get(instance["settings"]),
        )
        exits = exits_for(room)
        portal_audit = classify_portals(room, geometry, dataset.rooms)
        case = environment_case(room)
        water, nonstandard, unresolved = case
        identity = (case, tuple((ex.slot, ex.mouths) for ex in exits if ex.status == "exported"))
        if identity not in results:
            if len(identity[1]) < 2:
                pairs = []
                reuse["skipped_fewer_than_two_exported_slots"] += 1
            else:
                if water not in solvers:
                    solvers[water] = CalibratedRoomSolver(
                        geometry, water, index, allow_hazard=allow_hazard
                    )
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
        issues = {
            "geometry": sorted(geometry.anomalies),
            "environment": env_issues,
            "source": instance["issues"],
        }
        if any(issues.values()):
            anomalies[key] = issues

        room_capture = {}
        if key == "white/SU/SU_A02":
            room_capture = {"observed_portal_traversal": capture_notes["su_a02_observed_traversal"]}
        elif key == "white/SU/SU_B07":
            room_capture = {"observed_throw_pounce_contact": capture_notes["su_b07_throw_pounce_contact"]}

        details = {
            "portals": [asdict(ex) for ex in exits],
            "portal_counts": dict(portal_audit["counts"]),
            "player_internal_passages": portal_audit["player_internal_passages"],
            "issues": issues,
            "water_level_tile": water,
            "capture_evidence": room_capture,
        }
        room_rows.append((key, digest, json_bytes(details).decode("utf-8")))
        for pair in pairs:
            pair_rows.append(
                (key, pair["from_slot"], pair["to_slot"], pair["status"], json_bytes(pair).decode("utf-8"))
            )

    for solver in solvers.values():
        motion_issues.update(solver.graph.diagnostics)

    elapsed = perf_counter() - started
    return {
        "terrain": digest,
        "room_keys": room_keys,
        "elapsed_seconds": elapsed,
        "topology_pairs": topology_pairs,
        "geometry_anomalies": sorted(geometry.anomalies),
        "room_rows": room_rows,
        "pair_rows": pair_rows,
        "anomalies": anomalies,
        "reuse": dict(reuse),
        "motion_diagnostics": dict(motion_issues),
    }


BATCH_SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS completed_terrains (
    terrain TEXT PRIMARY KEY,
    elapsed_seconds REAL NOT NULL,
    instance_count INTEGER NOT NULL,
    details TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS rooms (
    room TEXT PRIMARY KEY,
    terrain TEXT NOT NULL,
    details TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS pairs (
    room TEXT NOT NULL REFERENCES rooms(room),
    src INTEGER NOT NULL,
    dst INTEGER NOT NULL,
    status TEXT NOT NULL,
    details TEXT NOT NULL,
    PRIMARY KEY(room, src, dst)
) WITHOUT ROWID;
"""


def _select_keys(dataset, *, regions=(), maps=(), keys=()):
    region_set = {r.upper() for r in regions}
    map_set = {m.lower() for m in maps}
    key_set = set(keys)
    selected = []
    for key in sorted(dataset.rooms):
        inst = dataset.rooms[key]
        if key_set and key not in key_set:
            continue
        if region_set and inst["region"].upper() not in region_set:
            continue
        if map_set and inst["map_id"].lower() not in map_set:
            continue
        selected.append(key)
    for key in key_set:
        if key not in dataset.rooms:
            raise KeyError(key)
    return selected


def _build_report_from_db(connection, dataset, catalog, metadata, *, elapsed_seconds, workers, slow_seconds, resume_hits):
    statuses = Counter(dict.fromkeys(STATUSES, 0))
    classifications = Counter(dict.fromkeys(CATEGORY_LABELS, 0))
    no_throw_statuses = Counter(dict.fromkeys(STATUSES, 0))
    with_throw_statuses = Counter(dict.fromkeys(STATUSES, 0))
    unknown_reasons = Counter()
    no_throw_unknown_reasons = Counter()
    blocked_proofs = Counter()
    witness_actions = Counter()
    margin_counts = Counter()
    portal_roles = Counter()
    internal_passages = 0
    mapped_pairs = 0
    anomalous_instances = {}
    slow_terrains = []
    topology_pairs = 0
    reuse_totals = Counter()
    motion_diagnostics = Counter()
    content = sha256()

    for terrain, elapsed, count, det_json in connection.execute(
        "SELECT terrain, elapsed_seconds, instance_count, details FROM completed_terrains ORDER BY terrain"
    ):
        det = json.loads(det_json)
        topology_pairs += det.get("topology_pairs", 0)
        reuse_totals.update(det.get("reuse", {}))
        motion_diagnostics.update(det.get("motion_diagnostics", {}))
        if elapsed >= slow_seconds:
            slow_terrains.append({
                "terrain": terrain,
                "elapsed_seconds": round(elapsed, 3),
                "instance_count": count,
                "sample_rooms": det.get("sample_rooms", [])[:5],
            })

    rooms_cursor = connection.execute("SELECT room, terrain, details FROM rooms ORDER BY room")
    room_rows = rooms_cursor.fetchall()
    for key, digest, det_json in room_rows:
        details = json.loads(det_json)
        portal_roles.update(details.get("portal_counts", {}))
        internal_passages += details.get("player_internal_passages", 0)
        if any(details.get("issues", {}).values()):
            anomalous_instances[key] = details["issues"]
        pairs = [
            json.loads(p_json)
            for p_json, in connection.execute(
                "SELECT details FROM pairs WHERE room=? ORDER BY src, dst", (key,)
            )
        ]
        content.update(json_bytes([key, digest, details, pairs]) + b"\n")
        for pair in pairs:
            st = pair["status"]
            statuses[st] += 1
            classifications[pair["classification"]] += 1
            nt = pair.get("no_throw", {})
            wt = pair.get("with_throws", {})
            if nt.get("status"):
                no_throw_statuses[nt["status"]] += 1
                if nt["status"] == "UNKNOWN" and nt.get("reason"):
                    no_throw_unknown_reasons[nt["reason"]] += 1
            if wt.get("status"):
                with_throw_statuses[wt["status"]] += 1
            if st == "UNKNOWN":
                unknown_reasons[pair["reason"]] += 1
            if st == "BLOCKED":
                blocked_proofs[pair["proof"]["reason"]] += 1
            if pair.get("reason") not in ("exit_mapping_unresolved", "shared_portal_identity_unresolved"):
                mapped_pairs += 1
            if pair.get("margin_status"):
                margin_counts[pair["margin_status"]] += 1
            witness_actions.update(edge["action"] for edge in pair.get("path", ()))

    result_sha = content.hexdigest()
    connection.execute(
        "INSERT OR REPLACE INTO metadata VALUES ('result_content_sha256', ?)",
        (json_bytes(result_sha).decode("utf-8"),),
    )

    sample_rooms = {}
    for target_key in ("white/SU/SU_A02", "white/SU/SU_B07", "white/SU/SU_A20", "white/SI/SI_C04"):
        row = connection.execute("SELECT terrain, details FROM rooms WHERE room=?", (target_key,)).fetchone()
        if row is not None:
            pairs = [
                json.loads(p_json)
                for p_json, in connection.execute(
                    "SELECT details FROM pairs WHERE room=? ORDER BY src, dst", (target_key,)
                )
            ]
            sample_rooms[target_key] = {
                "terrain_sha256": row[0],
                **json.loads(row[1]),
                "pairs": pairs,
            }

    return {
        "metadata": {**metadata, "result_content_sha256": result_sha},
        "calibration": {
            "actions_sha256": catalog.actions_sha256,
            "catalog_sha256": catalog.catalog_sha256,
            "captures": catalog.capture_count,
            "effective_ticks": catalog.total_effective_ticks,
            "extracted_actions": catalog.extracted_action_count,
            "transitions": catalog.transition_count,
            "excluded_anomalies": catalog.excluded_anomalies,
            "capture_notes": catalog.capture_notes,
        },
        "synthetic_regressions": evaluate_synthetic_regressions_from_catalog(catalog),
        "counts": {
            "room_instances_selected": metadata["room_instances"],
            "unique_terrains_selected": metadata["unique_terrains"],
            "exported_slot_pairs": sum(statuses.values()),
            "uniquely_mapped_slot_pairs": mapped_pairs,
            "phase0_directed_raw_exit_mouth_pairs": topology_pairs,
            "portal_mouth_roles": dict(portal_roles),
            "player_internal_passages": internal_passages,
        },
        "statuses": dict(statuses),
        "calibrated_classifications": {
            CATEGORY_LABELS[k]: classifications[k] for k in CATEGORY_LABELS
        },
        "calibrated_classification_keys": dict(classifications),
        "no_throw_baseline_statuses": dict(no_throw_statuses),
        "with_throws_statuses": dict(with_throw_statuses),
        "margin_statuses": dict(margin_counts),
        "unknown_reasons": dict(unknown_reasons),
        "no_throw_unknown_reasons": dict(no_throw_unknown_reasons),
        "blocked_proofs": dict(blocked_proofs),
        "witness_actions": dict(witness_actions),
        "motion_diagnostics": dict(motion_diagnostics),
        "reuse": dict(reuse_totals),
        "anomalous_instance_count": len(anomalous_instances),
        "sample_rooms": sample_rooms,
        "runtime": {
            "workers": workers,
            "elapsed_seconds": round(elapsed_seconds, 3),
            "resume_skipped_terrains": resume_hits,
            "slow_threshold_seconds": slow_seconds,
            "slow_terrains": sorted(slow_terrains, key=lambda x: -x["elapsed_seconds"]),
        },
    }


def evaluate_synthetic_regressions_from_catalog(catalog):
    from .calibration import fixture, floor_contacts

    index = PrecomputedIndex(catalog)
    family = next(f for f in catalog.families if f.id == "throw_pounce_spear_then_rock_right")
    cases = {
        "wide_landing": (range(9, 14), False),
        "narrow_landing": (range(10, 11), False),
        "landing_shifted_one_tile": (range(11, 12), False),
        "overhead_collision": (range(9, 14), True),
    }
    results = {}
    origin = (2, 2)
    origin_world = (origin[0] * TILE, origin[1] * TILE)
    for name, (cols, obstacle) in cases.items():
        geometry = fixture(cols, obstacle=obstacle)
        col_set = set(cols)
        accepted = 0
        min_margin = None
        for v_idx, _variant in enumerate(family.variants):
            hit = None
            # Find any precomputed crossing at dy=0 (either chunk) and check fixture contact.
            for (fam_id, offset, idx), items in index.variant_prefixes.items():
                if fam_id != family.id or offset[1] != 0 or idx != v_idx:
                    continue
                for item in items:
                    ok_data, _, start_land_m = _check_precomputed_prefix(
                        geometry, origin, item, index.profile, water=-1
                    )
                    if ok_data is None:
                        continue
                    last, _ = ok_data
                    world_last = Frame(
                        (last.head[0] + origin_world[0], last.head[1] + origin_world[1]),
                        (last.hips[0] + origin_world[0], last.hips[1] + origin_world[1]),
                        last.v_head,
                        last.v_hips,
                    )
                    contacts = [
                        c for c in floor_contacts(geometry, world_last, 1e-6) if c["cell"][0] in col_set
                    ]
                    if not contacts:
                        continue
                    c_margin = min(
                        min(
                            c["x_world"] - min(col_set) * TILE,
                            (max(col_set) + 1) * TILE - c["x_world"],
                        )
                        for c in contacts
                    )
                    hit = min(start_land_m, c_margin)
                    break
                if hit is not None:
                    break
            if hit is not None:
                accepted += 1
                min_margin = hit if min_margin is None else min(min_margin, hit)
        total = len(family.variants)
        if accepted == total and min_margin is not None and min_margin >= WIDE_MARGIN_WORLD:
            status = "ROBUST_IN_FIXTURE"
        elif accepted > 0:
            status = "CRITICAL"
        else:
            status = "CANDIDATE_REJECTED"
        results[name] = {
            "status": status,
            "accepted": accepted,
            "total": total,
            "min_margin_world": round(min_margin, 3) if min_margin is not None else None,
        }
    return results


def run_batch(
    dataset_dir,
    output_db,
    *,
    actions_path=DEFAULT_ACTIONS_PATH,
    workers=8,
    regions=(),
    maps=(),
    keys=(),
    allow_hazard=False,
    resume=False,
    slow_seconds=5.0,
    report_path=None,
    code_revision=None,
    progress=True,
):
    """Run calibrated reachability batch analysis across unique terrains with multiprocessing & resume."""
    if workers < 1:
        raise ValueError("workers must be >= 1")
    started = perf_counter()
    dataset_dir = Path(dataset_dir)
    actions_path = Path(actions_path)
    output_db = Path(output_db)
    output_db.parent.mkdir(parents=True, exist_ok=True)
    if report_path is None:
        report_path = output_db.with_name(output_db.stem + "-report.json")
    report_path = Path(report_path)

    dataset = Dataset(dataset_dir)
    catalog = load_calibrated_actions(actions_path)
    selected = _select_keys(dataset, regions=regions, maps=maps, keys=keys)
    groups = defaultdict(list)
    for key in selected:
        groups[dataset.rooms[key]["terrain"]].append(key)

    rev = code_revision or _git_revision()
    cache_keys = {
        "batch_version": CALIBRATED_BATCH_VERSION,
        "dataset_schema": VERSION,
        "dataset_sha256": dataset.manifest["content_sha256"],
        "game_version": dataset.manifest["game_version"],
        "model_versions": {
            "geometry": GEOMETRY_VERSION,
            "envelope": ENVELOPE_VERSION,
            "collision": COLLISION_VERSION,
            "graph": GRAPH_VERSION,
            "solver": SOLVER_VERSION,
        },
        "model_source_sha256": _source_hash(),
        "actions_sha256": catalog.actions_sha256,
        "catalog_sha256": catalog.catalog_sha256,
        "motion_sha256": motion_library().digest,
        "profile": PROFILE_ID,
        "allow_hazard": bool(allow_hazard),
        "environment_scope": ENVIRONMENT_SCOPE,
        "room_selection_sha256": content_hash(selected),
        "regions": sorted({r.upper() for r in regions}),
        "maps": sorted({m.lower() for m in maps}),
    }
    metadata = {
        **cache_keys,
        "code_revision": rev,
        "room_instances": len(selected),
        "unique_terrains": len(groups),
        "full_dataset": not (regions or maps or keys),
    }

    if not resume and output_db.exists():
        output_db.unlink()

    completed_digests = set()
    connection = sqlite3.connect(output_db, isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript(BATCH_SCHEMA)
        connection.execute(f"PRAGMA user_version={DATABASE_VERSION}")
        if resume:
            existing_meta = {
                k: json.loads(v)
                for k, v in connection.execute("SELECT key, value FROM metadata")
            }
            if existing_meta:
                for field in (
                    "batch_version",
                    "dataset_sha256",
                    "model_source_sha256",
                    "actions_sha256",
                    "catalog_sha256",
                    "profile",
                    "allow_hazard",
                    "room_selection_sha256",
                ):
                    if existing_meta.get(field) != cache_keys[field]:
                        raise ValueError(
                            f"Cannot resume {output_db}: cache key {field!r} changed "
                            f"({existing_meta.get(field)!r} != {cache_keys[field]!r})"
                        )
            completed_digests = {
                row[0] for row in connection.execute("SELECT terrain FROM completed_terrains")
            }
        # Persist initial metadata immediately so interrupted runs carry their cache keys.
        connection.execute("BEGIN")
        connection.executemany(
            "INSERT OR REPLACE INTO metadata VALUES (?, ?)",
            ((k, json_bytes(v).decode("utf-8")) for k, v in sorted(metadata.items())),
        )
        connection.execute("COMMIT")

        pending_tasks = [
            (digest, sorted(room_keys))
            for digest, room_keys in sorted(groups.items())
            if digest not in completed_digests
        ]
        # Larger rooms tend to have longer solve times; dispatching largest first balances workers.
        pending_tasks.sort(
            key=lambda item: (
                -len(dataset.terrain(item[0])["cells"]),
                -len(item[1]),
                item[0],
            )
        )

        total_terrains = len(groups)
        total_instances = len(selected)
        done_terrains = len(completed_digests)
        done_instances = sum(len(groups[d]) for d in completed_digests if d in groups)
        slow_count = 0
        last_log = perf_counter()

        def persist_result(res):
            nonlocal done_terrains, done_instances, slow_count, last_log
            connection.execute("BEGIN")
            connection.executemany(
                "INSERT OR REPLACE INTO rooms VALUES (?, ?, ?)", res["room_rows"]
            )
            connection.executemany(
                "INSERT OR REPLACE INTO pairs VALUES (?, ?, ?, ?, ?)", res["pair_rows"]
            )
            t_details = {
                "topology_pairs": res["topology_pairs"],
                "geometry_anomalies": res["geometry_anomalies"],
                "reuse": res["reuse"],
                "motion_diagnostics": res["motion_diagnostics"],
                "sample_rooms": res["room_keys"][:5],
            }
            connection.execute(
                "INSERT OR REPLACE INTO completed_terrains VALUES (?, ?, ?, ?)",
                (
                    res["terrain"],
                    res["elapsed_seconds"],
                    len(res["room_keys"]),
                    json_bytes(t_details).decode("utf-8"),
                ),
            )
            connection.execute("COMMIT")

            done_terrains += 1
            done_instances += len(res["room_keys"])
            if res["elapsed_seconds"] >= slow_seconds:
                slow_count += 1
                if progress:
                    print(
                        f"[SLOW] terrain={res['terrain'][:12]} elapsed={res['elapsed_seconds']:.2f}s "
                        f"instances={len(res['room_keys'])} sample={res['room_keys'][0]}",
                        flush=True,
                    )
            now = perf_counter()
            if progress and (now - last_log >= 2.0 or done_terrains == total_terrains):
                elapsed_now = now - started
                rate_t = (done_terrains - len(completed_digests)) / elapsed_now if elapsed_now > 0 else 0.0
                rate_i = (done_instances - sum(len(groups[d]) for d in completed_digests if d in groups)) / elapsed_now if elapsed_now > 0 else 0.0
                remaining_t = total_terrains - done_terrains
                eta = remaining_t / rate_t if rate_t > 0 else 0.0
                pct = 100.0 * done_terrains / total_terrains if total_terrains else 100.0
                print(
                    f"[BATCH] {done_terrains}/{total_terrains} terrains ({pct:.1f}%) | "
                    f"{done_instances}/{total_instances} rooms | "
                    f"{rate_t:.2f} terrain/s ({rate_i:.1f} room/s) | "
                    f"elapsed={elapsed_now:.1f}s | ETA={eta:.1f}s | slow={slow_count}",
                    flush=True,
                )
                last_log = now

        if pending_tasks:
            if workers == 1:
                _init_worker(dataset_dir, actions_path, allow_hazard)
                for task in pending_tasks:
                    persist_result(_process_terrain_task(task))
            else:
                import multiprocessing as mp

                ctx = mp.get_context("spawn")
                with ProcessPoolExecutor(
                    max_workers=workers,
                    mp_context=ctx,
                    initializer=_init_worker,
                    initargs=(dataset_dir, actions_path, allow_hazard),
                ) as pool:
                    futures = [pool.submit(_process_terrain_task, task) for task in pending_tasks]
                    for future in as_completed(futures):
                        persist_result(future.result())

        elapsed_total = perf_counter() - started
        connection.execute("BEGIN")
        report = _build_report_from_db(
            connection,
            dataset,
            catalog,
            metadata,
            elapsed_seconds=elapsed_total,
            workers=workers,
            slow_seconds=slow_seconds,
            resume_hits=len(completed_digests),
        )
        connection.execute("COMMIT")
        verified, = connection.execute("PRAGMA quick_check").fetchone()
        if verified != "ok":
            raise ValueError(f"SQLite quick_check: {verified}")
    finally:
        connection.close()

    write_json(report_path, report, pretty=True)
    return report


def lookup_batch(database_path, room_key):
    uri = Path(database_path).resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        version, = connection.execute("PRAGMA user_version").fetchone()
        if version != DATABASE_VERSION:
            raise ValueError(f"Unsupported batch database version: {version}")
        metadata = {
            key: json.loads(value)
            for key, value in connection.execute("SELECT key, value FROM metadata")
        }
        row = connection.execute(
            "SELECT terrain, details FROM rooms WHERE room=?", (room_key,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Room not in database: {room_key}")
        digest, details = row
        pairs = [
            json.loads(value)
            for value, in connection.execute(
                "SELECT details FROM pairs WHERE room=? ORDER BY src, dst", (room_key,)
            )
        ]
        return {
            "metadata": metadata,
            "room": room_key,
            "terrain_sha256": digest,
            **json.loads(details),
            "pairs": pairs,
        }
    finally:
        connection.close()


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Run calibrated offline reachability batch analysis")
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--actions", type=Path, default=DEFAULT_ACTIONS_PATH)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--region", action="append", default=[])
    parser.add_argument("--map", action="append", default=[])
    parser.add_argument("--room", action="append", default=[])
    parser.add_argument("--allow-hazard", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--slow-seconds", type=float, default=5.0)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--code-revision")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    report = run_batch(
        args.dataset,
        args.output,
        actions_path=args.actions,
        workers=args.workers,
        regions=args.region,
        maps=args.map,
        keys=args.room,
        allow_hazard=args.allow_hazard,
        resume=args.resume,
        slow_seconds=args.slow_seconds,
        report_path=args.report,
        code_revision=args.code_revision,
        progress=not args.quiet,
    )
    print(
        json_bytes({
            "output": str(args.output),
            "result_content_sha256": report["metadata"]["result_content_sha256"],
            "rooms": report["counts"]["room_instances_selected"],
            "terrains": report["counts"]["unique_terrains_selected"],
            "exported_slot_pairs": report["counts"]["exported_slot_pairs"],
            "statuses": report["statuses"],
            "calibrated_classifications": report["calibrated_classifications"],
            "elapsed_seconds": report["runtime"]["elapsed_seconds"],
        }).decode("utf-8")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

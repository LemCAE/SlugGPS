"""Stage 3 & Stage 4 & Stage 8: Breakpoint ballistic verification, hybrid solver, SVG diagnostics, and batch runner."""

from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from hashlib import sha256
import heapq
from html import escape
import json
from math import floor
from pathlib import Path
import sqlite3
from time import perf_counter

from research.movement.sim import FreeSpaceEnv, simulate_action
from server.app.room_geometry import FLOOR, SOLID

from .calibrated_batch import (
    DEFAULT_ACTIONS_PATH,
    PROFILE_ID,
    WIDE_MARGIN_WORLD,
    PrecomputedIndex,
    _check_precomputed_prefix,
    _git_revision,
    _horizontal_support_margin,
    _shift_trajectory,
    _source_hash as _calibrated_source_hash,
    load_calibrated_actions,
)
from .collision import body_segments, check_sweep, lerp, make_sweep, supported
from .compiler import DATABASE_VERSION, STATUSES
from .dataset import Dataset, Room, VERSION, content_hash, json_bytes, write_file, write_json
from .debug import svg_room
from .envelope import ENVELOPE_VERSION, TILE
from .geometry import GEOMETRY_VERSION, Feature, environment, extract
from .graph import GRAPH_VERSION, _stationary
from .hybrid_topology import (
    BASELINE_RULES,
    DEFAULT_RULES,
    HYBRID_TOPOLOGY_VERSION,
    OrdinaryTopology,
    TopologyRules,
    attach_portals,
    extract_topology,
)
from .motion import CRAWL, STAND, Control, Frame, Resources, Trajectory, motion_library
from .portals import classify_portals
from .reachability import (
    ENVIRONMENT_SCOPE,
    SOLVER_VERSION,
    Isolation,
    environment_case,
    exits_for,
)

HYBRID_SOLVER_VERSION = 2
_WORKER_HYBRID = {}

HYBRID_TIERS = (
    "pure_topology",
    "topology_plus_jump",
    "topology_plus_throw",
    "evidenced_blocked",
    "unknown",
)


@dataclass(frozen=True)
class CapturePrefix:
    """Mid-air trajectory prefix where head enters a beam, corridor, or ceiling portal."""

    family_id: str
    variant_index: int
    offset: tuple[int, int]  # relative (dx, dy) of head cell
    tick: int
    sweep: object
    trajectory: object
    is_nominal: bool


@dataclass(frozen=True)
class ActionLandingPrefix:
    """Precomputed uncalibrated/source-sim action landing onto a horizontal tile."""

    action_id: str
    facing: int
    offset: tuple[int, int]  # relative (dx, dy) of hips landing cell
    tick: int
    fraction: float
    sweep: object
    last: Frame
    before_frame: Frame
    trajectory: Trajectory
    impact_speed: float
    contact_chunk: str
    pose: str = CRAWL


@dataclass(frozen=True)
class WallCatchPrefix:
    """Precomputed mid-air transition where head contacts a vertical SOLID wall upright."""

    action_id: str
    facing: int
    wall_offset: tuple[int, int]  # relative (wx, wy_head) of SOLID wall tile contacted by head
    air_offset: tuple[int, int]  # relative (ax, ay_hips) where hips sits adjacent to wall
    caught_side: str  # WALL_L | WALL_R
    tick: int
    sweep: object
    trajectory: Trajectory
    head_y_local: float  # head.y in local coords for LedgeGrab height check
    resources: Resources = Resources()
    throwables: tuple[str, ...] = ()
    throw_window: tuple[tuple[int, ...], ...] = ()


@dataclass(frozen=True)
class HybridEdge:
    source_node: tuple  # ("region", reg_id) | ("portal_in", slot) | ("portal_out", slot)
    target_node: tuple
    source_cell: tuple[int, int]
    target_cell: tuple[int, int]
    traversal_type: str
    direction: str
    evidence_source: str
    confidence: str
    action: str
    resources: Resources = Resources()
    throwables: tuple[str, ...] = ()
    throw_window: tuple[tuple[int, ...], ...] = ()
    margin_status: str = "TOPOLOGY_RULE"
    min_margin_world: float | None = None
    accepted_variants: int = 1
    total_variants: int = 1
    requires_runup: bool = False
    drop_tiles: int = 0
    trajectory_points: tuple[tuple[float, float], ...] = ()  # room-relative sample points for SVG


class HybridMotionIndex:
    """Extends PrecomputedIndex with running stand-jump, mid-air captures, WallJump, PoleLeap & LedgeGrab."""

    def __init__(self, catalog):
        self.catalog = catalog
        self.precomputed = PrecomputedIndex(catalog)
        self.profile = self.precomputed.profile
        self.run_jump_variants = {}  # direction -> tuple[VariantSpec-like tuples]
        self.run_jump_prefixes = defaultdict(list)  # (direction, offset, v_idx) -> list[PrecomputedPrefix]
        self.capture_prefixes = defaultdict(list)  # (pose, facing_key, offset) -> list[CapturePrefix]
        # Extended basic-movement source-sim libraries:
        self.wall_jump_landings = defaultdict(list)  # facing -> list[ActionLandingPrefix]
        self.wall_jump_captures = defaultdict(list)  # facing -> list[CapturePrefix]
        self.wall_jump_wall_catches = defaultdict(list)  # facing -> list[WallCatchPrefix]
        self.pole_leap_landings = defaultdict(list)  # facing -> list[ActionLandingPrefix]
        self.pole_leap_captures = defaultdict(list)  # facing -> list[CapturePrefix]
        self.pole_leap_wall_catches = defaultdict(list)  # facing -> list[WallCatchPrefix]
        self.jump_wall_catches = defaultdict(list)  # (pose, facing_key) -> list[WallCatchPrefix]
        self.ledge_grab_templates = {}  # dx (-1|+1) -> (sweep, trajectory, end_tick)
        self._build_extensions()

    def _sim_to_trajectory(self, sim_data, *, traj_id, pose, facing, start_kind, shift_x=0.0, mirror_x=False, resources=Resources()):
        def xform_p(pt):
            return (TILE - (pt[0] + shift_x), pt[1]) if mirror_x else (pt[0] + shift_x, pt[1])

        def xform_v(vel):
            return (-vel[0], vel[1]) if mirror_x else (vel[0], vel[1])

        st = sim_data["initial_state"]
        pre = Frame(
            xform_p(st["pre_impulse_p0"]),
            xform_p(st["pre_impulse_p1"]),
            xform_v(st["pre_impulse_v0"]),
            xform_v(st["pre_impulse_v1"]),
        )
        frames = tuple(
            Frame(
                xform_p(f["p0"]),
                xform_p(f["p1"]),
                xform_v(f["v0"]),
                xform_v(f["v1"]),
                f["go_through_floors"],
            )
            for f in sim_data["frames"]
        )
        ctrls = tuple(
            Control(
                -c["x"] if mirror_x else c["x"],
                c["y"],
                c["jmp"],
                c["throw_count"],
            )
            for c in sim_data["control_sequence"]
        )
        return Trajectory(traj_id, pose, facing, start_kind, pre, frames, ctrls, resources)

    def _extract_action_landings(self, traj, action_id, facing, *, max_tick=48):
        from math import ceil

        r0, r1 = self.profile.chunk0_rad, self.profile.chunk1_rad
        frames = traj.frames
        out = []
        for tick, (prev, cur) in enumerate(zip(frames[:max_tick], frames[1 : max_tick + 1]), 1):
            row_hits = {}
            for chunk, a, b, rad in (("hips", prev.hips, cur.hips, r1), ("head", prev.head, cur.head, r0)):
                if b[1] >= a[1]:
                    continue
                y0, y1 = a[1] - rad, b[1] - rad
                for row in range(ceil(y1 / TILE), ceil(y0 / TILE)):
                    if a[1] < row * TILE + rad:
                        continue
                    frac = (row * TILE - y0) / (y1 - y0)
                    if not 0 < frac <= 1:
                        continue
                    if row not in row_hits or frac < row_hits[row][0]:
                        row_hits[row] = (frac, chunk)
            for row, (frac, chunk) in row_hits.items():
                last = Frame(
                    lerp(prev.head, cur.head, frac),
                    lerp(prev.hips, cur.hips, frac),
                    cur.v_head,
                    cur.v_hips,
                )
                offset = (floor(last.hips[0] / TILE), row)
                path = (traj.pre_launch, *frames[:tick], last)
                sweep = make_sweep(
                    tuple(seg for a, b in zip(path, path[1:]) for seg in body_segments(a, b, self.profile))
                )
                impact = max(prev.head[1] - cur.head[1], prev.hips[1] - cur.hips[1])
                if impact > self.profile.fall_stun_speed:
                    continue
                out.append(
                    ActionLandingPrefix(
                        action_id=action_id,
                        facing=facing,
                        offset=offset,
                        tick=tick,
                        fraction=frac,
                        sweep=sweep,
                        last=last,
                        before_frame=prev,
                        trajectory=traj,
                        impact_speed=impact,
                        contact_chunk=chunk,
                    )
                )
        return out

    def _extract_wall_catches(
        self,
        traj,
        action_id,
        facing,
        *,
        min_wall_dist=2,
        max_wall_dist=9,
        max_tick=36,
        resources=Resources(),
        throwables=(),
        throw_window=(),
    ):
        r0 = self.profile.chunk0_rad
        frames = traj.frames
        out = []
        seen_walls = set()
        for tick, (prev, cur) in enumerate(zip(frames[:max_tick], frames[1 : max_tick + 1]), 1):
            if cur.head[1] <= cur.hips[1]:
                continue
            if prev.hips[1] - cur.hips[1] > self.profile.fall_stun_speed:
                break
            dx = cur.head[0] - prev.head[0]
            if facing > 0 and dx > 0:
                col_range = range(min_wall_dist, max_wall_dist + 1)
                for wall_col in col_range:
                    contact_x = wall_col * TILE - r0
                    if prev.head[0] <= contact_x < cur.head[0]:
                        frac = (contact_x - prev.head[0]) / dx
                        lh = lerp(prev.head, cur.head, frac)
                        lp = lerp(prev.hips, cur.hips, frac)
                        if lh[1] <= lp[1]:
                            continue
                        wall_row = floor(lh[1] / TILE)
                        key = (wall_col, wall_row)
                        if key in seen_walls:
                            continue
                        seen_walls.add(key)
                        last = Frame(lh, lp, cur.v_head, cur.v_hips, cur.pass_floors)
                        path = (traj.pre_launch, *frames[:tick], last)
                        sweep = make_sweep(
                            tuple(seg for a, b in zip(path, path[1:]) for seg in body_segments(a, b, self.profile))
                        )
                        out.append(
                            WallCatchPrefix(
                                action_id=action_id,
                                facing=facing,
                                wall_offset=key,
                                air_offset=(wall_col - 1, wall_row - 1),
                                caught_side="WALL_R",
                                tick=tick,
                                sweep=sweep,
                                trajectory=traj,
                                head_y_local=lh[1],
                                resources=resources,
                                throwables=throwables,
                                throw_window=throw_window,
                            )
                        )
            elif facing < 0 and dx < 0:
                # For local origin cell [0, 20], wall columns to the left are <= -1, right faces at (wall_col + 1)*TILE.
                start_col = -min_wall_dist
                end_col = -max_wall_dist - 1
                for wall_col in range(start_col, end_col, -1):
                    contact_x = (wall_col + 1) * TILE + r0
                    if prev.head[0] >= contact_x > cur.head[0]:
                        frac = (contact_x - prev.head[0]) / dx
                        lh = lerp(prev.head, cur.head, frac)
                        lp = lerp(prev.hips, cur.hips, frac)
                        if lh[1] <= lp[1]:
                            continue
                        wall_row = floor(lh[1] / TILE)
                        key = (wall_col, wall_row)
                        if key in seen_walls:
                            continue
                        seen_walls.add(key)
                        last = Frame(lh, lp, cur.v_head, cur.v_hips, cur.pass_floors)
                        path = (traj.pre_launch, *frames[:tick], last)
                        sweep = make_sweep(
                            tuple(seg for a, b in zip(path, path[1:]) for seg in body_segments(a, b, self.profile))
                        )
                        out.append(
                            WallCatchPrefix(
                                action_id=action_id,
                                facing=facing,
                                wall_offset=key,
                                air_offset=(wall_col + 1, wall_row - 1),
                                caught_side="WALL_L",
                                tick=tick,
                                sweep=sweep,
                                trajectory=traj,
                                head_y_local=lh[1],
                                resources=resources,
                                throwables=throwables,
                                throw_window=throw_window,
                            )
                        )
        return out

    def _build_extensions(self):
        from .calibrated_batch import ActionFamily, PrecomputedPrefix, VariantSpec

        # 1. Running stand jump (requires >= 2 standable run-up tiles behind launch cell).
        for direction, suffix in ((-1, "left"), (1, "right")):
            sim = simulate_action(
                template_id=f"stand_run_jump_{suffix}",
                profile=self.profile,
                env=FreeSpaceEnv(),
                action_kind="stand_jump",
                facing=direction,
                hold_x=direction,
                init_run=True,
                hold_jump=True,
                max_ticks=48,
            )
            st = sim["initial_state"]
            pre = Frame(
                st["pre_impulse_p0"], st["pre_impulse_p1"],
                st["pre_impulse_v0"], st["pre_impulse_v1"],
            )
            frames = tuple(
                Frame(f["p0"], f["p1"], f["v0"], f["v1"], f["go_through_floors"])
                for f in sim["frames"]
            )
            ctrls = tuple(Control(c["x"], c["y"], c["jmp"], c["throw_count"]) for c in sim["control_sequence"])
            base = Trajectory(
                f"stand_run_jump_{suffix}", STAND, direction, "running_supported",
                pre, frames, ctrls, Resources(),
            )
            variants = tuple(
                VariantSpec(
                    offset_world=offset,
                    throw_ticks=(),
                    trajectory=_shift_trajectory(base, offset, f"{offset:+d}"),
                    is_nominal=(offset == 0),
                )
                for offset in (-3, 0, 3)
            )
            fam = ActionFamily(
                id=f"stand_run_jump_{suffix}",
                action_kind="stand_run_jump",
                pose=STAND,
                facing=direction,
                throwables=(),
                resources=Resources(),
                throw_window=(),
                launch_window_world=(-3, 0, 3),
                environment="dry_standard_gravity",
                profile_id=PROFILE_ID,
                calibration_sources=("sim_run_jump_white",),
                variants=variants,
            )
            self.run_jump_variants[direction] = fam
            r0, r1 = self.profile.chunk0_rad, self.profile.chunk1_rad
            from math import ceil
            from .envelope import Prefix

            offsets_seen = set()
            for v_idx, variant in enumerate(variants):
                traj = variant.trajectory
                frames = traj.frames
                for tick, (prev, cur) in enumerate(zip(frames, frames[1:]), 1):
                    row_hits = {}
                    for chunk, a, b, rad in (("hips", prev.hips, cur.hips, r1), ("head", prev.head, cur.head, r0)):
                        if b[1] >= a[1]:
                            continue
                        y0, y1 = a[1] - rad, b[1] - rad
                        for row in range(ceil(y1 / TILE), ceil(y0 / TILE)):
                            if a[1] < row * TILE + rad:
                                continue
                            frac = (row * TILE - y0) / (y1 - y0)
                            if not 0 < frac <= 1:
                                continue
                            if row not in row_hits or frac < row_hits[row][0]:
                                row_hits[row] = (frac, chunk)
                    for row, (frac, chunk) in row_hits.items():
                        last = Frame(
                            lerp(prev.head, cur.head, frac),
                            lerp(prev.hips, cur.hips, frac),
                            cur.v_head,
                            cur.v_hips,
                        )
                        offset = (floor(last.hips[0] / TILE), row)
                        path = (traj.pre_launch, *frames[:tick], last)
                        sweep = make_sweep(
                            tuple(seg for a, b in zip(path, path[1:]) for seg in body_segments(a, b, self.profile))
                        )
                        impact = max(prev.head[1] - cur.head[1], prev.hips[1] - cur.hips[1])
                        self.run_jump_prefixes[direction, offset, v_idx].append(
                            PrecomputedPrefix(
                                fam, v_idx, variant, Prefix(traj.id, tick, frac, offset),
                                sweep, last, prev, impact, contact_chunk=chunk,
                            )
                        )
                        offsets_seen.add(offset)
            self.run_jump_offsets = getattr(self, "run_jump_offsets", {})
            self.run_jump_offsets[direction] = tuple(sorted(offsets_seen))

        # 2. Mid-air head capture prefixes & CATCH_WALL prefixes for nominal ground-jump families.
        all_fams = list(self.catalog.families) + list(self.run_jump_variants.values())
        for fam in all_fams:
            pose_key = (fam.pose, 0 if fam.pose == STAND else fam.facing)
            for v_idx, variant in enumerate(fam.variants):
                if not variant.is_nominal:
                    continue
                traj = variant.trajectory
                if not fam.throwables:
                    seen_cells = set()
                    for tick in range(1, min(28, len(traj.frames))):
                        f = traj.frames[tick]
                        hx, hy = f.head
                        offset = (floor(hx / TILE), floor(hy / TILE))
                        if offset in seen_cells or offset == (0, 0):
                            continue
                        seen_cells.add(offset)
                        path = (traj.pre_launch, *traj.frames[: tick + 1])
                        sweep = make_sweep(
                            tuple(seg for a, b in zip(path, path[1:]) for seg in body_segments(a, b, self.profile))
                        )
                        self.capture_prefixes[pose_key, offset].append(
                            CapturePrefix(fam.id, v_idx, offset, tick, sweep, traj, True)
                        )
                # Wall catches (facing != 0) from ground jumps (including throw pounces across chasms).
                if traj.facing != 0:
                    self.jump_wall_catches[pose_key].extend(
                        self._extract_wall_catches(
                            traj,
                            fam.id,
                            traj.facing,
                            min_wall_dist=1,
                            max_wall_dist=15 if fam.resources.required > 0 else 10,
                            max_tick=36,
                            resources=fam.resources,
                            throwables=fam.throwables,
                            throw_window=fam.throw_window,
                        )
                    )

        # 3. Single WallJump trajectories (away + return) for WALL_L (facing=+1) and WALL_R (facing=-1).
        wj_away_sim = simulate_action(
            template_id="wall_jump_away", profile=self.profile, env=FreeSpaceEnv(),
            action_kind="wall_jump", start_x=9.0, facing=1, hold_x=1, hold_back_after_stun=False, max_ticks=48,
        )
        wj_ret_sim = simulate_action(
            template_id="wall_jump_return", profile=self.profile, env=FreeSpaceEnv(),
            action_kind="wall_jump", start_x=9.0, facing=1, hold_x=1, hold_back_after_stun=True, max_ticks=48,
        )
        for facing, suffix, mirror in ((1, "right", False), (-1, "left", True)):
            for sim_data, mode in ((wj_away_sim, "away"), (wj_ret_sim, "return")):
                aid = f"wall_jump_{mode}_{suffix}"
                traj = self._sim_to_trajectory(
                    sim_data, traj_id=aid, pose="WALL", facing=facing, start_kind="wall_climb", mirror_x=mirror,
                )
                self.wall_jump_landings[facing].extend(self._extract_action_landings(traj, aid, facing, max_tick=44))
                seen_caps = set()
                for tick in range(1, min(28, len(traj.frames))):
                    f = traj.frames[tick]
                    offset = (floor(f.head[0] / TILE), floor(f.head[1] / TILE))
                    if offset in seen_caps or offset in ((0, 0), (0, 1)):
                        continue
                    seen_caps.add(offset)
                    path = (traj.pre_launch, *traj.frames[: tick + 1])
                    sweep = make_sweep(
                        tuple(seg for a, b in zip(path, path[1:]) for seg in body_segments(a, b, self.profile))
                    )
                    self.wall_jump_captures[facing].append(
                        CapturePrefix(aid, 0, offset, tick, sweep, traj, True)
                    )
                if mode == "away":
                    self.wall_jump_wall_catches[facing].extend(
                        self._extract_wall_catches(traj, aid, facing, min_wall_dist=2, max_wall_dist=8, max_tick=34)
                    )

        # 4. PoleLeap trajectories from vertical BEAM_V center (shifted +1u from wall_jump datum to center x=10).
        for facing, suffix, mirror in ((1, "right", False), (-1, "left", True)):
            aid = f"pole_leap_{suffix}"
            traj = self._sim_to_trajectory(
                wj_away_sim, traj_id=aid, pose="POLE_V", facing=facing, start_kind="climb_on_beam",
                shift_x=1.5, mirror_x=mirror,
            )
            self.pole_leap_landings[facing].extend(self._extract_action_landings(traj, aid, facing, max_tick=44))
            seen_caps = set()
            for tick in range(1, min(28, len(traj.frames))):
                f = traj.frames[tick]
                offset = (floor(f.head[0] / TILE), floor(f.head[1] / TILE))
                if offset in seen_caps or offset in ((0, 0), (0, 1)):
                    continue
                seen_caps.add(offset)
                path = (traj.pre_launch, *traj.frames[: tick + 1])
                sweep = make_sweep(
                    tuple(seg for a, b in zip(path, path[1:]) for seg in body_segments(a, b, self.profile))
                )
                self.pole_leap_captures[facing].append(
                    CapturePrefix(aid, 0, offset, tick, sweep, traj, True)
                )
            self.pole_leap_wall_catches[facing].extend(
                self._extract_wall_catches(traj, aid, facing, min_wall_dist=1, max_wall_dist=8, max_tick=34)
            )

        # 5. LedgeGrab template (StandJump straight up tangent to 3-tile SOLID wall edge -> pull up onto (dx, 3)).
        ledge_sim = simulate_action(
            template_id="stand_jump_ledge_grab", profile=self.profile, env=FreeSpaceEnv(),
            action_kind="stand_jump", start_x=10.0, facing=1, hold_jump=True, hold_x=0, max_ticks=14,
        )
        apex_tick = max(range(len(ledge_sim["frames"])), key=lambda i: ledge_sim["frames"][i]["p0"][1])
        for dx, suffix in ((-1, "left"), (1, "right")):
            shift = 1.0 if dx > 0 else -1.0  # put head tangent (x=11 or x=9) to wall face (x=20 or x=0)
            traj = self._sim_to_trajectory(
                ledge_sim, traj_id=f"stand_jump_ledge_grab_{suffix}", pose=STAND, facing=dx,
                start_kind="flat_supported", shift_x=shift, mirror_x=False,
            )
            path = (traj.pre_launch, *traj.frames[: apex_tick + 1])
            sweep = make_sweep(
                tuple(seg for a, b in zip(path, path[1:]) for seg in body_segments(a, b, self.profile))
            )
            self.ledge_grab_templates[dx] = (sweep, traj, apex_tick)


def _trajectory_points(origin_cell, trajectory, end_tick):
    ox, oy = origin_cell
    pts = [((trajectory.pre_launch.hips[0] / TILE) + ox, (trajectory.pre_launch.hips[1] / TILE) + oy)]
    for idx in range(min(end_tick + 1, len(trajectory.frames))):
        f = trajectory.frames[idx]
        pts.append(((f.hips[0] / TILE) + ox, (f.hips[1] / TILE) + oy))
    return tuple((round(px, 2), round(py, 2)) for px, py in pts)


def _find_ballistic_edges(geometry, topology, attachments, motion_index, *, rules=DEFAULT_RULES):
    """Stage 3: Verify ballistic, Chimney, WallJump, LedgeGrab, and PoleLeap edges between regions/portals."""
    from collections import deque

    pre = motion_index.precomputed
    profile = motion_index.profile
    water = topology.water
    allow_hazard = topology.allow_hazard

    def is_solid(cx, cy):
        raw = geometry.raw(cx, cy)
        return bool(raw and raw[0] == SOLID)

    def valid_wall_anchor(side, wx, wy):
        wall_dx = -1 if side == "WALL_L" else 1
        return (
            (wx, wy) in topology.passable_cells
            and (wx, wy + 1) in topology.passable_cells
            and is_solid(wx + wall_dx, wy)
            and is_solid(wx + wall_dx, wy + 1)
        )

    # Upward ceiling portals (original) + all passable portal mouths reachable by mid-air capture.
    ceiling_portals = {
        pa.mouth: slot
        for slot, pa in attachments.items()
        if not pa.entry_regions and pa.direction == (0, 1)
    }
    all_capture_portals = {
        pa.mouth: slot
        for slot, pa in attachments.items()
        if pa.mouth in topology.passable_cells
    }

    rest_cache = {}

    def valid_flat_rest(cell, pose, facing):
        key = (cell, pose, facing)
        if key in rest_cache:
            return rest_cache[key]
        x, y = cell
        middle = TILE / 2
        r0, r1, d = profile.chunk0_rad, profile.chunk1_rad, profile.chunk_distance
        if pose == STAND:
            head, hips = (middle, r1 + d), (middle, r1)
        else:
            head, hips = (middle + facing * d, r0), (middle, r1)
        frame = _stationary(head, hips)
        ok = supported(geometry, cell, frame.hips, r1)
        if ok and pose == CRAWL:
            ok = supported(geometry, cell, frame.head, r0)
        if ok:
            sw = make_sweep(((frame.head, frame.head, r0, None), (frame.hips, frame.hips, r1, None)))
            chk = check_sweep(geometry, cell, sw, water)
            ok = chk.reason is None and (allow_hazard or not chk.hazards)
        res = frame if ok else None
        rest_cache[key] = res
        return res

    best_edges = {}  # (src_node, dst_node, req_throws, trav_group) -> HybridEdge
    breakpoints = []

    def record_edge(edge, *, group="default"):
        key = (edge.source_node, edge.target_node, edge.resources.required, group)
        prev = best_edges.get(key)
        score = (edge.margin_status == "ROBUST_CANDIDATE", edge.accepted_variants, edge.min_margin_world or 0.0)
        if prev is None:
            best_edges[key] = edge
            return True
        prev_score = (prev.margin_status == "ROBUST_CANDIDATE", prev.accepted_variants, prev.min_margin_world or 0.0)
        if score > prev_score:
            best_edges[key] = edge
            return True
        return False

    def has_runup(cell, direction):
        x, y = cell
        return (x - direction, y) in topology.standable_cells and (x - 2 * direction, y) in topology.standable_cells

    def try_family_landing(src_reg, origin_cell, family, dx, dy, *, variant_prefixes_map, requires_runup=False):
        target_cell = (origin_cell[0] + dx, origin_cell[1] + dy)
        dst_reg = topology.cell_region.get(target_cell)
        if dst_reg is None or dst_reg == src_reg:
            return
        src_node = ("region", src_reg)
        dst_node = ("region", dst_reg)
        req = family.resources.required
        ex_zero = best_edges.get((src_node, dst_node, 0, "default"))
        if ex_zero and ex_zero.margin_status == "ROBUST_CANDIDATE":
            return
        ex_same = best_edges.get((src_node, dst_node, req, "default"))
        if ex_same and ex_same.margin_status == "ROBUST_CANDIDATE":
            return
        rest = valid_flat_rest(target_cell, family.pose, family.facing)
        if rest is None:
            return
        rest_world = _stationary(
            (rest.head[0] + dx * TILE, rest.head[1] + dy * TILE),
            (rest.hips[0] + dx * TILE, rest.hips[1] + dy * TILE),
        )
        total_variants = len(family.variants)
        accepted = 0
        min_margin = None
        chosen = None
        for v_idx in range(total_variants):
            key = (family.facing, (dx, dy), v_idx) if requires_runup else (family.id, (dx, dy), v_idx)
            items = variant_prefixes_map.get(key, ())
            for item in items:
                if requires_runup:
                    traj = item.variant.trajectory
                    last = item.last
                    c_pos, c_rad = (last.head, profile.chunk0_rad) if item.contact_chunk == "head" else (last.hips, profile.chunk1_rad)
                    c_tile = (floor(c_pos[0] / TILE), round((c_pos[1] - c_rad) / TILE))
                    if (
                        c_tile[1] != item.prefix.offset[1]
                        or not supported(geometry, origin_cell, c_pos, c_rad)
                        or item.impact_speed > profile.fall_stun_speed
                    ):
                        continue
                    before = item.before_frame
                    if before.pass_floors or min(before.head[1], before.hips[1]) < c_tile[1] * TILE:
                        raw = geometry.raw(origin_cell[0] + c_tile[0], origin_cell[1] + c_tile[1] - 1)
                        if raw and raw[0] == FLOOR:
                            continue
                    chk = check_sweep(geometry, origin_cell, item.sweep, water)
                    if chk.reason:
                        continue
                    sm = _horizontal_support_margin(geometry, origin_cell, traj.pre_launch.hips, profile.chunk1_rad)
                    lm = _horizontal_support_margin(geometry, origin_cell, c_pos, c_rad)
                    if sm is None or lm is None:
                        continue
                    ok_data, margin = (last, chk.hazards), min(sm, lm)
                else:
                    ok_data, _, margin = _check_precomputed_prefix(geometry, origin_cell, item, profile, water)
                    if ok_data is None:
                        continue
                last, sweep_hazards = ok_data
                if sweep_hazards and not allow_hazard:
                    continue
                if any(
                    sum((a - b) ** 2 for a, b in zip(p, q)) > 12 ** 2
                    for p, q in ((last.head, rest_world.head), (last.hips, rest_world.hips))
                ):
                    continue
                settled_sweep = make_sweep(
                    (
                        (last.head, rest_world.head, profile.chunk0_rad, None),
                        (last.hips, rest_world.hips, profile.chunk1_rad, None),
                    )
                )
                settled = check_sweep(geometry, origin_cell, settled_sweep, water)
                if settled.reason or (settled.hazards and not allow_hazard):
                    continue
                accepted += 1
                if chosen is None or (item.variant.is_nominal and not chosen.variant.is_nominal):
                    chosen = item
                min_margin = margin if min_margin is None else min(min_margin, margin)
                break
        if not accepted:
            return
        robust = accepted == total_variants and min_margin is not None and min_margin >= WIDE_MARGIN_WORLD
        margin_status = "ROBUST_CANDIDATE" if robust else "CRITICAL"
        direction_lbl = "right" if family.facing > 0 else "left" if family.facing < 0 else "up"
        trav_type = "throw_pounce_conditional" if req > 0 else "ballistic_jump"
        record_edge(
            HybridEdge(
                source_node=src_node,
                target_node=dst_node,
                source_cell=origin_cell,
                target_cell=target_cell,
                traversal_type=trav_type,
                direction=direction_lbl,
                evidence_source="calibrated_motion_model",
                confidence="robust" if robust else "critical",
                action=family.id,
                resources=family.resources,
                throwables=family.throwables,
                throw_window=family.throw_window,
                margin_status=margin_status,
                min_margin_world=round(min_margin, 3),
                accepted_variants=accepted,
                total_variants=total_variants,
                requires_runup=requires_runup,
                trajectory_points=_trajectory_points(origin_cell, chosen.variant.trajectory, chosen.prefix.tick),
            )
        )

    def try_action_landing(src_node, origin_cell, item, trav_type, *, src_reg_exclude=None):
        dx, dy = item.offset
        target_cell = (origin_cell[0] + dx, origin_cell[1] + dy)
        dst_reg = topology.cell_region.get(target_cell)
        if dst_reg is None or dst_reg == src_reg_exclude:
            return
        dst_node = ("region", dst_reg)
        if (src_node, dst_node, 0, "default") in best_edges:
            return
        rest_candidates = [
            r for r in (
                valid_flat_rest(target_cell, STAND, 0),
                valid_flat_rest(target_cell, CRAWL, item.facing),
            )
            if r is not None
        ]
        if not rest_candidates:
            return
        last = item.last
        c_pos, c_rad = (last.head, profile.chunk0_rad) if item.contact_chunk == "head" else (last.hips, profile.chunk1_rad)
        c_tile = (floor(c_pos[0] / TILE), round((c_pos[1] - c_rad) / TILE))
        if c_tile[1] != dy or not supported(geometry, origin_cell, c_pos, c_rad):
            return
        before = item.before_frame
        if before.pass_floors or min(before.head[1], before.hips[1]) < c_tile[1] * TILE:
            raw = geometry.raw(origin_cell[0] + c_tile[0], origin_cell[1] + c_tile[1] - 1)
            if raw and raw[0] == FLOOR:
                return
        chk = check_sweep(geometry, origin_cell, item.sweep, water)
        if chk.reason or (chk.hazards and not allow_hazard):
            return
        lm = _horizontal_support_margin(geometry, origin_cell, c_pos, c_rad)
        if lm is None:
            return
        settled_ok = False
        for rest in rest_candidates:
            rest_world = _stationary(
                (rest.head[0] + dx * TILE, rest.head[1] + dy * TILE),
                (rest.hips[0] + dx * TILE, rest.hips[1] + dy * TILE),
            )
            if any(
                sum((a - b) ** 2 for a, b in zip(p, q)) > 12 ** 2
                for p, q in ((last.head, rest_world.head), (last.hips, rest_world.hips))
            ):
                continue
            settled_sweep = make_sweep(
                (
                    (last.head, rest_world.head, profile.chunk0_rad, None),
                    (last.hips, rest_world.hips, profile.chunk1_rad, None),
                )
            )
            settled = check_sweep(geometry, origin_cell, settled_sweep, water)
            if not settled.reason and (allow_hazard or not settled.hazards):
                settled_ok = True
                break
        if not settled_ok:
            return
        record_edge(
            HybridEdge(
                source_node=src_node,
                target_node=dst_node,
                source_cell=origin_cell,
                target_cell=target_cell,
                traversal_type=trav_type,
                direction="right" if item.facing > 0 else "left",
                evidence_source="source_sim_approximation",
                confidence="source_approximation",
                action=item.action_id,
                margin_status="SOURCE_APPROX",
                min_margin_world=round(lm, 3),
                trajectory_points=_trajectory_points(origin_cell, item.trajectory, item.tick),
            )
        )

    def try_action_capture(src_node, origin_cell, cap, trav_beam, trav_portal, *, src_reg_exclude=None):
        dx, dy = cap.offset
        target_cell = (origin_cell[0] + dx, origin_cell[1] + dy)
        is_beam_or_corr = target_cell in (
            topology.beam_v_cells | topology.beam_h_cells | topology.corridor_v_cells
        )
        portal_slot = all_capture_portals.get(target_cell)
        if not is_beam_or_corr and portal_slot is None:
            return
        if portal_slot is not None:
            dst_node = ("portal_in", portal_slot)
            trav_type = trav_portal
        else:
            dst_reg = topology.cell_region.get(target_cell)
            if dst_reg is None or dst_reg == src_reg_exclude:
                return
            dst_node = ("region", dst_reg)
            trav_type = trav_beam
        if (src_node, dst_node, 0, "default") in best_edges:
            return
        chk = check_sweep(geometry, origin_cell, cap.sweep, water)
        if chk.reason or (chk.hazards and not allow_hazard):
            return
        record_edge(
            HybridEdge(
                source_node=src_node,
                target_node=dst_node,
                source_cell=origin_cell,
                target_cell=target_cell,
                traversal_type=trav_type,
                direction="up" if dx == 0 else ("right" if dx > 0 else "left"),
                evidence_source="source_sim_approximation",
                confidence="source_approximation",
                action=cap.family_id,
                margin_status="SOURCE_APPROX",
                trajectory_points=_trajectory_points(origin_cell, cap.trajectory, cap.tick),
            )
        )

    zero_families = defaultdict(list)
    throw_families = defaultdict(list)
    for (pose, facing_key), items in pre.family_candidates.items():
        for offset, fam in items:
            if fam.resources.required == 0:
                zero_families[pose, facing_key].append((offset, fam))
            else:
                throw_families[pose, facing_key].append((offset, fam))

    # Pre-index chimney walls if enabled.
    wall_to_chimney = {}
    activated_chimneys = set()
    if rules.enable_chimney_wall_jump:
        for ch in topology.chimneys:
            for cy in range(ch.y_bot, ch.y_top):
                wall_to_chimney["WALL_L", ch.left_wall_x + 1, cy] = ch
                wall_to_chimney["WALL_R", ch.right_wall_x - 1, cy] = ch

    seeded_walls = set()
    wall_queue = deque()

    def seed_wall(src_node, origin_cell, wc_side, air_cell, trav_type, action_id, *,
                  resources=Resources(), throwables=(), throw_window=(), traj_pts=()):
        if not (rules.enable_single_wall_jump or rules.enable_chimney_wall_jump):
            return
        if not valid_wall_anchor(wc_side, *air_cell):
            return
        w_node = ("wall", wc_side, air_cell[0], air_cell[1])
        record_edge(
            HybridEdge(
                source_node=src_node,
                target_node=w_node,
                source_cell=origin_cell,
                target_cell=air_cell,
                traversal_type=trav_type,
                direction="right" if air_cell[0] > origin_cell[0] else ("left" if air_cell[0] < origin_cell[0] else "up"),
                evidence_source="source_sim_approximation",
                confidence="source_approximation",
                action=action_id,
                resources=resources,
                throwables=throwables,
                throw_window=throw_window,
                margin_status="SOURCE_APPROX",
                trajectory_points=traj_pts,
            ),
            group="wall",
        )
        if w_node not in seeded_walls:
            seeded_walls.add(w_node)
            wall_queue.append(w_node)
        ch = wall_to_chimney.get((wc_side, air_cell[0], air_cell[1]))
        if ch is not None:
            record_edge(
                HybridEdge(
                    source_node=w_node,
                    target_node=("chimney", ch.shaft_id),
                    source_cell=air_cell,
                    target_cell=air_cell,
                    traversal_type="chimney_wall_jump",
                    direction="up",
                    evidence_source="source_sim_approximation",
                    confidence="source_approximation",
                    action=f"chimney_w{ch.width_tiles}",
                    margin_status="SOURCE_APPROX",
                ),
                group="chimney",
            )
            if ch.shaft_id not in activated_chimneys:
                activated_chimneys.add(ch.shaft_id)

    # Emit ChimneyShaft topological entry/exit edges when enabled.
    if rules.enable_chimney_wall_jump:
        for ch in topology.chimneys:
            ch_node = ("chimney", ch.shaft_id)
            has_entry = False
            # Deduplicate region entries per region (prefer lowest y entry).
            seen_in_reg = {}
            for cx, cy, reg in ch.entry_cells:
                if reg not in seen_in_reg or cy < seen_in_reg[reg][1]:
                    seen_in_reg[reg] = (cx, cy)
            for reg, (cx, cy) in seen_in_reg.items():
                has_entry = True
                tc = (cx, max(cy, ch.y_bot))
                record_edge(
                    HybridEdge(
                        source_node=("region", reg),
                        target_node=ch_node,
                        source_cell=(cx, cy),
                        target_cell=tc,
                        traversal_type="chimney_wall_jump",
                        direction="up",
                        evidence_source="source_sim_approximation",
                        confidence="source_approximation",
                        action=f"chimney_w{ch.width_tiles}_enter",
                        margin_status="SOURCE_APPROX",
                        trajectory_points=((cx + 0.5, cy + 0.5), (tc[0] + 0.5, tc[1] + 0.5)),
                    ),
                    group="chimney",
                )
            # Portal direct exit into shaft.
            for slot, pa in attachments.items():
                if pa.pipe_kind != "exit":
                    continue
                mx, my = pa.mouth
                in_cell = None
                if mx == ch.left_wall_x and pa.direction == (-1, 0) and ch.y_bot <= my <= ch.y_top:
                    in_cell = (ch.left_wall_x + 1, my)
                elif mx == ch.right_wall_x and pa.direction == (1, 0) and ch.y_bot <= my <= ch.y_top:
                    in_cell = (ch.right_wall_x - 1, my)
                elif ch.left_wall_x < mx < ch.right_wall_x and ch.y_bot - 1 <= my <= ch.y_top:
                    in_cell = (mx, max(ch.y_bot, my))
                if in_cell is not None and in_cell in topology.passable_cells:
                    has_entry = True
                    record_edge(
                        HybridEdge(
                            source_node=("portal_out", slot),
                            target_node=ch_node,
                            source_cell=pa.mouth,
                            target_cell=in_cell,
                            traversal_type="chimney_wall_jump",
                            direction="out",
                            evidence_source="source_sim_approximation",
                            confidence="source_approximation",
                            action=f"chimney_w{ch.width_tiles}_portal_enter",
                            margin_status="SOURCE_APPROX",
                            trajectory_points=((mx + 0.5, my + 0.5), (in_cell[0] + 0.5, in_cell[1] + 0.5)),
                        ),
                        group="chimney",
                    )
            if has_entry:
                activated_chimneys.add(ch.shaft_id)
            # Chimney exits: interior cells, top ledges/beams, and wall/top portals.
            seen_out_reg = {}
            for cx, cy, reg in ch.interior_region_cells:
                seen_out_reg.setdefault(reg, (cx, cy))
            for cx, cy, reg, side in ch.top_exits:
                sx = ch.left_wall_x + 1 if side == "left" else (ch.right_wall_x - 1 if side == "right" else cx)
                src_cell = (sx, ch.y_top)
                record_edge(
                    HybridEdge(
                        source_node=ch_node,
                        target_node=("region", reg),
                        source_cell=src_cell,
                        target_cell=(cx, cy),
                        traversal_type="chimney_wall_jump",
                        direction="up",
                        evidence_source="source_sim_approximation",
                        confidence="source_approximation",
                        action=f"chimney_w{ch.width_tiles}_h{ch.y_top - ch.y_bot + 1}",
                        margin_status="SOURCE_APPROX",
                        trajectory_points=(
                            ((ch.left_wall_x + ch.right_wall_x + 1) * 0.5, ch.y_bot + 0.5),
                            (src_cell[0] + 0.5, src_cell[1] + 0.5),
                            (cx + 0.5, cy + 0.5),
                        ),
                    ),
                    group="chimney",
                )
            for reg, (cx, cy) in seen_out_reg.items():
                record_edge(
                    HybridEdge(
                        source_node=ch_node,
                        target_node=("region", reg),
                        source_cell=(cx, cy),
                        target_cell=(cx, cy),
                        traversal_type="chimney_wall_jump",
                        direction="up",
                        evidence_source="source_sim_approximation",
                        confidence="source_approximation",
                        action=f"chimney_w{ch.width_tiles}_exit",
                        margin_status="SOURCE_APPROX",
                    ),
                    group="chimney",
                )
            for slot, pa in attachments.items():
                mx, my = pa.mouth
                src_cell = None
                if mx == ch.left_wall_x and ch.y_bot <= my <= ch.y_top + 1 and pa.direction == (-1, 0):
                    if (ch.left_wall_x + 1, my) in topology.passable_cells:
                        src_cell = (ch.left_wall_x + 1, min(ch.y_top, my))
                elif mx == ch.right_wall_x and ch.y_bot <= my <= ch.y_top + 1 and pa.direction == (1, 0):
                    if (ch.right_wall_x - 1, my) in topology.passable_cells:
                        src_cell = (ch.right_wall_x - 1, min(ch.y_top, my))
                elif ch.left_wall_x < mx < ch.right_wall_x and my == ch.y_top + 1 and pa.direction == (0, 1):
                    if (mx, ch.y_top) in topology.passable_cells:
                        src_cell = (mx, ch.y_top)
                if src_cell is not None:
                    record_edge(
                        HybridEdge(
                            source_node=ch_node,
                            target_node=("portal_in", slot),
                            source_cell=src_cell,
                            target_cell=pa.mouth,
                            traversal_type="chimney_wall_jump",
                            direction="up",
                            evidence_source="source_sim_approximation",
                            confidence="source_approximation",
                            action=f"chimney_w{ch.width_tiles}_portal",
                            margin_status="SOURCE_APPROX",
                            trajectory_points=((src_cell[0] + 0.5, src_cell[1] + 0.5), (mx + 0.5, my + 0.5)),
                        ),
                        group="chimney",
                    )

    # Evaluate Stage 3 jumps per region (+ LedgeGrab, PoleLeap, wall mounts & ballistic CATCH_WALL).
    for src_reg, reg in sorted(topology.regions.items()):
        src_node = ("region", src_reg)

        def try_captures(origin, pose_match, facing_match):
            for ((pose_k, fac_k), off), caps in motion_index.capture_prefixes.items():
                if pose_k != pose_match or fac_k != facing_match:
                    continue
                dx, dy = off
                target_cell = (origin[0] + dx, origin[1] + dy)
                is_beam_or_corr = target_cell in (
                    topology.beam_v_cells | topology.beam_h_cells | topology.corridor_v_cells
                )
                portal_slot = ceiling_portals.get(target_cell)
                if not is_beam_or_corr and portal_slot is None:
                    continue
                if portal_slot is not None:
                    dst_node = ("portal_in", portal_slot)
                else:
                    dst_reg = topology.cell_region.get(target_cell)
                    if dst_reg is None or dst_reg == src_reg:
                        continue
                    dst_node = ("region", dst_reg)
                if (src_node, dst_node, 0, "default") in best_edges:
                    continue
                for cap in caps:
                    if cap.family_id.startswith("stand_run_jump"):
                        d_dir = -1 if cap.family_id.endswith("left") else 1
                        if not has_runup(origin, d_dir):
                            continue
                    chk = check_sweep(geometry, origin, cap.sweep, water)
                    if chk.reason or (chk.hazards and not allow_hazard):
                        continue
                    start_m = _horizontal_support_margin(geometry, origin, cap.trajectory.pre_launch.hips, profile.chunk1_rad)
                    if start_m is None:
                        continue
                    trav_type = "ballistic_portal_enter" if portal_slot is not None else "ballistic_beam_grab"
                    record_edge(
                        HybridEdge(
                            source_node=src_node,
                            target_node=dst_node,
                            source_cell=origin,
                            target_cell=target_cell,
                            traversal_type=trav_type,
                            direction="up" if dx == 0 else ("right" if dx > 0 else "left"),
                            evidence_source="calibrated_motion_model",
                            confidence="robust" if start_m >= WIDE_MARGIN_WORLD else "critical",
                            action=cap.family_id,
                            margin_status="ROBUST_CANDIDATE" if start_m >= WIDE_MARGIN_WORLD else "CRITICAL",
                            min_margin_world=round(start_m, 3),
                            requires_runup=cap.family_id.startswith("stand_run_jump"),
                            trajectory_points=_trajectory_points(origin, cap.trajectory, cap.tick),
                        )
                    )
                    break

        def try_wall_catches(origin, pose_match, facing_match):
            if not (rules.enable_single_wall_jump or rules.enable_chimney_wall_jump):
                return
            for wc in motion_index.jump_wall_catches.get((pose_match, facing_match), ()):
                if wc.action_id.startswith("stand_run_jump") and not has_runup(origin, wc.facing):
                    continue
                air_cell = (origin[0] + wc.air_offset[0], origin[1] + wc.air_offset[1])
                if not valid_wall_anchor(wc.caught_side, *air_cell):
                    continue
                chk = check_sweep(geometry, origin, wc.sweep, water)
                if chk.reason or (chk.hazards and not allow_hazard):
                    continue
                start_m = _horizontal_support_margin(geometry, origin, wc.trajectory.pre_launch.hips, profile.chunk1_rad)
                if start_m is None:
                    continue
                trav_t = "throw_wall_catch" if wc.resources.required > 0 else "ballistic_wall_catch"
                seed_wall(
                    src_node, origin, wc.caught_side, air_cell, trav_t, wc.action_id,
                    resources=wc.resources, throwables=wc.throwables, throw_window=wc.throw_window,
                    traj_pts=_trajectory_points(origin, wc.trajectory, wc.tick),
                )

        # 1) Stand jumps, LedgeGrab, mid-air captures, and wall mounts/catches from flat stand anchors.
        for origin in reg.stand_anchors:
            if valid_flat_rest(origin, STAND, 0) is None:
                continue
            for (dx, dy), fam in zero_families.get((STAND, 0), ()):
                try_family_landing(
                    src_reg, origin, fam, dx, dy, variant_prefixes_map=pre.variant_prefixes
                )
            for direction in (-1, 1):
                if has_runup(origin, direction):
                    fam = motion_index.run_jump_variants[direction]
                    for dx, dy in motion_index.run_jump_offsets[direction]:
                        try_family_landing(
                            src_reg, origin, fam, dx, dy,
                            variant_prefixes_map=motion_index.run_jump_prefixes,
                            requires_runup=True,
                        )
            try_captures(origin, STAND, 0)
            try_wall_catches(origin, STAND, 0)

            # LedgeGrab: 3-tile high SOLID wall edge onto (ox + dx, oy + 3).
            if rules.enable_ledge_grab:
                ox, oy = origin
                if (
                    (ox, oy + 1) in topology.passable_cells
                    and (ox, oy + 2) in topology.passable_cells
                    and (ox, oy + 3) in topology.passable_cells
                ):
                    for dx in (-1, 1):
                        if not is_solid(ox + dx, oy + 2) or is_solid(ox - dx, oy + 2):
                            continue
                        target_cell = (ox + dx, oy + 3)
                        dst_reg = topology.cell_region.get(target_cell)
                        if dst_reg is None or dst_reg == src_reg:
                            continue
                        if (src_node, ("region", dst_reg), 0, "default") in best_edges:
                            continue
                        sweep, traj, apex_tick = motion_index.ledge_grab_templates[dx]
                        chk = check_sweep(geometry, origin, sweep, water)
                        if chk.reason or (chk.hazards and not allow_hazard):
                            continue
                        rest = valid_flat_rest(target_cell, CRAWL, dx) or valid_flat_rest(target_cell, STAND, 0)
                        if rest is None:
                            continue
                        apex_f = traj.frames[apex_tick]
                        rest_world = _stationary(
                            (rest.head[0] + dx * TILE, rest.head[1] + 3 * TILE),
                            (rest.hips[0] + dx * TILE, rest.hips[1] + 3 * TILE),
                        )
                        # Pull vertically clear of the wall lip before shifting horizontally onto the ledge top.
                        mid_head = (apex_f.head[0], rest_world.head[1])
                        mid_hips = (apex_f.hips[0], rest_world.hips[1])
                        pull_sweep = make_sweep(
                            (
                                (apex_f.head, mid_head, profile.chunk0_rad, None),
                                (mid_head, rest_world.head, profile.chunk0_rad, None),
                                (apex_f.hips, mid_hips, profile.chunk1_rad, None),
                                (mid_hips, rest_world.hips, profile.chunk1_rad, None),
                            )
                        )
                        settled = check_sweep(geometry, origin, pull_sweep, water)
                        if settled.reason or (settled.hazards and not allow_hazard):
                            continue
                        record_edge(
                            HybridEdge(
                                source_node=src_node,
                                target_node=("region", dst_reg),
                                source_cell=origin,
                                target_cell=target_cell,
                                traversal_type="ledge_grab",
                                direction="right" if dx > 0 else "left",
                                evidence_source="source_sim_approximation",
                                confidence="source_approximation",
                                action="stand_jump_ledge_grab",
                                margin_status="SOURCE_APPROX",
                                trajectory_points=_trajectory_points(origin, traj, apex_tick)
                                + ((ox + dx + 0.5, oy + 3.5),),
                            )
                        )

            # Standing wall mount (jump straight up beside adjacent SOLID wall).
            if rules.enable_single_wall_jump or rules.enable_chimney_wall_jump:
                ox, oy = origin
                for wy in (oy, oy + 1):
                    if wy == oy + 1 and (ox, oy + 2) not in topology.passable_cells:
                        continue
                    for side in ("WALL_L", "WALL_R"):
                        if valid_wall_anchor(side, ox, wy):
                            seed_wall(
                                src_node, origin, side, (ox, wy), "wall_mount", "jump_to_wall",
                                traj_pts=((ox + 0.5, oy + 0.5), (ox + 0.5, wy + 0.8)),
                            )

        # 2) Crouch jumps, pounces, mid-air captures, and throw-pounces from flat crawl anchors.
        for origin in reg.crawl_anchors:
            for facing in (-1, 1):
                if valid_flat_rest(origin, CRAWL, facing) is None:
                    continue
                for (dx, dy), fam in zero_families.get((CRAWL, facing), ()):
                    try_family_landing(
                        src_reg, origin, fam, dx, dy, variant_prefixes_map=pre.variant_prefixes
                    )
                try_captures(origin, CRAWL, facing)
                try_wall_catches(origin, CRAWL, facing)
                for (dx, dy), fam in throw_families.get((CRAWL, facing), ()):
                    try_family_landing(
                        src_reg, origin, fam, dx, dy, variant_prefixes_map=pre.variant_prefixes
                    )

        # 3) Vertical beams / corridors -> PoleLeap and adjacent wall mounts.
        if rules.enable_pole_leap or rules.enable_single_wall_jump or rules.enable_chimney_wall_jump:
            for origin in reg.beam_anchors + reg.corridor_anchors:
                bx, by = origin
                if rules.enable_single_wall_jump or rules.enable_chimney_wall_jump:
                    for side in ("WALL_L", "WALL_R"):
                        if valid_wall_anchor(side, bx, by):
                            seed_wall(src_node, origin, side, origin, "wall_mount", "beam_to_wall")
                if rules.enable_pole_leap and origin in topology.beam_v_cells and (bx, by + 1) in topology.passable_cells:
                    for facing in (-1, 1):
                        for item in motion_index.pole_leap_landings[facing]:
                            try_action_landing(src_node, origin, item, "pole_leap", src_reg_exclude=src_reg)
                        for cap in motion_index.pole_leap_captures[facing]:
                            try_action_capture(
                                src_node, origin, cap, "pole_leap_beam_grab", "pole_leap_portal_enter",
                                src_reg_exclude=src_reg,
                            )
                        if rules.enable_single_wall_jump or rules.enable_chimney_wall_jump:
                            for wc in motion_index.pole_leap_wall_catches[facing]:
                                air_cell = (bx + wc.air_offset[0], by + wc.air_offset[1])
                                if valid_wall_anchor(wc.caught_side, *air_cell):
                                    chk = check_sweep(geometry, origin, wc.sweep, water)
                                    if not chk.reason and (allow_hazard or not chk.hazards):
                                        seed_wall(
                                            src_node, origin, wc.caught_side, air_cell,
                                            "pole_leap_wall_catch", wc.action_id,
                                            traj_pts=_trajectory_points(origin, wc.trajectory, wc.tick),
                                        )

    # Expand reachable single WallJump edges (including active Chimney wall-exit rows).
    if rules.enable_single_wall_jump:
        chimneys_by_id = {ch.shaft_id: ch for ch in topology.chimneys}
        enqueued_chimneys = set()

        def enqueue_chimney_walls(shaft_id):
            if shaft_id in enqueued_chimneys:
                return
            enqueued_chimneys.add(shaft_id)
            ch = chimneys_by_id.get(shaft_id)
            if ch is None:
                return
            ch_node = ("chimney", shaft_id)
            for cy in range(ch.y_bot, ch.y_top):
                near_top = cy >= ch.y_top - 2
                left_open_opp = any(not is_solid(ch.right_wall_x, yy) for yy in range(cy, min(ch.y_top + 2, cy + 4)))
                right_open_opp = any(not is_solid(ch.left_wall_x, yy) for yy in range(cy, min(ch.y_top + 2, cy + 4)))
                if near_top or left_open_opp:
                    wx = ch.left_wall_x + 1
                    if valid_wall_anchor("WALL_L", wx, cy):
                        w_node = ("wall", "WALL_L", wx, cy)
                        record_edge(
                            HybridEdge(
                                source_node=ch_node,
                                target_node=w_node,
                                source_cell=(wx, cy),
                                target_cell=(wx, cy),
                                traversal_type="chimney_wall_jump",
                                direction="up",
                                evidence_source="source_sim_approximation",
                                confidence="source_approximation",
                                action=f"chimney_w{ch.width_tiles}",
                                margin_status="SOURCE_APPROX",
                            ),
                            group="chimney",
                        )
                        if w_node not in seeded_walls:
                            seeded_walls.add(w_node)
                            wall_queue.append(w_node)
                if near_top or right_open_opp:
                    wx = ch.right_wall_x - 1
                    if valid_wall_anchor("WALL_R", wx, cy):
                        w_node = ("wall", "WALL_R", wx, cy)
                        record_edge(
                            HybridEdge(
                                source_node=ch_node,
                                target_node=w_node,
                                source_cell=(wx, cy),
                                target_cell=(wx, cy),
                                traversal_type="chimney_wall_jump",
                                direction="up",
                                evidence_source="source_sim_approximation",
                                confidence="source_approximation",
                                action=f"chimney_w{ch.width_tiles}",
                                margin_status="SOURCE_APPROX",
                            ),
                            group="chimney",
                        )
                        if w_node not in seeded_walls:
                            seeded_walls.add(w_node)
                            wall_queue.append(w_node)

        for sid in list(activated_chimneys):
            enqueue_chimney_walls(sid)

        while wall_queue:
            w_node = wall_queue.popleft()
            _, side, wx, wy = w_node
            facing = 1 if side == "WALL_L" else -1
            origin = (wx, wy)
            for item in motion_index.wall_jump_landings[facing]:
                try_action_landing(w_node, origin, item, "wall_jump")
            for cap in motion_index.wall_jump_captures[facing]:
                try_action_capture(w_node, origin, cap, "wall_jump_beam_grab", "wall_jump_portal_enter")
            for wc in motion_index.wall_jump_wall_catches[facing]:
                air2 = (wx + wc.air_offset[0], wy + wc.air_offset[1])
                w_tx, w_ty = wx + wc.wall_offset[0], wy + wc.wall_offset[1]
                chk = None
                # Opposite-wall upper-half LedgeGrab onto (w_tx, w_ty + 1).
                local_in_tile = wc.head_y_local - floor(wc.head_y_local / TILE) * TILE
                if (
                    local_in_tile >= 8.0
                    and is_solid(w_tx, w_ty)
                    and not is_solid(air2[0] - facing, w_ty)
                    and not is_solid(air2[0], w_ty - 2)
                    and (top_reg := topology.cell_region.get((w_tx, w_ty + 1))) is not None
                ):
                    chk = check_sweep(geometry, origin, wc.sweep, water)
                    if not chk.reason and (allow_hazard or not chk.hazards):
                        record_edge(
                            HybridEdge(
                                source_node=w_node,
                                target_node=("region", top_reg),
                                source_cell=origin,
                                target_cell=(w_tx, w_ty + 1),
                                traversal_type="wall_jump_ledge_grab",
                                direction="right" if facing > 0 else "left",
                                evidence_source="source_sim_approximation",
                                confidence="source_approximation",
                                action=f"{wc.action_id}_ledge",
                                margin_status="SOURCE_APPROX",
                                trajectory_points=_trajectory_points(origin, wc.trajectory, wc.tick)
                                + ((w_tx + 0.5, w_ty + 1.5),),
                            )
                        )
                # Catch opposite wall for chained WallJump or entering a ChimneyShaft.
                if valid_wall_anchor(wc.caught_side, *air2):
                    if chk is None:
                        chk = check_sweep(geometry, origin, wc.sweep, water)
                    if not chk.reason and (allow_hazard or not chk.hazards):
                        seed_wall(
                            w_node, origin, wc.caught_side, air2, "wall_jump_catch", wc.action_id,
                            traj_pts=_trajectory_points(origin, wc.trajectory, wc.tick),
                        )
            for sid in list(activated_chimneys):
                if sid not in enqueued_chimneys:
                    enqueue_chimney_walls(sid)

    best_jump = list(best_edges.values())

    # Identify sample unbridged breakpoints between distinct regions that remain separated across open space.
    connected_pairs = {(e.source_node[1], e.target_node[1]) for e in best_jump if e.source_node[0] == "region" and e.target_node[0] == "region"}
    for s_reg, d_reg, _, _, _ in topology.directed_drops:
        connected_pairs.add((s_reg, d_reg))
    for r1_id, r1 in sorted(topology.regions.items()):
        anchors1 = r1.stand_anchors or r1.crawl_anchors
        if not anchors1:
            continue
        ax, ay = anchors1[-1]
        for r2_id, r2 in sorted(topology.regions.items()):
            if r1_id == r2_id or (r1_id, r2_id) in connected_pairs:
                continue
            anchors2 = r2.stand_anchors or r2.crawl_anchors or r2.beam_anchors
            if not anchors2:
                continue
            best_dist = None
            best_pair = None
            for bx, by in anchors2[:8]:
                if abs(bx - ax) <= 14 and -4 <= by - ay <= 6:
                    dist = (bx - ax) ** 2 + (by - ay) ** 2
                    if best_dist is None or dist < best_dist:
                        best_dist = dist
                        best_pair = ((ax, ay), (bx, by))
            if best_pair is not None:
                p1, p2 = best_pair
                kind = "upward_climb_gap" if p2[1] - p1[1] >= 2 else "horizontal_gap_or_cliff"
                breakpoints.append({
                    "source_region": r1_id,
                    "target_region": r2_id,
                    "source_cell": list(p1),
                    "target_cell": list(p2),
                    "kind": kind,
                })
                if len(breakpoints) >= 12:
                    break
        if len(breakpoints) >= 12:
            break

    return best_jump, breakpoints


def _reconstruct_cell_path(topology, start_cell, end_cell):
    """Find shortest ordinary cell-level path inside a single OrdinaryRegion."""
    if start_cell == end_cell:
        return []
    queue = [(start_cell, [])]
    seen = {start_cell}
    idx = 0
    while idx < len(queue):
        cur, path = queue[idx]
        idx += 1
        for edge in topology.undirected_adj.get(cur, ()):
            if edge.target in seen:
                continue
            nxt_path = [*path, edge]
            if edge.target == end_cell:
                return nxt_path
            seen.add(edge.target)
            queue.append((edge.target, nxt_path))
    return []


class HybridRoomSolver:
    """Stage 4: Solves room exit pairs across pure topology, +jump, and +throw evidence tiers."""

    def __init__(self, geometry, water, motion_index, *, allow_hazard=False, rules=DEFAULT_RULES):
        self.geometry = geometry
        self.water = water
        self.motion_index = motion_index
        self.allow_hazard = allow_hazard
        self.rules = rules
        self.topology = extract_topology(geometry, water=water, allow_hazard=allow_hazard, rules=rules)
        self.isolation = Isolation(geometry)

    def solve(self, exits, case):
        water, nonstandard, prerequisites = case
        active = [ex for ex in exits if ex.status == "exported"]
        distinct_mouths = Counter(ex.portal for ex in active if ex.portal)
        portal_targets = {ex.portal for ex in active if distinct_mouths[ex.portal] == 1}

        attachments = attach_portals(self.geometry, self.topology, active)
        ballistic_edges, breakpoints = _find_ballistic_edges(
            self.geometry, self.topology, attachments, self.motion_index, rules=self.rules
        )

        # Build region-level adjacency graph.
        # Nodes: ("portal_out", slot), ("portal_in", slot), ("region", reg_id)
        adj = defaultdict(list)
        for slot, pa in attachments.items():
            for reg, (anchor, cells, drops) in pa.exit_regions.items():
                adj["portal_out", slot].append(
                    HybridEdge(
                        source_node=("portal_out", slot),
                        target_node=("region", reg),
                        source_cell=pa.mouth,
                        target_cell=anchor,
                        traversal_type="portal_exit",
                        direction="out",
                        evidence_source="geometric_topology_inference",
                        confidence="topology_local",
                        action="shortcut_exit",
                        drop_tiles=drops,
                        trajectory_points=tuple((c[0] + 0.5, c[1] + 0.5) for c in cells),
                    )
                )
            for reg, (anchor, cells, drops) in pa.entry_regions.items():
                adj["region", reg].append(
                    HybridEdge(
                        source_node=("region", reg),
                        target_node=("portal_in", slot),
                        source_cell=anchor,
                        target_cell=pa.mouth,
                        traversal_type="portal_entry",
                        direction="in",
                        evidence_source="geometric_topology_inference",
                        confidence="topology_local",
                        action="shortcut_enter",
                        drop_tiles=drops,
                        trajectory_points=tuple((c[0] + 0.5, c[1] + 0.5) for c in cells),
                    )
                )

        for src_reg, dst_reg, src_cell, dst_cell, drop_tiles in self.topology.directed_drops:
            adj["region", src_reg].append(
                HybridEdge(
                    source_node=("region", src_reg),
                    target_node=("region", dst_reg),
                    source_cell=src_cell,
                    target_cell=dst_cell,
                    traversal_type="directed_drop",
                    direction="down",
                    evidence_source="geometric_topology_inference",
                    confidence="topology_drop",
                    action="directed_drop",
                    drop_tiles=drop_tiles,
                    trajectory_points=((src_cell[0] + 0.5, src_cell[1] + 0.5), (dst_cell[0] + 0.5, dst_cell[1] + 0.5)),
                )
            )

        for edge in ballistic_edges:
            adj[edge.source_node].append(edge)

        def dijkstra(start_slot, *, allow_jump, budget):
            start_node = ("portal_out", start_slot)
            best = {(start_node, budget): (0, 0, 0, 0)}
            parents = {(start_node, budget): None}
            heap = [(0, 0, 0, 0, 0, start_node, budget)]
            seq = 1
            found = {}
            while heap:
                throws_u, jumps_u, crits_u, steps_u, _, node, rem = heapq.heappop(heap)
                visit = (node, rem)
                if (throws_u, jumps_u, crits_u, steps_u) > best.get(visit, (999999, 999999, 999999, 999999)):
                    continue
                if node[0] == "portal_in" and node[1] != start_slot and node[1] not in found:
                    found[node[1]] = visit
                for edge in adj.get(node, ()):
                    is_ballistic = edge.traversal_type not in (
                        "portal_exit",
                        "portal_entry",
                        "directed_drop",
                    )
                    if is_ballistic and not allow_jump:
                        continue
                    if rem < edge.resources.required:
                        continue
                    next_rem = rem - edge.resources.consumed
                    next_visit = (edge.target_node, next_rem)
                    cost = (
                        throws_u + edge.resources.consumed,
                        jumps_u + (1 if is_ballistic else 0),
                        crits_u + (1 if edge.margin_status == "CRITICAL" else 0),
                        steps_u + 1,
                    )
                    if cost < best.get(next_visit, (999999, 999999, 999999, 999999)):
                        best[next_visit] = cost
                        parents[next_visit] = (visit, edge)
                        heapq.heappush(heap, (*cost, seq, edge.target_node, next_rem))
                        seq += 1
            out = {}
            for dst_slot, target_visit in found.items():
                path = []
                cur = target_visit
                while parents[cur] is not None:
                    cur, edge = parents[cur]
                    path.append(edge)
                out[dst_slot] = path[::-1]
            return out

        # Solve 3 progressive tiers per active source portal when standard environment holds.
        tier_paths = {}
        if not nonstandard:
            for a in active:
                if not a.portal or distinct_mouths[a.portal] != 1:
                    continue
                pa = attachments.get(a.slot)
                if not pa or not pa.exit_regions:
                    continue
                p_topo = dijkstra(a.slot, allow_jump=False, budget=0)
                p_jump = dijkstra(a.slot, allow_jump=True, budget=0)
                p_throw = dijkstra(a.slot, allow_jump=True, budget=2)
                tier_paths[a.slot] = (p_topo, p_jump, p_throw)

        pairs = []
        for a in active:
            start = a.portal
            pa_a = attachments.get(a.slot)
            for b in active:
                if a.slot == b.slot:
                    continue
                end = b.portal
                pa_b = attachments.get(b.slot)
                base = {
                    "from_slot": a.slot,
                    "to_slot": b.slot,
                    "portal_attach": {
                        "exit_attached": bool(pa_a and pa_a.exit_regions),
                        "entry_attached": bool(pa_b and pa_b.entry_regions),
                        "exit_reason": pa_a.exit_reason if pa_a else "exit_mapping_unresolved",
                        "entry_reason": pa_b.entry_reason if pa_b else "exit_mapping_unresolved",
                    },
                }
                if start is None or end is None:
                    pairs.append({
                        **base,
                        "hybrid_status": "UNKNOWN",
                        "hybrid_tier": "unknown",
                        "reason": "exit_mapping_unresolved",
                    })
                    continue
                if start not in portal_targets or end not in portal_targets:
                    pairs.append({
                        **base,
                        "hybrid_status": "UNKNOWN",
                        "hybrid_tier": "unknown",
                        "reason": "shared_portal_identity_unresolved",
                    })
                    continue

                p_topo, p_jump, p_throw = tier_paths.get(a.slot, ({}, {}, {}))
                w_topo = p_topo.get(b.slot)
                w_jump = p_jump.get(b.slot)
                w_throw = p_throw.get(b.slot)

                chosen_tier = None
                chosen_path = None
                if w_topo is not None:
                    chosen_tier = "pure_topology"
                    chosen_path = w_topo
                elif w_jump is not None:
                    chosen_tier = "topology_plus_jump"
                    chosen_path = w_jump
                elif w_throw is not None:
                    chosen_tier = "topology_plus_throw"
                    chosen_path = w_throw

                if chosen_path is not None:
                    used = needed = 0
                    throw_seqs = []
                    critical_edges = []
                    sources_used = set()
                    expanded_edges = []
                    for i, edge in enumerate(chosen_path):
                        # Insert intra-region ordinary path summary between consecutive edges if cells differ.
                        if i > 0:
                            prev_target_cell = chosen_path[i - 1].target_cell
                            if prev_target_cell != edge.source_cell and edge.source_node[0] == "region":
                                intra = _reconstruct_cell_path(self.topology, prev_target_cell, edge.source_cell)
                                if intra:
                                    sources_used.add("geometric_topology_inference")
                                    expanded_edges.append({
                                        "source_cell": list(prev_target_cell),
                                        "target_cell": list(edge.source_cell),
                                        "traversal_type": "ordinary_geometry",
                                        "direction": "mixed",
                                        "evidence_source": "geometric_topology_inference",
                                        "confidence": "topology_region",
                                        "action": "+".join(sorted({e.kind for e in intra})),
                                        "step_count": len(intra),
                                        "required_items": [],
                                        "margin_status": "TOPOLOGY_RULE",
                                        "min_margin_world": None,
                                    })
                        needed = max(needed, used + edge.resources.required)
                        used += edge.resources.consumed
                        sources_used.add(edge.evidence_source)
                        if edge.throwables:
                            throw_seqs.append({
                                "action": edge.action,
                                "throwables": list(edge.throwables),
                                "throw_window": [list(w) for w in edge.throw_window],
                            })
                        if edge.margin_status == "CRITICAL":
                            critical_edges.append({
                                "action": edge.action,
                                "accepted_variants": edge.accepted_variants,
                                "total_variants": edge.total_variants,
                                "min_margin_world": edge.min_margin_world,
                            })
                        expanded_edges.append({
                            "source_cell": list(edge.source_cell),
                            "target_cell": list(edge.target_cell),
                            "traversal_type": edge.traversal_type,
                            "direction": edge.direction,
                            "evidence_source": edge.evidence_source,
                            "confidence": edge.confidence,
                            "action": edge.action,
                            "required_items": list(edge.throwables),
                            "margin_status": edge.margin_status,
                            "min_margin_world": edge.min_margin_world,
                            "drop_tiles": edge.drop_tiles,
                            "trajectory_points": [list(pt) for pt in edge.trajectory_points],
                        })
                    conditions = {}
                    if needed:
                        conditions["initial_throwables"] = needed
                        conditions["throwable_sequences"] = throw_seqs
                    if prerequisites:
                        conditions["assume_standard_environment"] = list(prerequisites)
                    status = "CONDITIONAL" if conditions else "REACHABLE"
                    pairs.append({
                        **base,
                        "hybrid_status": status,
                        "hybrid_tier": chosen_tier,
                        "tier_reach": {
                            "pure_topology": w_topo is not None,
                            "topology_plus_jump": w_jump is not None,
                            "topology_plus_throw": w_throw is not None,
                        },
                        "evidence_sources": sorted(sources_used),
                        "conditions": conditions,
                        "throwables_consumed": used,
                        "critical_edges": critical_edges,
                        "path": expanded_edges,
                    })
                elif not nonstandard and (proof := self.isolation.evidence(start.cell, end.cell)):
                    pairs.append({
                        **base,
                        "hybrid_status": "BLOCKED",
                        "hybrid_tier": "evidenced_blocked",
                        "evidence_sources": ["evidenced_blocked"],
                        "proof": proof,
                    })
                else:
                    reason = "no_hybrid_path"
                    if nonstandard:
                        reason = "nonstandard_environment"
                    elif not (pa_a and pa_a.exit_regions) or not (pa_b and pa_b.entry_regions):
                        reason = (
                            pa_a.exit_reason
                            if not (pa_a and pa_a.exit_regions) and pa_a and pa_a.exit_reason
                            else pa_b.entry_reason
                            if pa_b and pa_b.entry_reason
                            else "portal_approach_out_of_model"
                        )
                    elif water != -1:
                        reason = "water_model_missing"
                    elif prerequisites:
                        reason = "no_hybrid_path_with_env_assumptions"
                    pairs.append({
                        **base,
                        "hybrid_status": "UNKNOWN",
                        "hybrid_tier": "unknown",
                        "evidence_sources": ["unknown"],
                        "reason": reason,
                    })

        return {
            "attachments": attachments,
            "ballistic_edges": ballistic_edges,
            "breakpoints": breakpoints,
            "pairs": pairs,
        }


def render_hybrid_diagnostic_svg(room, geometry, portal_audit, solver, solved):
    """Stage 8: Overlay ordinary regions, portal attachments, drops, jumps, and breakpoints on svg_room."""
    h = geometry.height
    w = geometry.width
    base = svg_room(room, portal_audit["shortcuts"])
    overlays = []
    palette = (
        "#4ea8de", "#52b788", "#e9c46a", "#f4a261",
        "#9b5de5", "#00bbf9", "#8ac926", "#ff758f",
    )

    # 1. Ordinary regions overlay.
    overlays.append('<g data-layer="ordinary-regions" opacity="0.28">')
    for rid, reg in sorted(solver.topology.regions.items()):
        color = palette[(rid - 1) % len(palette)]
        rects = "".join(
            f'<rect x="{x}" y="{h - y - 1}" width="1" height="1" fill="{color}"/>'
            for x, y in sorted(reg.cells)
        )
        overlays.append(f'<g data-region="{rid}"><title>Region {rid} ({len(reg.cells)} cells)</title>{rects}</g>')
    overlays.append("</g>")

    # 1b. Chimney opposing-wall climb channels (W=2..4).
    if solver.topology.chimneys:
        overlays.append('<g data-layer="chimney-shafts">')
        for ch in solver.topology.chimneys:
            y_svg = h - ch.y_top - 1
            h_svg = ch.y_top - ch.y_bot + 1
            overlays.append(
                f'<rect x="{ch.left_wall_x + 1}" y="{y_svg}" width="{ch.width_tiles}" height="{h_svg}" '
                f'fill="#ff9f1c" fill-opacity="0.16" stroke="#ff9f1c" stroke-width="0.12" stroke-dasharray="0.25 0.15">'
                f'<title>Chimney #{ch.shaft_id} W={ch.width_tiles}t H={h_svg}t</title></rect>'
            )
        overlays.append("</g>")

    # 2. Directed drops.
    overlays.append('<g data-layer="directed-drops" fill="none" stroke="#ffbe0b" stroke-width="0.12" stroke-dasharray="0.25 0.15">')
    for s_reg, d_reg, sc, dc, drops in solver.topology.directed_drops:
        overlays.append(
            f'<line x1="{sc[0] + 0.5}" y1="{h - sc[1] - 0.5}" x2="{dc[0] + 0.5}" y2="{h - dc[1] - 0.5}">'
            f'<title>Drop R{s_reg} -&gt; R{d_reg} ({drops} tiles)</title></line>'
        )
    overlays.append("</g>")

    # 3. Portal attachments.
    overlays.append('<g data-layer="portal-links">')
    for slot, pa in sorted(solved["attachments"].items()):
        mx, my = pa.mouth[0] + 0.5, h - pa.mouth[1] - 0.5
        for reg, (anc, _, _) in pa.exit_regions.items():
            overlays.append(
                f'<line x1="{mx}" y1="{my}" x2="{anc[0] + 0.5}" y2="{h - anc[1] - 0.5}" '
                f'stroke="#6fe0ba" stroke-width="0.16"><title>Exit slot {slot} -&gt; R{reg}</title></line>'
            )
        for reg, (anc, _, _) in pa.entry_regions.items():
            overlays.append(
                f'<line x1="{anc[0] + 0.5}" y1="{h - anc[1] - 0.5}" x2="{mx}" y2="{my}" '
                f'stroke="#48cae4" stroke-width="0.12" stroke-dasharray="0.2 0.1"><title>R{reg} -&gt; Entry slot {slot}</title></line>'
            )
        if not pa.exit_regions or not pa.entry_regions:
            overlays.append(
                f'<circle cx="{mx}" cy="{my}" r="0.45" fill="none" stroke="#ff4d6d" stroke-width="0.14">'
                f'<title>Slot {slot} unattached: exit={pa.exit_reason}, entry={pa.entry_reason}</title></circle>'
            )
    overlays.append("</g>")

    # 4. Verified ballistic trajectories.
    overlays.append('<g data-layer="ballistic-trajectories" fill="none">')
    for edge in solved["ballistic_edges"]:
        if not edge.trajectory_points:
            continue
        pts = " ".join(f"{px},{h - py}" for px, py in edge.trajectory_points)
        if edge.resources.required > 0:
            color = "#c77dff"
        elif edge.margin_status == "CRITICAL":
            color = "#ffd166"
        else:
            color = "#5ef28c"
        overlays.append(
            f'<polyline points="{pts}" stroke="{color}" stroke-width="0.16" opacity="0.9">'
            f'<title>{escape(edge.action)} ({edge.margin_status}, margin={edge.min_margin_world})</title></polyline>'
        )
    overlays.append("</g>")

    # 5. Unbridged breakpoints.
    overlays.append('<g data-layer="breakpoints" fill="none" stroke="#ff595e" stroke-width="0.12" stroke-dasharray="0.3 0.2">')
    for bp in solved["breakpoints"]:
        sc, tc = bp["source_cell"], bp["target_cell"]
        overlays.append(
            f'<line x1="{sc[0] + 0.5}" y1="{h - sc[1] - 0.5}" x2="{tc[0] + 0.5}" y2="{h - tc[1] - 0.5}">'
            f'<title>Breakpoint R{bp["source_region"]} -&gt; R{bp["target_region"]}: {bp["kind"]}</title></line>'
        )
    overlays.append("</g>")

    # Compact header banner.
    summary = Counter(p["hybrid_tier"] for p in solved["pairs"])
    label = (
        f'{room.instance["map_id"]}/{room.instance["region"]}/{room.instance["room"]} | '
        f'regions={len(solver.topology.regions)} drops={len(solver.topology.directed_drops)} '
        f'jumps={len(solved["ballistic_edges"])} pairs={dict(summary)}'
    )
    overlays.append(
        f'<text x="0.6" y="1.2" font-family="monospace" font-size="0.85" fill="#e6f1f5">{escape(label)}</text>'
    )
    return base.replace("</svg>", "\n".join(overlays) + "\n</svg>")


def _init_hybrid_worker(dataset_dir, actions_path, allow_hazard, rules=DEFAULT_RULES):
    dataset = Dataset(dataset_dir)
    catalog = load_calibrated_actions(actions_path)
    motion_index = HybridMotionIndex(catalog)
    _WORKER_HYBRID.clear()
    _WORKER_HYBRID["dataset"] = dataset
    _WORKER_HYBRID["catalog"] = catalog
    _WORKER_HYBRID["motion_index"] = motion_index
    _WORKER_HYBRID["allow_hazard"] = allow_hazard
    _WORKER_HYBRID["rules"] = rules


def _process_hybrid_terrain(task):
    digest, room_keys = task
    started = perf_counter()
    dataset = _WORKER_HYBRID["dataset"]
    motion_index = _WORKER_HYBRID["motion_index"]
    allow_hazard = _WORKER_HYBRID["allow_hazard"]
    rules = _WORKER_HYBRID.get("rules", DEFAULT_RULES)
    capture_notes = motion_index.catalog.capture_notes

    terrain = dataset.terrain(digest)
    geometry = extract(terrain)
    exit_count = sum(pipe["kind"] == "exit" for pipe in terrain["shortcuts"])
    topology_pairs = len(room_keys) * exit_count * (exit_count - 1)

    solvers = {}
    results = {}
    room_rows = []
    pair_rows = []
    reuse = Counter()

    for key in room_keys:
        inst = dataset.rooms[key]
        room = Room(
            inst,
            terrain,
            dataset.manifest["room_assets"][inst["room_asset"]],
            dataset.manifest["settings"].get(inst["settings"]),
        )
        exits = exits_for(room)
        portal_audit = classify_portals(room, geometry, dataset.rooms)
        case = environment_case(room)
        water, nonstandard, unresolved = case
        identity = (case, tuple((ex.slot, ex.mouths) for ex in exits if ex.status == "exported"))
        if identity not in results:
            if len(identity[1]) < 2:
                solved_info = {
                    "pairs": [],
                    "exit_attach": (0, 0),
                    "entry_attach": (0, 0),
                    "regions": 0,
                    "drops": 0,
                    "jumps": 0,
                }
                reuse["skipped_fewer_than_two_exported_slots"] += 1
            else:
                if water not in solvers:
                    solvers[water] = HybridRoomSolver(
                        geometry, water, motion_index, allow_hazard=allow_hazard, rules=rules
                    )
                    reuse["graphs_built"] += 1
                else:
                    reuse["graph_cache_hits"] += 1
                solver = solvers[water]
                solved = solver.solve(exits, case)
                atts = solved["attachments"]
                exit_ok = sum(1 for pa in atts.values() if pa.exit_regions)
                entry_ok = sum(1 for pa in atts.values() if pa.entry_regions)
                solved_info = {
                    "pairs": solved["pairs"],
                    "exit_attach": (exit_ok, len(atts)),
                    "entry_attach": (entry_ok, len(atts)),
                    "regions": len(solver.topology.regions),
                    "drops": len(solver.topology.directed_drops),
                    "jumps": len(solved["ballistic_edges"]),
                }
                reuse["pair_solves"] += 1
            results[identity] = solved_info
        else:
            reuse["pair_cache_hits"] += 1
            solved_info = results[identity]

        env_issues = [*unresolved]
        if water != -1:
            env_issues.append("water_model_missing")
        if nonstandard:
            env_issues.append("nonstandard_environment")
        room_capture = {}
        if key == "white/SU/SU_A02":
            room_capture = {"observed_portal_traversal": capture_notes["su_a02_observed_traversal"]}
        elif key == "white/SU/SU_B07":
            room_capture = {"observed_throw_pounce_contact": capture_notes["su_b07_throw_pounce_contact"]}

        details = {
            "portals": [asdict(ex) for ex in exits],
            "portal_counts": dict(portal_audit["counts"]),
            "player_internal_passages": portal_audit["player_internal_passages"],
            "exit_attach": list(solved_info["exit_attach"]),
            "entry_attach": list(solved_info["entry_attach"]),
            "regions": solved_info["regions"],
            "drops": solved_info["drops"],
            "jumps": solved_info["jumps"],
            "issues": {"geometry": sorted(geometry.anomalies), "environment": env_issues, "source": inst["issues"]},
            "water_level_tile": water,
            "capture_evidence": room_capture,
        }
        room_rows.append((key, digest, json_bytes(details).decode("utf-8")))
        for pair in solved_info["pairs"]:
            pair_rows.append(
                (key, pair["from_slot"], pair["to_slot"], pair["hybrid_status"], json_bytes(pair).decode("utf-8"))
            )

    elapsed = perf_counter() - started
    return {
        "terrain": digest,
        "room_keys": room_keys,
        "elapsed_seconds": elapsed,
        "topology_pairs": topology_pairs,
        "room_rows": room_rows,
        "pair_rows": pair_rows,
        "reuse": dict(reuse),
    }


HYBRID_SCHEMA = """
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


def _build_hybrid_report(connection, catalog, metadata, *, elapsed_seconds, workers, slow_seconds, resume_hits):
    statuses = Counter(dict.fromkeys(STATUSES, 0))
    tiers = Counter(dict.fromkeys(HYBRID_TIERS, 0))
    tier_cum = Counter({"pure_topology": 0, "topology_plus_jump": 0, "topology_plus_throw": 0})
    unknown_reasons = Counter()
    blocked_proofs = Counter()
    evidence_usage = Counter()
    traversal_types = Counter()
    exit_attached = exit_total = 0
    entry_attached = entry_total = 0
    unique_terrain_stats = {"terrains_with_reachable": 0, "terrains_with_blocked": 0}
    seen_terrain_reach = set()
    seen_terrain_block = set()
    slow_terrains = []
    topology_pairs = 0
    reuse_totals = Counter()
    content = sha256()

    for terrain, elapsed, count, det_json in connection.execute(
        "SELECT terrain, elapsed_seconds, instance_count, details FROM completed_terrains ORDER BY terrain"
    ):
        det = json.loads(det_json)
        topology_pairs += det.get("topology_pairs", 0)
        reuse_totals.update(det.get("reuse", {}))
        if elapsed >= slow_seconds:
            slow_terrains.append({
                "terrain": terrain,
                "elapsed_seconds": round(elapsed, 3),
                "instance_count": count,
                "sample_rooms": det.get("sample_rooms", [])[:5],
            })

    for key, digest, det_json in connection.execute("SELECT room, terrain, details FROM rooms ORDER BY room").fetchall():
        details = json.loads(det_json)
        ex_ok, ex_tot = details.get("exit_attach", [0, 0])
        en_ok, en_tot = details.get("entry_attach", [0, 0])
        exit_attached += ex_ok
        exit_total += ex_tot
        entry_attached += en_ok
        entry_total += en_tot
        pairs = [
            json.loads(p_json)
            for p_json, in connection.execute("SELECT details FROM pairs WHERE room=? ORDER BY src, dst", (key,))
        ]
        content.update(json_bytes([key, digest, details, pairs]) + b"\n")
        for p in pairs:
            st = p["hybrid_status"]
            statuses[st] += 1
            tiers[p["hybrid_tier"]] += 1
            tr = p.get("tier_reach", {})
            for tk in ("pure_topology", "topology_plus_jump", "topology_plus_throw"):
                if tr.get(tk):
                    tier_cum[tk] += 1
            if st in ("REACHABLE", "CONDITIONAL"):
                seen_terrain_reach.add(digest)
            elif st == "BLOCKED":
                seen_terrain_block.add(digest)
                blocked_proofs[p["proof"]["reason"]] += 1
            elif st == "UNKNOWN":
                unknown_reasons[p["reason"]] += 1
            evidence_usage.update(p.get("evidence_sources", ()))
            for step in p.get("path", ()):
                traversal_types[step["traversal_type"]] += 1

    unique_terrain_stats["terrains_with_reachable"] = len(seen_terrain_reach)
    unique_terrain_stats["terrains_with_blocked"] = len(seen_terrain_block)
    result_sha = content.hexdigest()
    connection.execute(
        "INSERT OR REPLACE INTO metadata VALUES ('result_content_sha256', ?)",
        (json_bytes(result_sha).decode("utf-8"),),
    )

    total_pairs = sum(statuses.values())
    sample_rooms = {}
    for target in (
        "white/SU/SU_A02",
        "white/SU/SU_B07",
        "white/SU/SU_A34",
        "white/HI/HI_C04",
        "white/SI/SI_C04",
        "downpour-artificer/VS/VS_B08",
    ):
        row = connection.execute("SELECT terrain, details FROM rooms WHERE room=?", (target,)).fetchone()
        if row is not None:
            pairs = [
                json.loads(p_json)
                for p_json, in connection.execute(
                    "SELECT details FROM pairs WHERE room=? ORDER BY src, dst", (target,)
                )
            ]
            sample_rooms[target] = {"terrain_sha256": row[0], **json.loads(row[1]), "pairs": pairs}

    # Check known SU_A02 capture recall & VS_B08 blocked false-positive checks.
    su_a02 = sample_rooms.get("white/SU/SU_A02")
    su_a02_pair = next((p for p in su_a02["pairs"] if p["from_slot"] == 1 and p["to_slot"] == 0), None) if su_a02 else None
    vs_b08 = sample_rooms.get("downpour-artificer/VS/VS_B08")
    vs_b08_false_pos = 0
    if vs_b08:
        isolated_expected = {(0, 1), (0, 3), (1, 0), (1, 2), (2, 1), (2, 3), (3, 0), (3, 2)}
        vs_b08_false_pos = sum(
            1 for p in vs_b08["pairs"]
            if (p["from_slot"], p["to_slot"]) in isolated_expected and p["hybrid_status"] != "BLOCKED"
        )

    return {
        "metadata": {**metadata, "result_content_sha256": result_sha},
        "rules": metadata.get("rules", asdict(DEFAULT_RULES)),
        "counts": {
            "room_instances_selected": metadata["room_instances"],
            "unique_terrains_selected": metadata["unique_terrains"],
            "exported_slot_pairs": total_pairs,
            "phase0_directed_raw_exit_mouth_pairs": topology_pairs,
            "exit_attached": exit_attached,
            "exit_total": exit_total,
            "exit_attach_rate": round(exit_attached / exit_total, 4) if exit_total else 0.0,
            "entry_attached": entry_attached,
            "entry_total": entry_total,
            "entry_attach_rate": round(entry_attached / entry_total, 4) if entry_total else 0.0,
        },
        "statuses": dict(statuses),
        "hybrid_tiers": dict(tiers),
        "cumulative_reachability": {
            "pure_topology": {"pairs": tier_cum["pure_topology"], "rate": round(tier_cum["pure_topology"] / total_pairs, 4) if total_pairs else 0.0},
            "topology_plus_jump": {"pairs": tier_cum["topology_plus_jump"], "rate": round(tier_cum["topology_plus_jump"] / total_pairs, 4) if total_pairs else 0.0},
            "topology_plus_throw": {"pairs": tier_cum["topology_plus_throw"], "rate": round(tier_cum["topology_plus_throw"] / total_pairs, 4) if total_pairs else 0.0},
        },
        "unique_terrain_summary": unique_terrain_stats,
        "unknown_reasons": dict(unknown_reasons),
        "blocked_proofs": dict(blocked_proofs),
        "evidence_sources": dict(evidence_usage),
        "traversal_types": dict(traversal_types),
        "validation_checks": {
            "su_a02_slot_1_to_0_hybrid_status": su_a02_pair["hybrid_status"] if su_a02_pair else None,
            "su_a02_slot_1_to_0_tier": su_a02_pair["hybrid_tier"] if su_a02_pair else None,
            "vs_b08_isolated_false_positives": vs_b08_false_pos,
        },
        "sample_rooms": sample_rooms,
        "reuse": dict(reuse_totals),
        "runtime": {
            "workers": workers,
            "elapsed_seconds": round(elapsed_seconds, 3),
            "resume_skipped_terrains": resume_hits,
            "slow_threshold_seconds": slow_seconds,
            "slow_terrains": sorted(slow_terrains, key=lambda x: -x["elapsed_seconds"]),
        },
    }


ABLATION_PRESETS = {
    "baseline": BASELINE_RULES,
    "corridor_fix": TopologyRules(
        strict_corridor_v=True,
        enable_chimney_wall_jump=False,
        enable_single_wall_jump=False,
        enable_ledge_grab=False,
        enable_pole_leap=False,
    ),
    "plus_chimney": TopologyRules(
        strict_corridor_v=True,
        enable_chimney_wall_jump=True,
        enable_single_wall_jump=False,
        enable_ledge_grab=False,
        enable_pole_leap=False,
    ),
    "plus_wall_jump": TopologyRules(
        strict_corridor_v=True,
        enable_chimney_wall_jump=True,
        enable_single_wall_jump=True,
        enable_ledge_grab=False,
        enable_pole_leap=False,
    ),
    "plus_ledge_grab": TopologyRules(
        strict_corridor_v=True,
        enable_chimney_wall_jump=True,
        enable_single_wall_jump=True,
        enable_ledge_grab=True,
        enable_pole_leap=False,
    ),
    "full": DEFAULT_RULES,
}


def resolve_ablation_rules(ablation=None, rules=None):
    if rules is not None:
        return rules
    if ablation is None:
        return DEFAULT_RULES
    if ablation not in ABLATION_PRESETS:
        raise ValueError(f"Unknown ablation preset {ablation!r}; expected one of {sorted(ABLATION_PRESETS)}")
    return ABLATION_PRESETS[ablation]


def run_hybrid_batch(
    dataset_dir,
    output_db,
    *,
    actions_path=DEFAULT_ACTIONS_PATH,
    workers=8,
    regions=(),
    maps=(),
    keys=(),
    allow_hazard=False,
    rules=None,
    ablation=None,
    resume=False,
    slow_seconds=5.0,
    report_path=None,
    svg_dir=None,
    code_revision=None,
    progress=True,
):
    """Run hybrid navigation model batch across unique terrains with multiprocessing & resume."""
    if workers < 1:
        raise ValueError("workers must be >= 1")
    active_rules = resolve_ablation_rules(ablation, rules)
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
    package = Path(__file__).resolve().parent
    hybrid_src_hash = content_hash({
        "calibrated": _calibrated_source_hash(),
        "hybrid_topology": sha256((package / "hybrid_topology.py").read_bytes()).hexdigest(),
        "hybrid_solver": sha256((package / "hybrid_solver.py").read_bytes()).hexdigest(),
    })
    cache_keys = {
        "hybrid_topology_version": HYBRID_TOPOLOGY_VERSION,
        "hybrid_solver_version": HYBRID_SOLVER_VERSION,
        "dataset_schema": VERSION,
        "dataset_sha256": dataset.manifest["content_sha256"],
        "game_version": dataset.manifest["game_version"],
        "model_versions": {
            "geometry": GEOMETRY_VERSION,
            "envelope": ENVELOPE_VERSION,
            "graph": GRAPH_VERSION,
            "solver": SOLVER_VERSION,
        },
        "model_source_sha256": hybrid_src_hash,
        "actions_sha256": catalog.actions_sha256,
        "catalog_sha256": catalog.catalog_sha256,
        "motion_sha256": motion_library().digest,
        "profile": PROFILE_ID,
        "allow_hazard": bool(allow_hazard),
        "rules": asdict(active_rules),
        "ablation_preset": ablation or ("custom" if rules is not None else "full"),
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
        connection.executescript(HYBRID_SCHEMA)
        connection.execute(f"PRAGMA user_version={DATABASE_VERSION}")
        if resume:
            existing_meta = {
                k: json.loads(v)
                for k, v in connection.execute("SELECT key, value FROM metadata")
            }
            if existing_meta:
                for field in (
                    "hybrid_topology_version",
                    "hybrid_solver_version",
                    "dataset_sha256",
                    "model_source_sha256",
                    "actions_sha256",
                    "catalog_sha256",
                    "profile",
                    "allow_hazard",
                    "rules",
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
        pending_tasks.sort(
            key=lambda item: (-len(dataset.terrain(item[0])["cells"]), -len(item[1]), item[0])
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
            connection.executemany("INSERT OR REPLACE INTO rooms VALUES (?, ?, ?)", res["room_rows"])
            connection.executemany("INSERT OR REPLACE INTO pairs VALUES (?, ?, ?, ?, ?)", res["pair_rows"])
            t_details = {
                "topology_pairs": res["topology_pairs"],
                "reuse": res["reuse"],
                "sample_rooms": res["room_keys"][:5],
            }
            connection.execute(
                "INSERT OR REPLACE INTO completed_terrains VALUES (?, ?, ?, ?)",
                (res["terrain"], res["elapsed_seconds"], len(res["room_keys"]), json_bytes(t_details).decode("utf-8")),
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
                done_new_t = done_terrains - len(completed_digests)
                done_new_i = done_instances - sum(len(groups[d]) for d in completed_digests if d in groups)
                rate_t = done_new_t / elapsed_now if elapsed_now > 0 else 0.0
                rate_i = done_new_i / elapsed_now if elapsed_now > 0 else 0.0
                eta = (total_terrains - done_terrains) / rate_t if rate_t > 0 else 0.0
                pct = 100.0 * done_terrains / total_terrains if total_terrains else 100.0
                print(
                    f"[HYBRID] {done_terrains}/{total_terrains} terrains ({pct:.1f}%) | "
                    f"{done_instances}/{total_instances} rooms | "
                    f"{rate_t:.2f} terrain/s ({rate_i:.1f} room/s) | "
                    f"elapsed={elapsed_now:.1f}s | ETA={eta:.1f}s | slow={slow_count}",
                    flush=True,
                )
                last_log = now

        if pending_tasks:
            if workers == 1:
                _init_hybrid_worker(dataset_dir, actions_path, allow_hazard, active_rules)
                for task in pending_tasks:
                    persist_result(_process_hybrid_terrain(task))
            else:
                import multiprocessing as mp
                from concurrent.futures import as_completed

                ctx = mp.get_context("spawn")
                with ProcessPoolExecutor(
                    max_workers=workers,
                    mp_context=ctx,
                    initializer=_init_hybrid_worker,
                    initargs=(dataset_dir, actions_path, allow_hazard, active_rules),
                ) as pool:
                    futures = [pool.submit(_process_hybrid_terrain, task) for task in pending_tasks]
                    for future in as_completed(futures):
                        persist_result(future.result())

        elapsed_total = perf_counter() - started
        connection.execute("BEGIN")
        report = _build_hybrid_report(
            connection,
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

    if svg_dir is not None:
        svg_dir = Path(svg_dir)
        svg_dir.mkdir(parents=True, exist_ok=True)
        motion_index = HybridMotionIndex(catalog)
        diag_targets = [
            "white/SU/SU_A02",
            "white/SU/SU_B07",
            "white/SU/SU_A34",
            "white/HI/HI_C04",
            "white/SI/SI_C04",
            "downpour-artificer/VS/VS_B08",
        ]
        for key in diag_targets:
            if key not in dataset.rooms:
                continue
            room = dataset.room(key)
            geom = extract(room.terrain)
            audit = classify_portals(room, geom, dataset.rooms)
            case = environment_case(room)
            solver = HybridRoomSolver(geom, case[0], motion_index, allow_hazard=allow_hazard, rules=active_rules)
            solved = solver.solve(exits_for(room), case)
            svg_text = render_hybrid_diagnostic_svg(room, geom, audit, solver, solved)
            fname = key.replace("/", "_") + ".svg"
            write_file(svg_dir / fname, svg_text.encode("utf-8"))

    path_audit = audit_hybrid_database(dataset, output_db, allow_hazard=allow_hazard)
    report["validation_checks"]["path_audit"] = path_audit
    report["runtime"]["database_bytes"] = output_db.stat().st_size
    write_json(report_path, report, pretty=True)
    return report


def audit_hybrid_database(dataset_or_dir, database_path, *, allow_hazard=False):
    """Verify every REACHABLE/CONDITIONAL witness path respects solids, water, hazards, and gravity."""
    from server.app.room_geometry import SOLID

    dataset = dataset_or_dir if isinstance(dataset_or_dir, Dataset) else Dataset(dataset_or_dir)
    uri = Path(database_path).resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    geom_cache = {}
    topo_cache = {}
    violations = []
    audited_pairs = 0
    try:
        rows = connection.execute(
            "SELECT room, details FROM pairs WHERE status IN ('REACHABLE', 'CONDITIONAL')"
        ).fetchall()
        for room_key, det_json in rows:
            audited_pairs += 1
            pair = json.loads(det_json)
            inst = dataset.rooms[room_key]
            td = inst["terrain"]
            if td not in geom_cache:
                geom_cache[td] = extract(dataset.terrain(td))
            geom = geom_cache[td]
            water, nonstd, _ = environment_case(dataset.room(room_key))
            if (td, water) not in topo_cache:
                topo_cache[td, water] = extract_topology(geom, water=water, allow_hazard=allow_hazard)
            topo = topo_cache[td, water]
            if nonstd:
                violations.append({"room": room_key, "kind": "nonstandard_marked_reachable"})
                continue
            for step in pair.get("path", ()):
                sc = tuple(step["source_cell"])
                tc = tuple(step["target_cell"])
                tt = step["traversal_type"]
                if water != -1 and (sc[1] <= water or tc[1] <= water):
                    violations.append({"room": room_key, "kind": "submerged_cell", "traversal_type": tt, "cells": [sc, tc]})
                if not allow_hazard and (sc in topo.hazard_zone or tc in topo.hazard_zone):
                    violations.append({"room": room_key, "kind": "hazard_cell", "traversal_type": tt, "cells": [sc, tc]})
                raw_s, raw_t = geom.raw(*sc), geom.raw(*tc)
                if not raw_s or raw_s[0] == SOLID or not raw_t or raw_t[0] == SOLID:
                    violations.append({"room": room_key, "kind": "solid_cell", "traversal_type": tt, "cells": [sc, tc]})
                if tt == "directed_drop" and tc[1] >= sc[1]:
                    violations.append({"room": room_key, "kind": "non_downward_drop", "cells": [sc, tc]})
    finally:
        connection.close()
    return {
        "audited_pairs": audited_pairs,
        "violation_count": len(violations),
        "sample_violations": violations[:10],
    }

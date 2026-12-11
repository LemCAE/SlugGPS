"""Portable 40 Hz discrete 2-BodyChunk physics simulator for SlugGPS movement research.

Reproduces the core update order and constants from Rain World v1.11.8:
- BodyChunk.Update (gravity, airFriction, position integration, collision resolution)
- BodyChunkConnection.Update (distance constraint with elasticity=1.0, weightSymmetry=0.5)
- Player.MovementUpdate / UpdateBodyMode / Jump / WallJump / ThrowObject

All trajectories begin at `tick = 0` and use a unified local coordinate datum:
- `y = 0.0` is the top surface of the starting support floor (so floor tile is `ty = -1`
  spanning `y in [-20, 0)`, and the starting standing/crawling tile is `ty = 0` spanning
  `y in [0, 20)`).
- `x = 0.0` is the left edge of tile `tx = 0` (`x in [0, 20)`), with tile center at `x = 10.0`.
"""

from dataclasses import asdict, dataclass
import math
from typing import Protocol

from .profiles import CapabilityProfile

TILE_SIZE = 20.0


def tile_pos(x: float, y: float) -> tuple[int, int]:
    """Match Room.StaticGetTilePosition for room/local coordinates."""
    return math.floor(x / TILE_SIZE), math.floor(y / TILE_SIZE)


@dataclass(frozen=True)
class ControlStep:
    tick: int
    x: int = 0
    y: int = 0
    jmp: bool = False
    throw_count: int = 0  # Number of Weapon throws executed on this tick (0, 1, or 2)


@dataclass(frozen=True)
class TrajectoryFrame:
    tick: int
    p0: tuple[float, float]
    p1: tuple[float, float]
    v0: tuple[float, float]
    v1: tuple[float, float]
    standing: bool
    go_through_floors: bool
    jump_boost: float
    jump_stun: int
    cp0: tuple[int, int]
    cp1: tuple[int, int]
    ctrl_x: int
    ctrl_y: int
    ctrl_jmp: bool
    ctrl_throw: int


@dataclass(frozen=True)
class SweptMasks:
    must_be_non_solid_tiles: list[tuple[int, int]]
    oneway_floor_sensitive_tiles: list[dict]
    hazard_exposure_tiles: list[tuple[int, int]]
    tangent_contact_tiles: list[tuple[int, int]]
    clearance_padded_tiles: list[tuple[int, int]]


@dataclass(frozen=True)
class CandidateEndpoint:
    template_id: str
    profile_id: str
    end_tick: int
    end_tx: int
    end_ty: int
    end_pose: str
    termination_type: str
    cm_dx_u: float
    cm_dx_tiles: float
    cm_dy_u: float
    cm_dy_tiles: float
    peak_foot_clr_u: float
    peak_head_clr_u: float
    peak_head_center_u: float
    impact_speed_u: float
    stun_risk: bool
    lethal: bool
    swept_masks: SweptMasks


class Environment(Protocol):
    name: str
    kind: str

    def resolve_collisions(
        self,
        p0: list[float],
        v0: list[float],
        r0: float,
        p1: list[float],
        v1: list[float],
        r1: float,
    ) -> tuple[tuple[int, int], tuple[int, int], float]:
        """Resolve terrain collisions, returning (cp0, cp1, max_downward_impact_speed)."""


@dataclass(frozen=True)
class FreeSpaceEnv:
    name: str = "free_space"
    kind: str = "free_space"

    def resolve_collisions(self, p0, v0, r0, p1, v1, r1):
        return (0, 0), (0, 0), 0.0


@dataclass(frozen=True)
class FlatFloorEnv:
    floor_y: float = 0.0
    name: str = "flat_floor"
    kind: str = "flat_floor"

    def resolve_collisions(self, p0, v0, r0, p1, v1, r1):
        cp0_y = 0
        cp1_y = 0
        impact = 0.0
        if p0[1] - r0 < self.floor_y:
            impact = max(impact, -v0[1])
            p0[1] = self.floor_y + r0
            v0[1] = 0.0
            cp0_y = -1
        if p1[1] - r1 < self.floor_y:
            impact = max(impact, -v1[1])
            p1[1] = self.floor_y + r1
            v1[1] = 0.0
            cp1_y = -1
        return (0, cp0_y), (0, cp1_y), impact


@dataclass(frozen=True)
class StepDropEnv:
    """Upper floor y <= 0.0 for x <= ledge_end_x; lower floor y <= drop_floor_y everywhere."""

    ledge_end_x: float = 20.0
    drop_floor_y: float = -60.0
    upper_floor_y: float = 0.0
    name: str = "step_drop"
    kind: str = "step_drop"

    def resolve_collisions(self, p0, v0, r0, p1, v1, r1):
        cp0 = [0, 0]
        cp1 = [0, 0]
        impact = 0.0
        for p, v, r, cp in ((p0, v0, r0, cp0), (p1, v1, r1, cp1)):
            # Check vertical ledge wall at x = ledge_end_x when below upper_floor_y
            if p[1] < self.upper_floor_y and p[0] - r < self.ledge_end_x and p[0] > self.ledge_end_x - 10.0:
                p[0] = self.ledge_end_x + r
                if v[0] < 0.0:
                    v[0] = 0.0
                cp[0] = -1
            # Upper floor applies only if chunk center is within x <= ledge_end_x + r
            floor_active = self.upper_floor_y if p[0] <= self.ledge_end_x else self.drop_floor_y
            if p[1] - r < floor_active:
                impact = max(impact, -v[1])
                p[1] = floor_active + r
                v[1] = 0.0
                cp[1] = -1
        return (cp0[0], cp0[1]), (cp1[0], cp1[1]), impact


@dataclass(frozen=True)
class ChimneyEnv:
    """Two vertical solid walls at x <= left_wall_x and x >= right_wall_x, no floor."""

    left_wall_x: float = 0.0
    right_wall_x: float = 60.0
    allow_right_wall: bool = True
    name: str = "chimney"
    kind: str = "chimney"

    def resolve_collisions(self, p0, v0, r0, p1, v1, r1):
        cp0_x = 0
        cp1_x = 0
        if self.allow_right_wall:
            if p0[0] + r0 > self.right_wall_x:
                p0[0] = self.right_wall_x - r0
                v0[0] = 0.0
                cp0_x = 1
            if p1[0] + r1 > self.right_wall_x:
                p1[0] = self.right_wall_x - r1
                v1[0] = 0.0
                cp1_x = 1
        if p0[0] - r0 < self.left_wall_x:
            p0[0] = self.left_wall_x + r0
            v0[0] = 0.0
            cp0_x = -1
        if p1[0] - r1 < self.left_wall_x:
            p1[0] = self.left_wall_x + r1
            v1[0] = 0.0
            cp1_x = -1
        return (cp0_x, 0), (cp1_x, 0), 0.0


def disk_intersecting_tiles(cx: float, cy: float, radius: float) -> list[tuple[int, int]]:
    """Return all (tx, ty) tiles satisfying strict squared-distance < radius^2."""
    if radius <= 0.0:
        return []
    r2 = radius * radius
    min_tx = math.floor((cx - radius) / TILE_SIZE)
    max_tx = math.floor((cx + radius) / TILE_SIZE)
    min_ty = math.floor((cy - radius) / TILE_SIZE)
    max_ty = math.floor((cy + radius) / TILE_SIZE)
    hits: list[tuple[int, int]] = []
    for tx in range(min_tx, max_tx + 1):
        x0 = tx * TILE_SIZE
        x1 = x0 + TILE_SIZE
        clamped_x = min(max(cx, x0), x1)
        dx = cx - clamped_x
        dx2 = dx * dx
        for ty in range(min_ty, max_ty + 1):
            y0 = ty * TILE_SIZE
            y1 = y0 + TILE_SIZE
            clamped_y = min(max(cy, y0), y1)
            dy = cy - clamped_y
            if dx2 + dy * dy < r2:
                hits.append((tx, ty))
    return hits


def build_swept_masks(
    frames: list[TrajectoryFrame],
    end_tick: int,
    r0: float = 9.0,
    r1: float = 8.0,
    tangent_eps: float = 1e-3,
    clearance_pad: float = 0.0,
) -> SweptMasks:
    """Compute all declared swept collision mask categories over frames[0..end_tick].

    - `must_be_non_solid_tiles`: strict interior overlap `dist < rad - tangent_eps`
      so legal tangent floor/wall contact (`dist == rad`) is NOT marked illegal.
    - `tangent_contact_tiles`: tiles in the tangent shell `[rad - tangent_eps, rad + tangent_eps]`
      minus `must_be_non_solid_tiles`.
    - `oneway_floor_sensitive_tiles`: tiles crossed downward from above when `not go_through_floors`.
    - `hazard_exposure_tiles`: union of tiles touched by disk radius `rad + tangent_eps`.
    - `clearance_padded_tiles`: optional `rad + clearance_pad` excluding `tangent_contact_tiles`
      when `clearance_pad > 0.0`.
    """
    if not frames or end_tick < 0 or end_tick >= len(frames):
        raise ValueError("Invalid frames or end_tick for build_swept_masks")

    solid_clear: set[tuple[int, int]] = set()
    hazard_tiles: set[tuple[int, int]] = set()
    shell_tiles: set[tuple[int, int]] = set()
    padded_raw: set[tuple[int, int]] = set()
    floor_cross_check: list[dict] = []
    seen_floor_keys: set[tuple[int, int, int]] = set()

    prev_p0 = frames[0].p0
    prev_p1 = frames[0].p1

    for idx in range(0, end_tick + 1):
        f = frames[idx]
        for prev_p, cur_p, rad, cp in ((prev_p0, f.p0, r0, f.cp0), (prev_p1, f.p1, r1, f.cp1)):
            # On the terminal contact frame, BodyChunkConnection runs after collision and can dip
            # the contacted chunk ~1u below tangent; project back to tangent plane for mask checking.
            adj_p = cur_p
            if idx == end_tick:
                cx_adj, cy_adj = cur_p
                if cp[1] == -1:
                    cy_adj = max(cy_adj, round((cur_p[1] - rad) / TILE_SIZE) * TILE_SIZE + rad)
                if cp[0] == 1:
                    cx_adj = min(cx_adj, round((cur_p[0] + rad) / TILE_SIZE) * TILE_SIZE - rad)
                elif cp[0] == -1:
                    cx_adj = max(cx_adj, round((cur_p[0] - rad) / TILE_SIZE) * TILE_SIZE + rad)
                adj_p = (cx_adj, cy_adj)
            dist = math.hypot(adj_p[0] - prev_p[0], adj_p[1] - prev_p[1])
            steps = 1 if idx == 0 else max(1, math.ceil(dist / 4.0))
            for s in range(1, steps + 1):
                alpha = 1.0 if idx == 0 else (s / steps)
                cx = prev_p[0] + (adj_p[0] - prev_p[0]) * alpha
                cy = prev_p[1] + (adj_p[1] - prev_p[1]) * alpha
                for tile in disk_intersecting_tiles(cx, cy, rad - tangent_eps):
                    solid_clear.add(tile)
                for tile in disk_intersecting_tiles(cx, cy, rad + tangent_eps):
                    hazard_tiles.add(tile)
                    shell_tiles.add(tile)
                if clearance_pad > 0.0:
                    for tile in disk_intersecting_tiles(cx, cy, rad + clearance_pad):
                        padded_raw.add(tile)

        if idx > 0 and not f.go_through_floors and (f.v0[1] < 0.0 or f.v1[1] < 0.0):
            min_prev_y = min(prev_p0[1], prev_p1[1])
            prev_ty = math.floor(min_prev_y / TILE_SIZE)
            for p, rad in ((f.p0, r0), (f.p1, r1)):
                ty_bottom = math.floor((p[1] - rad) / TILE_SIZE)
                if prev_ty > ty_bottom:
                    tx_min = math.floor((p[0] - rad + 1.0) / TILE_SIZE)
                    tx_max = math.floor((p[0] + rad - 1.0) / TILE_SIZE)
                    for tx in range(tx_min, tx_max + 1):
                        key = (tx, ty_bottom, f.tick)
                        if key not in seen_floor_keys:
                            seen_floor_keys.add(key)
                            floor_cross_check.append({"tx": tx, "ty": ty_bottom, "tick": f.tick})

        prev_p0 = f.p0
        prev_p1 = f.p1

    tangent_only = sorted(shell_tiles - solid_clear)
    padded_tiles = sorted(padded_raw - set(tangent_only)) if clearance_pad > 0.0 else []
    return SweptMasks(
        must_be_non_solid_tiles=sorted(solid_clear),
        oneway_floor_sensitive_tiles=floor_cross_check,
        hazard_exposure_tiles=sorted(hazard_tiles),
        tangent_contact_tiles=tangent_only,
        clearance_padded_tiles=padded_tiles,
    )


def simulate_action(
    *,
    template_id: str,
    profile: CapabilityProfile,
    env: Environment,
    action_kind: str,
    start_x: float = 10.0,
    facing: int = 1,
    hold_jump: bool = True,
    pounce: bool = False,
    upright_after: bool = False,
    init_run: bool = False,
    hold_x: int = 1,
    throw_boost: int = 0,
    throw_ticks: tuple[int, ...] = (),
    hold_back_after_stun: bool = False,
    go_through_floors: bool = False,
    max_ticks: int = 200,
    clearance_pad: float = 0.0,
) -> dict:
    """Simulate a representative movement template and emit full trajectory + linked endpoint."""
    if throw_ticks and (throw_boost or len(set(throw_ticks)) != len(throw_ticks)
                        or any(t < 1 or t > max_ticks for t in throw_ticks)):
        raise ValueError("Scheduled throws require distinct positive flight ticks and no launch throw")
    r0 = profile.chunk0_rad
    r1 = profile.chunk1_rad
    dist_target = profile.chunk_distance
    flip = facing if facing != 0 else 1

    # 1. Pre-impulse rest state (tick = 0 before Jump/WallJump/ThrowObject)
    if action_kind == "stand_jump":
        p1 = [start_x, r1]
        p0 = [start_x, r1 + dist_target]
        standing = True
        pre_v0 = [4.2 * profile.runspeed_fac * hold_x if init_run else 0.0, 0.0]
        pre_v1 = [4.0 * profile.runspeed_fac * hold_x if init_run else 0.0, 0.0]
        start_pose = "GROUND_STAND"
    elif action_kind in ("crouch_jump", "pounce"):
        p1 = [start_x, r1]
        p0 = [start_x + flip * dist_target, r0]
        standing = False
        pre_v0 = [0.0, 0.0]
        pre_v1 = [0.0, 0.0]
        start_pose = "GROUND_CRAWL"
    elif action_kind == "wall_jump":
        # Upright on left wall x = 0.0, facing/jumping +1 toward right
        p1 = [r1, r1]
        p0 = [r0, r1 + dist_target]
        standing = True
        pre_v0 = [0.0, 0.0]
        pre_v1 = [0.0, 0.0]
        start_pose = "WALL_L"
    else:
        raise ValueError(f"Unsupported action_kind: {action_kind}")

    initial_state = {
        "datum": "local_floor_top_y0",
        "start_pose": start_pose,
        "pre_impulse_p0": (round(p0[0], 6), round(p0[1], 6)),
        "pre_impulse_p1": (round(p1[0], 6), round(p1[1], 6)),
        "pre_impulse_v0": (round(pre_v0[0], 6), round(pre_v0[1], 6)),
        "pre_impulse_v1": (round(pre_v1[0], 6), round(pre_v1[1], 6)),
        "standing": standing,
        "chunk_distance": dist_target,
    }

    # 2. Apply tick-0 launch impulse (Player.Jump / Player.WallJump / Player.ThrowObject)
    v0 = list(pre_v0)
    v1 = list(pre_v1)
    jump_boost = 0.0
    sim_hold = 0
    jump_stun = 0

    if action_kind == "wall_jump":
        if profile.pain_jumps:
            v0, v1 = [5.0, 3.0], [4.0, 2.0]
        elif profile.is_rivulet:
            v0, v1 = [9.0, 10.0], [7.0, 9.0]
        elif profile.is_slugpup:
            v0, v1 = [5.0, 6.0], [4.0, 5.0]
        else:
            v0, v1 = [6.0, 8.0], [5.0, 7.0]
        jump_boost = 4.0 if profile.is_rivulet else 0.0
        jump_stun = 8
    elif action_kind == "stand_jump":
        if profile.pain_jumps:
            v0[1], v1[1] = 2.0, 1.0
        elif profile.is_rivulet:
            v0[1], v1[1] = 6.0, 5.0
        else:
            v0[1], v1[1] = 4.0, 3.0
        jump_boost = 7.0 if profile.is_slugpup else 8.0
    elif action_kind in ("crouch_jump", "pounce"):
        num5 = 1.5
        if pounce or action_kind == "pounce":
            if profile.pain_jumps:
                num5 = 2.5
            elif profile.is_rivulet:
                num5 = 12.0
            elif profile.is_slugpup:
                num5 = 5.5
            else:
                num5 = 9.0
            sim_hold = 6
        p0[1] += 6.0
        v0[1] += 3.0 + (3.0 if hold_x == 0 else 0.0)
        v1[1] += 4.0
        jump_boost = 6.0
        if hold_x != 0:
            v0[0] += hold_x * num5
            v1[0] += hold_x * num5

    for _ in range(throw_boost):
        v0[0] += flip * 8.0
        v1[0] -= flip * 4.0

    start_cm_x = (initial_state["pre_impulse_p0"][0] + initial_state["pre_impulse_p1"][0]) / 2.0
    start_cm_y = (initial_state["pre_impulse_p0"][1] + initial_state["pre_impulse_p1"][1]) / 2.0

    frames: list[TrajectoryFrame] = [
        TrajectoryFrame(
            tick=0,
            p0=(p0[0], p0[1]),
            p1=(p1[0], p1[1]),
            v0=(v0[0], v0[1]),
            v1=(v1[0], v1[1]),
            standing=standing,
            go_through_floors=go_through_floors,
            jump_boost=jump_boost,
            jump_stun=jump_stun,
            cp0=(0, -1 if start_pose.startswith("GROUND") else 0),
            cp1=(0, -1 if start_pose.startswith("GROUND") else 0),
            ctrl_x=hold_x,
            ctrl_y=0,
            ctrl_jmp=True,
            ctrl_throw=throw_boost,
        )
    ]

    max_y0 = p0[1]
    max_y1 = p1[1]
    termination_type = "MAX_TICKS"
    end_pose = "AIRBORNE"
    impact_speed = 0.0

    for t in range(1, max_ticks + 1):
        # Phase B: BodyChunk.Update (gravity, airFriction, integration, collisions)
        for p, v in ((p0, v0), (p1, v1)):
            v[1] -= profile.gravity * profile.room_gravity
            v[0] *= profile.air_friction
            v[1] *= profile.air_friction
            p[0] += v[0]
            p[1] += v[1]

        cp0, cp1, step_impact = env.resolve_collisions(p0, v0, r0, p1, v1, r1)
        impact_speed = max(impact_speed, step_impact)

        # BodyChunkConnection.Update
        dx = p1[0] - p0[0]
        dy = p1[1] - p0[1]
        d = math.hypot(dx, dy)
        if d > 1e-6:
            ux, uy = dx / d, dy / d
            corr = (dist_target - d) * 0.5
            p0[0] -= ux * corr
            p0[1] -= uy * corr
            v0[0] -= ux * corr
            v0[1] -= uy * corr
            p1[0] += ux * corr
            p1[1] += uy * corr
            v1[0] += ux * corr
            v1[1] += uy * corr

        max_y0 = max(max_y0, p0[1])
        max_y1 = max(max_y1, p1[1])

        # Check termination conditions
        if env.kind == "chimney":
            if cp0[0] == 1:
                termination_type = "CATCH_WALL_R"
                end_pose = "WALL_R"
                frames.append(
                    TrajectoryFrame(
                        tick=t, p0=(p0[0], p0[1]), p1=(p1[0], p1[1]),
                        v0=(v0[0], v0[1]), v1=(v1[0], v1[1]),
                        standing=standing, go_through_floors=go_through_floors,
                        jump_boost=jump_boost, jump_stun=jump_stun,
                        cp0=cp0, cp1=cp1, ctrl_x=1, ctrl_y=0, ctrl_jmp=hold_jump, ctrl_throw=0,
                    )
                )
                break
            if hold_back_after_stun and cp0[0] == -1 and t > 4:
                termination_type = "RETURN_WALL_L"
                end_pose = "WALL_L"
                frames.append(
                    TrajectoryFrame(
                        tick=t, p0=(p0[0], p0[1]), p1=(p1[0], p1[1]),
                        v0=(v0[0], v0[1]), v1=(v1[0], v1[1]),
                        standing=standing, go_through_floors=go_through_floors,
                        jump_boost=jump_boost, jump_stun=jump_stun,
                        cp0=cp0, cp1=cp1, ctrl_x=-1, ctrl_y=0, ctrl_jmp=hold_jump, ctrl_throw=0,
                    )
                )
                break
        elif cp0[1] == -1 or cp1[1] == -1:
            termination_type = "LAND_GROUND"
            end_pose = "GROUND_STAND" if standing and (p0[1] > p1[1] + 3.0) else "GROUND_CRAWL"
            frames.append(
                TrajectoryFrame(
                    tick=t, p0=(p0[0], p0[1]), p1=(p1[0], p1[1]),
                    v0=(v0[0], v0[1]), v1=(v1[0], v1[1]),
                    standing=standing, go_through_floors=go_through_floors,
                    jump_boost=jump_boost, jump_stun=jump_stun,
                    cp0=cp0, cp1=cp1, ctrl_x=hold_x, ctrl_y=0, ctrl_jmp=hold_jump, ctrl_throw=0,
                )
            )
            break

        # Phase C: MovementUpdate (jumpBoost, jumpStun, UpdateBodyMode, horizontal accel)
        if jump_boost > 0.0 and (hold_jump or sim_hold > 0):
            jump_boost -= 1.5
            v0[1] += (jump_boost + 1.0) * 0.3
            v1[1] += (jump_boost + 1.0) * 0.3
        else:
            jump_boost = 0.0
        if sim_hold > 0:
            sim_hold -= 1

        if env.kind == "chimney":
            eff_x = 1 if jump_stun > 0 else (-1 if hold_back_after_stun else 1)
        else:
            eff_x = (1 if jump_stun > 0 else hold_x)
        if jump_stun > 0:
            jump_stun -= 1

        ctrl_y = 1 if (upright_after and t == 1) else 0
        if upright_after:
            standing = True

        if standing:
            v0[1] += 4.0 * profile.room_gravity
            v1[1] -= 4.0 * profile.room_gravity
            dyn0 = 4.2 * profile.runspeed_fac
            dyn1 = 4.0 * profile.runspeed_fac
        else:
            dyn0 = 4.0
            dyn1 = 4.0

        if eff_x != 0:
            accel = 2.4 * profile.surface_friction
            for v, dyn in ((v0, dyn0), (v1, dyn1)):
                if eff_x > 0:
                    inc = min(accel, dyn - v[0])
                    if inc > 0.0:
                        v[0] += inc
                else:
                    inc = min(accel, dyn + v[0])
                    if inc > 0.0:
                        v[0] -= inc

        # Experimental delayed recoil uses the same generic impulse as launch recoil.
        # Position has already been integrated, so the impulse appears in velocity first.
        throws = int(t in throw_ticks)
        if throws:
            v0[0] += flip * 8.0
            v1[0] -= flip * 4.0

        frames.append(
            TrajectoryFrame(
                tick=t,
                p0=(p0[0], p0[1]),
                p1=(p1[0], p1[1]),
                v0=(v0[0], v0[1]),
                v1=(v1[0], v1[1]),
                standing=standing,
                go_through_floors=go_through_floors,
                jump_boost=jump_boost,
                jump_stun=jump_stun,
                cp0=cp0,
                cp1=cp1,
                ctrl_x=eff_x,
                ctrl_y=ctrl_y,
                ctrl_jmp=hold_jump,
                ctrl_throw=throws,
            )
        )

    end_frame = frames[-1]
    end_tick = end_frame.tick
    end_cm_x = (end_frame.p0[0] + end_frame.p1[0]) / 2.0
    end_cm_y = (end_frame.p0[1] + end_frame.p1[1]) / 2.0
    if end_frame.cp0[1] == -1 and end_frame.cp1[1] != -1:
        end_tx, end_ty = tile_pos(end_frame.p0[0], max(end_frame.p0[1], round((end_frame.p0[1] - r0) / TILE_SIZE) * TILE_SIZE + r0))
    else:
        end_tx, end_ty = tile_pos(end_frame.p1[0], max(end_frame.p1[1], round((end_frame.p1[1] - r1) / TILE_SIZE) * TILE_SIZE + r1))

    masks = build_swept_masks(
        frames, end_tick=end_tick, r0=r0, r1=r1, clearance_pad=clearance_pad
    )
    endpoint = CandidateEndpoint(
        template_id=template_id,
        profile_id=profile.profile_id,
        end_tick=end_tick,
        end_tx=end_tx,
        end_ty=end_ty,
        end_pose=end_pose,
        termination_type=termination_type,
        cm_dx_u=round(end_cm_x - start_cm_x, 4),
        cm_dx_tiles=round((end_cm_x - start_cm_x) / TILE_SIZE, 4),
        cm_dy_u=round(end_cm_y - start_cm_y, 4),
        cm_dy_tiles=round((end_cm_y - start_cm_y) / TILE_SIZE, 4),
        peak_foot_clr_u=round(max_y1 - r1, 4),
        peak_head_clr_u=round(max_y0 - r0, 4),
        peak_head_center_u=round(max_y0, 4),
        impact_speed_u=round(impact_speed, 4),
        stun_risk=impact_speed > profile.fall_stun_speed,
        lethal=impact_speed > profile.fall_death_speed,
        swept_masks=masks,
    )

    return {
        "model_tier": "two_chunk_discrete_idealized_sim",
        "template_id": template_id,
        "profile_id": profile.profile_id,
        "environment": {"name": env.name, "kind": env.kind},
        "initial_state": initial_state,
        "control_sequence": [
            {
                "tick": f.tick,
                "x": f.ctrl_x,
                "y": f.ctrl_y,
                "jmp": f.ctrl_jmp,
                "throw_count": f.ctrl_throw,
            }
            for f in frames
        ],
        "frames": [asdict(f) for f in frames],
        "candidate_endpoint": {
            **asdict(endpoint),
            "swept_masks": asdict(masks),
        },
    }


def solve_steady_speeds(profile: CapabilityProfile) -> dict[str, dict[str, float]]:
    """Compute steady-state horizontal/climbing velocities in u/tick and tiles/s."""
    f = profile.surface_friction
    af = profile.air_friction
    g = profile.gravity * profile.room_gravity

    def _ground_steady(dyn: float) -> float:
        v = 0.0
        for _ in range(300):
            v *= af
            inc = min(2.4 * f, dyn - v)
            if inc > 0.0:
                v += inc
            target = max(-dyn, min(dyn, v))
            v += (target - v) * (f ** 1.5)
        return v

    # Stand
    s0 = _ground_steady(4.2 * profile.runspeed_fac)
    s1 = _ground_steady(4.0 * profile.runspeed_fac)
    stand_cm = (s0 + s1) / 2.0

    # Crawl (note Player.cs L9084 does NOT multiply by runspeedFac)
    crawl_cm = _ground_steady(2.5)

    # StandOnBeam (Player.cs L7799, L7805)
    v0, v1 = 0.0, 0.0
    dyn_beam = 2.1 * profile.runspeed_fac
    for _ in range(300):
        v0 *= af
        v1 = (v1 * af) * 0.5
        for idx, vv in enumerate((v0, v1)):
            inc = min(2.4 * f, dyn_beam - vv)
            if inc > 0.0:
                if idx == 0:
                    v0 += inc
                else:
                    v1 += inc
        v0 = v1 = (v0 + v1) / 2.0
    stand_beam_cm = v0

    # HangFromBeam (Player.cs L7636-7651, average chunk1 drag ~ -0.25)
    v0, v1 = 0.0, 0.0
    for _ in range(300):
        v0 = (v0 * af) * 0.2 + 1.2 * profile.pole_climb_speed_fac
        v1 = v1 * af - 0.25
        v0 = v1 = (v0 + v1) / 2.0
    hang_beam_cm = v0

    # ClimbOnBeam UP (Player.cs L7868-7885)
    v0, v1 = 0.0, 0.0
    for _ in range(300):
        v0 = (v0 - g) * af
        v1 = (v1 - g) * af
        v0 = v0 * 0.5 + 1.0 * profile.pole_climb_speed_fac + 1.0 + g
        v1 -= 1.0 - g
        v0 = v1 = (v0 + v1) / 2.0
    climb_pole_cm = v0

    # CorridorClimb (Player.cs L9512-9566)
    v0, v1 = 0.0, 0.0
    num3 = 2.4 * min(max(f + 0.2, 0.2), 0.5) * profile.corridor_climb_speed_fac
    damping = 0.9 - 0.3 * f
    for _ in range(300):
        v0 = (v0 * af) * damping + num3 + 0.1 * num3
        v1 = (v1 * af) * damping
        v0 = v1 = (v0 + v1) / 2.0
    corridor_cm = v0

    def _entry(u_per_tick: float) -> dict[str, float]:
        return {
            "u_per_tick": round(u_per_tick, 4),
            "tiles_per_sec": round(u_per_tick * 40.0 / TILE_SIZE, 2),
        }

    return {
        "stand_walk": _entry(stand_cm),
        "crawl": _entry(crawl_cm),
        "stand_on_beam": _entry(stand_beam_cm),
        "hang_from_beam": _entry(hang_beam_cm),
        "climb_pole_up": _entry(climb_pole_cm),
        "corridor_climb": _entry(corridor_cm),
    }


def solve_fall_thresholds(profile: CapabilityProfile) -> dict[str, dict[str, float]]:
    """Compute free-fall tick count and vertical drop distance to exceed key speed thresholds."""
    thresholds = [
        ("roll_trigger_12", 12.0),
        ("stun_threshold", profile.fall_stun_speed),
        ("death_threshold", profile.fall_death_speed),
    ]
    out: dict[str, dict[str, float]] = {}
    g = profile.gravity * profile.room_gravity
    af = profile.air_friction
    for label, target in thresholds:
        y = 0.0
        v = 0.0
        for t in range(1, 500):
            v = (v - g) * af
            y += v
            if abs(v) > target:
                out[label] = {
                    "threshold_speed": target,
                    "ticks": t,
                    "seconds": round(t / 40.0, 3),
                    "drop_u": round(abs(y), 2),
                    "drop_tiles": round(abs(y) / TILE_SIZE, 2),
                    "impact_speed": round(abs(v), 3),
                }
                break
    return out

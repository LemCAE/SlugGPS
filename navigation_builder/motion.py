"""Versioned local rules and two-chunk reference movement templates."""

from dataclasses import asdict, dataclass
from functools import lru_cache

from research.movement.profiles import PROFILES, CapabilityProfile
from research.movement.sim import FreeSpaceEnv, simulate_action

from .dataset import content_hash

MOTION_VERSION = 1
STANDARD = "dry_standard_gravity"
DATUM = "tile_left_and_support_top"
STAND, CRAWL, POLE, HANG, CORRIDOR = "stand", "crawl", "pole", "hang", "corridor"


@dataclass(frozen=True)
class Resources:
    required: int = 0
    committed: int = 0
    consumed: int = 0

    def __post_init__(self):
        if not 0 <= self.consumed <= self.committed <= self.required:
            raise ValueError("Inconsistent throw resource requirements")


@dataclass(frozen=True)
class LocalRule:
    id: str
    start: str
    end: str
    geometry_requirement: str
    resources: Resources = Resources()


LOCAL_RULES = (
    LocalRule("walk", STAND, STAND, "continuous_flat_support"),
    LocalRule("crawl", CRAWL, CRAWL, "continuous_flat_support"),
    LocalRule("crouch", STAND, CRAWL, "both_chunks_supported_and_clear"),
    LocalRule("stand_up", CRAWL, STAND, "both_chunks_supported_and_clear"),
    LocalRule("climb_pole", POLE, POLE, "continuous_vertical_beam"),
    LocalRule("hang_move", HANG, HANG, "continuous_horizontal_beam"),
    LocalRule("corridor_step", CORRIDOR, CORRIDOR, "axis_aligned_corridor_clearance"),
    LocalRule("shortcut", "portal", "portal", "reciprocal_unbranched_path_and_valid_mouths"),
)


@dataclass(frozen=True)
class Frame:
    head: tuple[float, float]
    hips: tuple[float, float]
    v_head: tuple[float, float]
    v_hips: tuple[float, float]
    pass_floors: bool = False


@dataclass(frozen=True)
class Control:
    x: int
    y: int
    jump: bool
    throws: int


@dataclass(frozen=True)
class Trajectory:
    id: str
    pose: str
    facing: int
    preparation: str
    pre_launch: Frame
    frames: tuple[Frame, ...]
    controls: tuple[Control, ...]
    resources: Resources
    environment: str = STANDARD
    termination: str = "descending_lower_chunk_contact"


@dataclass(frozen=True)
class MotionLibrary:
    profile: CapabilityProfile
    trajectories: tuple[Trajectory, ...]
    local_rules: tuple[LocalRule, ...] = LOCAL_RULES

    def payload(self):
        return {"motion_version": MOTION_VERSION, "datum": DATUM,
                "model_evidence": "offline_two_chunk_approximation", **asdict(self)}

    @property
    def digest(self):
        return content_hash(self.payload())


def _make(profile, name, action, pose, direction, *, input_x, hold=True, throws=0):
    source = simulate_action(template_id=name, profile=profile, env=FreeSpaceEnv(),
                             action_kind=action, facing=direction, hold_x=input_x,
                             hold_jump=hold, throw_boost=throws, max_ticks=48)
    start = source["initial_state"]
    pre = Frame(start["pre_impulse_p0"], start["pre_impulse_p1"],
                start["pre_impulse_v0"], start["pre_impulse_v1"])
    frames = tuple(Frame(f["p0"], f["p1"], f["v0"], f["v1"], f["go_through_floors"])
                   for f in source["frames"])
    controls = tuple(Control(c["x"], c["y"], c["jmp"], c["throw_count"])
                     for c in source["control_sequence"])
    preparation = "stationary_crouch_charge" if action == "pounce" else "stationary_supported"
    return Trajectory(name, pose, direction, preparation, pre, frames, controls,
                      Resources(throws, throws, throws))


@lru_cache(maxsize=4)
def motion_library(profile_id="white"):
    if profile_id != "white":
        raise ValueError(f"Unsupported movement profile: {profile_id}")
    profile = PROFILES[profile_id]
    records = [_make(profile, "stand_tap", "stand_jump", STAND, 0, input_x=0, hold=False),
               _make(profile, "stand_hold", "stand_jump", STAND, 0, input_x=0)]
    for direction, suffix in ((-1, "left"), (1, "right")):
        records.extend((
            _make(profile, f"stand_jump_{suffix}", "stand_jump", STAND, direction, input_x=direction),
            _make(profile, f"crouch_jump_{suffix}", "crouch_jump", CRAWL, direction, input_x=direction),
            _make(profile, f"pounce_{suffix}", "pounce", CRAWL, direction, input_x=direction),
            _make(profile, f"pounce_throw_{suffix}", "pounce", CRAWL, direction, input_x=direction, throws=1),
        ))
    return MotionLibrary(profile, tuple(records))

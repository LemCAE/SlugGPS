"""Landing prefilter indexed by start state and target support offset."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from functools import lru_cache
from math import ceil, floor

from .dataset import COORDINATES
from .motion import motion_library

ENVELOPE_VERSION = 1
TILE = COORDINATES["game_units_per_tile"]


@dataclass(frozen=True)
class Prefix:
    trajectory: str
    tick: int
    fraction: float
    offset: tuple[int, int]


@lru_cache(maxsize=4)
def landing_envelope(profile_id="white"):
    library = motion_library(profile_id)
    radius = library.profile.chunk1_rad
    index = defaultdict(list)
    for trajectory in library.trajectories:
        for tick, (previous, frame) in enumerate(zip(trajectory.frames, trajectory.frames[1:]), 1):
            x0, y0 = previous.hips[0], previous.hips[1] - radius
            x1, y1 = frame.hips[0], frame.hips[1] - radius
            if y1 >= y0:
                continue
            for row in range(ceil(y1 / TILE), ceil(y0 / TILE)):
                fraction = (row * TILE - y0) / (y1 - y0)
                offset = floor((x0 + fraction * (x1 - x0)) / TILE), row
                index[trajectory.pose, trajectory.facing, offset].append(
                    Prefix(trajectory.id, tick, fraction, offset))
    return {key: tuple(values) for key, values in index.items()}


def envelope_payload():
    index = landing_envelope()
    return {"envelope_version": ENVELOPE_VERSION, "motion_sha256": motion_library().digest,
            "entries": [{"pose": pose, "facing": facing, "offset": offset,
                         "prefixes": [asdict(prefix) for prefix in prefixes]}
                        for (pose, facing, offset), prefixes in sorted(index.items())]}

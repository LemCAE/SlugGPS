"""Bounded calibration experiments alongside the P2–P6 offline model."""

from math import floor

from server.app.room_geometry import FLOOR, SOLID

from research.movement.sim import FreeSpaceEnv, simulate_action
from tools.movement_calibration import PROFILE, TILE, TICKS_PER_SECOND

from .collision import body_segments, check_sweep, lerp, make_sweep
from .dataset import decode_geometry
from .geometry import Feature, extract
from .motion import Frame
from .reachability import Query, analyze_room, environment_case

ROOMS = ("SU_A02", "SU_B07", "SU_A17", "SU_A37", "SU_B12")
SUPPORT_TOLERANCE = 1.0  # World units, only for measured endpoints.
RADII = (PROFILE.chunk0_rad, PROFILE.chunk1_rad)


def room_key(room):
    return f"white/SU/{room}"


def observed_frame(sample, anchor):
    points = [tuple((origin + value) * TILE for origin, value in zip(anchor, sample[chunk + "_xy_tiles"]))
              for chunk in ("a", "b")]
    velocities = [tuple(value * TILE / TICKS_PER_SECOND for value in sample[chunk + "_velocity_tiles_per_second"])
                  for chunk in ("a", "b")]
    return Frame(*points, *velocities)


def floor_contacts(geometry, frame, tolerance):
    """Track the two individual contacts so the selected end state is inspectable."""
    contacts = []
    for label, point, radius in zip(("a", "b"), (frame.head, frame.hips), RADII):
        x, sole = point[0], point[1] - radius
        cell = (floor(x / TILE), round(sole / TILE) - 1)
        raw = geometry.raw(*cell)
        if raw and raw[0] in (SOLID, FLOOR) and abs(sole - (cell[1] + 1) * TILE) <= tolerance:
            contacts.append({"chunk": label, "cell": cell, "x_world": x})
    return contacts


def swept_trace(geometry, samples, water=-1):
    rejected = {}
    hazards = set()
    for (tick, frame), (next_tick, following) in zip(samples, samples[1:]):
        if next_tick != tick + 1:
            raise ValueError("Replay crosses a gap in effective ticks")
        sweep = make_sweep(body_segments(frame, following, PROFILE))
        checked = check_sweep(geometry, (0, 0), sweep, water)
        if checked.reason:
            detail = rejected.setdefault(checked.reason, {"count": 0, "first_interval": [tick, next_tick]})
            detail["count"] += 1
        hazards.update(checked.hazards)
    return {"swept_segments": len(samples) - 1, "rejections": rejected, "hazards": sorted(hazards)}


def beam_aligned(geometry, frame):
    for x, y in (frame.head, frame.hips):
        column, row = floor(x / TILE), floor(y / TILE)
        if abs(x - (column + 0.5) * TILE) <= 0.3 * TILE and geometry.at(column, row) & Feature.BEAM_V:
            return True
    return False


def observed_contact_prefix(geometry, trace, water):
    """Replay through the first late descending contact with verified ground."""
    for i in range(max(1, len(trace) - 6), len(trace)):
        _, before = trace[i - 1]
        tick, after = trace[i]
        choices = []
        for a, b, radius in zip((before.head, before.hips), (after.head, after.hips), RADII):
            if a[1] <= b[1]:
                continue
            for height in range(floor((b[1] - radius) / TILE) + 1, floor((a[1] - radius) / TILE) + 1):
                surface = height * TILE + radius
                fraction = (a[1] - surface) / (a[1] - b[1])
                x = lerp(a, b, fraction)[0]
                raw = geometry.raw(floor(x / TILE), height - 1)
                # Floor-drop controls were not logged. Only solid candidates can end this replay.
                if raw and raw[0] == SOLID:
                    choices.append(fraction)
        if not choices:
            continue
        fraction = min(choices)
        head = lerp(before.head, after.head, fraction)
        hips = lerp(before.hips, after.hips, fraction)
        end = Frame(head, hips, after.v_head, after.v_hips)
        collision = swept_trace(geometry, trace[:i] + [(tick, end)], water)
        contacts = floor_contacts(geometry, end, 1e-6)
        impact = max(before.head[1] - after.head[1], before.hips[1] - after.hips[1])
        verified = bool(contacts and impact <= PROFILE.fall_stun_speed
                        and not collision["rejections"] and not collision["hazards"])
        return {"tick": tick, "fraction": fraction, "contacts": contacts, "verified": verified, **collision}
    return None


def replay_observation(geometry, case, capture, action):
    trace = [(s["tick"], observed_frame(s, action["anchor_xy_tiles"])) for s in action["trace"]]
    check = swept_trace(geometry, trace, case[0])
    start = floor_contacts(geometry, trace[0][1], SUPPORT_TOLERANCE)
    end = floor_contacts(geometry, trace[-1][1], SUPPORT_TOLERANCE)
    evidence = {
        "capture": capture, "room": action["room"], "kind": action["kind"], "launch_tick": action["launch_tick"],
        "start_tick": trace[0][0], "end_tick": trace[-1][0], "end_observation": action["end_evidence"],
        "start_contacts": start, "end_contacts": end, "throws": action["throws"],
        "environment_prerequisites": case[2], "timing_anomaly": action["timing_anomaly"], **check,
    }
    if action["kind"] == "climb_candidate":
        evidence["beam_alignment"] = all(beam_aligned(geometry, frame) for _, frame in trace)
        supported = evidence["beam_alignment"]
    elif action["kind"] == "walk_candidate":
        evidence["continuous_level_support"] = all(floor_contacts(geometry, frame, SUPPORT_TOLERANCE)
                                                   for _, frame in trace)
        supported = evidence["continuous_level_support"]
    else:
        supported = bool(start and end and action["end_evidence"] == "inferred_level_contact")
        if action["kind"] in ("pounce", "throw_pounce"):
            supported = supported and len(start) == 2

    if (action["end_evidence"] == "inferred_level_contact" and action["launch_tick"] is not None
            and check["rejections"]):
        prefix = observed_contact_prefix(geometry, trace, case[0])
        evidence["descending_contact_prefix"] = prefix
        if (prefix and prefix["verified"] and supported and action["throws"] and not action["timing_anomaly"]
                and not case[1] and not case[2] and action["throws"][-1]["tick"] <= prefix["tick"]):
            evidence["contact_candidate"] = "CONDITIONAL_TO_FIRST_CONTACT"
    if action["timing_anomaly"]:
        evidence["status"] = "OBSERVED_TIMING_ANOMALY"
    elif check["rejections"] or check["hazards"] or case[1] or case[2] or not supported:
        evidence["status"] = "UNKNOWN"
    elif action["throws"]:
        evidence["status"] = "CONDITIONAL_REPLAY"
    else:
        evidence["status"] = "CONSISTENT_WITH_OBSERVATION"
    return evidence


def portal_observations(captures, model):
    """Match explicit departures and reciprocal targets to the first post-exit cells."""
    portals = model["portals"]
    room = model["room"]
    name = room.rsplit("/", 1)[-1]

    def unique(candidates):
        return candidates[0] if len(candidates) == 1 else None

    def matched(transition, *, arriving):
        before, after = transition["before_cells"], transition["after_cells"]
        if before is None or after is None:
            return None
        change = unique([e for e in transition["events"] if e["kind"] == "room_changed"
                         and e["from_room"] == before["room"] and e["room"] == after["room"]])
        if change is None:
            return None
        local, remote = (after, before) if arriving else (before, after)
        if local["room"] != name:
            return None
        kind = "shortcut_exit" if arriving else "shortcut_enter"
        event = unique([e for e in transition["events"] if e["kind"] == kind and e["room"] == name])
        if event is None:
            return None
        choices = []
        for portal in portals:
            if portal["status"] != "exported" or portal["target"] != room_key(remote["room"]) or len(portal["mouths"]) != 1:
                continue
            mouth = portal["mouths"][0]
            exact = tuple(mouth) in map(tuple, local["chunks"])
            near = all(sum(abs(x - y) for x, y in zip(cell, mouth)) <= 1 for cell in local["chunks"])
            if exact and near and (arriving or (event["has_shortcut_tile"] and
                                  list(mouth) == [event["shortcut_x"], event["shortcut_y"]])):
                choices.append(portal)
        return unique(choices)

    observed = []
    for capture in captures:
        for arrival, departure in zip(capture["transitions"], capture["transitions"][1:]):
            a, b = matched(arrival, arriving=True), matched(departure, arriving=False)
            if not a or not b or a["slot"] == b["slot"]:
                continue
            first, last = arrival["after_tick"] + 1, departure["after_tick"]
            if not any(s["room"] == name and s["start"] == first and s["end"] == last
                       for s in capture["room_segments"]):
                continue
            observed.append({
                "capture": capture["capture"], "room": room, "from_slot": a["slot"], "to_slot": b["slot"],
                "arrival_mouth": a["mouths"][0], "departure_mouth": b["mouths"][0], "in_room_ticks": [first, last],
                "evidence": "observed_traversal", "arrival_alignment": "post_exit_sample_and_unique_target",
                "departure_alignment": "recorded_shortcut_tile_and_unique_target",
            })
    return observed


def simulated_pounce(direction, *, throws_at_launch=0, throw_ticks=()):
    return simulate_action(template_id="calibration_pounce", profile=PROFILE, env=FreeSpaceEnv(),
                           action_kind="pounce", facing=direction, hold_x=direction, max_ticks=48,
                           throw_boost=throws_at_launch, throw_ticks=throw_ticks)


def compare_reference(action):
    direction = -1 if action["direction"] == "left" else 1
    throws = tuple(e["ticks_after_launch"] for e in action["throws"])
    reference = simulated_pounce(direction, throws_at_launch=len(throws))
    scheduled = simulated_pounce(direction, throw_ticks=throws)

    def horizontal(model):
        first, last = model["frames"][0], model["frames"][20]
        return round(abs(sum(last[k][0] - first[k][0] for k in ("p0", "p1"))) / (2 * TILE), 2)

    return {
        "observed_horizontal_20_tiles": action["metrics"]["horizontal_first_20_ticks_tiles"],
        "research_launch_impulses_20_tiles": horizontal(reference),
        "research_scheduled_generic_impulses_20_tiles": horizontal(scheduled),
        "throw_types_ordered": [throw["type"] for throw in action["throws"]], "throw_ticks_after_launch": throws,
        "p2_direct_variant": "generic_one_throw_at_launch" if len(throws) == 1 else None,
    }


def fixture(target_columns, *, obstacle=False):
    cells = []
    for x in range(18):
        for y in reversed(range(7)):
            solid = y == 0 or (y == 1 and (1 <= x <= 4 or x in target_columns)) or (obstacle and (x, y) == (6, 3))
            cells.append("1" if solid else "0")
    terrain, _ = decode_geometry(["calibration_fixture", "18*7|-1|0", *([""] * 9), "|".join(cells)])
    return extract(terrain)


def synthetic_path(model, offset):
    """Propose a landing by vertical crossing, before consulting terrain."""
    def point(p):
        return p[0] + 40 + offset, p[1] + 40

    initial = model["initial_state"]
    frames = [(-1, Frame(point(initial["pre_impulse_p0"]), point(initial["pre_impulse_p1"]), (0, 0), (0, 0)))]
    for row in model["frames"]:
        tick = row["tick"]
        frame = Frame(point(row["p0"]), point(row["p1"]), row["v0"], row["v1"])
        previous = frames[-1][1]
        fractions = [(a[1] - radius - 40) / (a[1] - b[1])
                     for a, b, radius in zip((previous.head, previous.hips), (frame.head, frame.hips), RADII)
                     if tick > 0 and a[1] >= 40 + radius > b[1]]
        if fractions:
            fraction = min(fractions)
            end = Frame(lerp(previous.head, frame.head, fraction), lerp(previous.hips, frame.hips, fraction),
                        frame.v_head, frame.v_hips)
            return frames + [(tick, end)]
        frames.append((tick, frame))
    raise ValueError("Synthetic envelope found no downward crossing")


def synthetic_trial(target_columns, *, obstacle=False):
    geometry = fixture(target_columns, obstacle=obstacle)
    variants = []
    for schedule in ((3, 8), (4, 9), (5, 10)):
        model = simulated_pounce(1, throw_ticks=schedule)
        for offset in (-3, 0, 3):
            trace = synthetic_path(model, offset)
            check = swept_trace(geometry, trace)
            start = floor_contacts(geometry, trace[0][1], 1e-6)
            start_margin = min((min(c["x_world"] - TILE, 5 * TILE - c["x_world"]) for c in start), default=None)
            landing = [c for c in floor_contacts(geometry, trace[-1][1], 1e-6) if c["cell"][0] in target_columns]
            margin = min((min(c["x_world"] - min(target_columns) * TILE,
                              (max(target_columns) + 1) * TILE - c["x_world"]) for c in landing), default=None)
            impact = max(abs(trace[-1][1].v_head[1]), abs(trace[-1][1].v_hips[1]))
            if check["rejections"]:
                outcome = "collision_or_model_limit"
            elif len(start) != 2 or not landing or impact > PROFILE.fall_stun_speed:
                outcome = "support_or_impact_rejected"
            else:
                outcome = "accepted"
            variants.append({"throw_ticks": schedule, "start_offset_world": offset, "outcome": outcome,
                             "landing_tick": trace[-1][0], "landing": landing, "landing_margin_world": margin,
                             "start_contacts": start, "start_margin_world": start_margin, **check})
    accepted = [v for v in variants if v["outcome"] == "accepted"]
    if len(accepted) == len(variants) and all(
        min(v["start_margin_world"], v["landing_margin_world"]) >= TILE / 2 for v in accepted
    ):
        status = "ROBUST_IN_FIXTURE"
    elif accepted:
        status = "CRITICAL"
    else:
        status = "CANDIDATE_REJECTED"
    return {"status": status, "accepted": len(accepted), "variants": variants}


def run_trial(dataset, observations):
    if observations.get("schema") != 1:
        raise ValueError("Unsupported movement observation schema")
    captures = observations["captures"]
    rooms = {name: dataset.room(room_key(name)) for name in ROOMS}
    geometry = {name: extract(room.terrain) for name, room in rooms.items()}
    environments = {name: environment_case(room) for name, room in rooms.items()}
    baselines = {name: analyze_room(rooms[name], Query(2 if name == "SU_B07" else 0))
                 for name in ("SU_A02", "SU_B07")}
    replays = []
    for capture in captures:
        for action in capture["actions"]:
            name = action["room"]
            if name in rooms:
                item = replay_observation(geometry[name], environments[name], capture["capture"], action)
                if action["kind"] == "throw_pounce" and not action["timing_anomaly"]:
                    item["reference_comparison"] = compare_reference(action)
                replays.append(item)
    return {
        "schema": 1, "scope": "bounded_offline_calibration_not_reachability_database",
        "observed_portal_traversals": portal_observations(captures, baselines["SU_A02"]),
        "offline_baselines": baselines, "recorded_trace_replays": replays,
        "geometry_sha256": {name: room.instance["terrain"] for name, room in rooms.items()},
        "synthetic_conditions": {"recoil": "generic_two_items", "wide_margin_world": TILE / 2,
                                 "horizontal_offset_world": [-3, 0, 3], "timing_offsets_ticks": [-1, 0, 1]},
        "synthetic": {
            "wide_landing": synthetic_trial(range(9, 14)),
            "narrow_landing": synthetic_trial(range(10, 11)),
            "landing_shifted_one_tile": synthetic_trial(range(11, 12)),
            "overhead_collision": synthetic_trial(range(9, 14), obstacle=True),
        },
    }

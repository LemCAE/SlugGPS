"""Extract a bounded set of local movement observations without launching the game."""

import argparse
from itertools import groupby
from pathlib import Path
import os

from navigation_builder.dataset import write_json
from research.movement.profiles import PROFILES
from tools.movement_capture import summarize

TICKS_PER_SECOND = 40
TILE = 20
PROFILE = PROFILES["white"]
CAPTURES = {
    "024742": "portal_crossings",
    "025556": "pole_and_pounces",
    "031146": "ordinary_play_with_truncated_jump",
    "031909": "single_spear",
    "032112": "operator_reported_timing_anomaly",
    "032145": "spear_then_rock",
    "032244": "double_rock",
}

# Reviewed windows with clean signals. The rest of the input is not assigned an action.
REVIEWED_WINDOWS = {
    "024742": (("walk_candidate", 537, 557), ("walk_candidate", 618, 634)),
    "025556": (("climb_candidate", 365, 415), ("climb_candidate", 535, 595)),
    "031146": (("ordinary_jump", 363, None), ("walk_candidate", 926, 970), ("ordinary_jump", 1781, None)),
}


def vector(row, key):
    return tuple(row[key][axis] for axis in "xy")


def center(row):
    return tuple((a + b) / 2 for a, b in zip(vector(row, "a_position"), vector(row, "b_position")))


def bottom(row):
    return min(row["a_position"]["y"] - PROFILE.chunk0_rad, row["b_position"]["y"] - PROFILE.chunk1_rad)


def pounce_launch(before, row):
    a, b = (vector(row, key) for key in ("a_velocity", "b_velocity"))
    return (
        before["jump"] and not row["jump"] and a[0] * b[0] > 0
        and all(8 <= abs(vx) <= 10 and 2 <= vy <= 5 for vx, vy in (a, b))
        and all(abs(value) < 1 for key in ("a_velocity", "b_velocity") for value in vector(before, key))
    )


def landing_window(rows, launch):
    """Look for a descending trajectory settling near a level surface."""
    fall = False
    for i in range(launch + 1, min(len(rows) - 3, launch + 60)):
        previous, current = bottom(rows[i - 1]), bottom(rows[i])
        fall |= current < previous - 2
        if fall and previous - current >= -1 and abs(current - round(current / TILE) * TILE) <= 1:
            if all(abs(bottom(row) - current) <= 1 for row in rows[i + 1:i + 4]):
                return i, "inferred_level_contact"
    end = min(len(rows) - 1, launch + 60)
    evidence = "recording_end_or_transition" if end == len(rows) - 1 else "landing_unresolved"
    return end, evidence


def action(rows, start, stop, kind, *, launch=None, end_evidence, anomaly=False):
    anchor = center(rows[launch if launch is not None else start])
    trace = []
    for row in rows[start:stop + 1]:
        sample = {"tick": row["tick"]}
        for chunk in ("a", "b"):
            sample[chunk + "_xy_tiles"] = [(v - origin) / TILE for v, origin in
                                           zip(vector(row, chunk + "_position"), anchor)]
            sample[chunk + "_velocity_tiles_per_second"] = [
                v * TICKS_PER_SECOND / TILE for v in vector(row, chunk + "_velocity")]
        trace.append(sample)

    start_row, end_row = rows[start], rows[stop]
    selected = rows[(launch if launch is not None else start):stop + 1]
    throws = None
    if all("throw_occurred" in row for row in selected):
        throws = [{"tick": row["tick"], "type": row["thrown_type"],
                   "ticks_after_launch": row["tick"] - rows[launch]["tick"] if launch is not None else None}
                  for row in selected if row["throw_occurred"]]
    if kind == "pounce" and throws:
        kind = "throw_pounce"
    direction_x = center(end_row)[0] - anchor[0]
    if launch is not None:
        direction_x = sum(row["x"] for row in (rows[launch]["a_velocity"], rows[launch]["b_velocity"]))
    direction = "up" if kind == "climb_candidate" else "right" if direction_x > 1 else "left" if direction_x < -1 else "vertical"
    metrics = {"displacement_tiles": [round((v - origin) / TILE, 2) for v, origin in zip(center(end_row), anchor)],
               "peak_center_rise_tiles": round(max(center(row)[1] - anchor[1] for row in selected) / TILE, 2)}
    if launch is not None and launch + 20 <= stop:
        metrics["horizontal_first_20_ticks_tiles"] = round(abs(center(rows[launch + 20])[0] - anchor[0]) / TILE, 2)
    held = None
    if launch is not None and kind in ("pounce", "throw_pounce"):
        charge_start = launch
        while charge_start > 0 and rows[charge_start - 1]["jump"]:
            charge_start -= 1
        held = launch - charge_start
    return {
        "preceding_jump_hold_ticks": held,
        "kind": kind, "room": start_row["room"], "start_tick": start_row["tick"], "end_tick": end_row["tick"],
        "launch_tick": rows[launch]["tick"] if launch is not None else None,
        "direction": direction, "anchor_xy_tiles": [v / TILE for v in anchor],
        "throws": throws, "end_evidence": end_evidence, "timing_anomaly": anomaly,
        "metrics": metrics, "trace": trace,
    }


def continuous_segments(rows, events):
    boundaries = {event["tick"] for event in events}
    groups = []
    for row in rows:
        if not groups or groups[-1][-1]["tick"] in boundaries or row["room"] != groups[-1][-1]["room"]:
            groups.append([])
        groups[-1].append(row)
    return groups


def analyze_capture(path, capture):
    rows = []
    summary = summarize(path, observe=lambda row: rows.append(row) if row["kind"] == "tick" else None)
    if summary["campaign"].lower() != "white":
        raise ValueError(f"{capture}: expected the White campaign")
    events = summary["events"]
    segments = continuous_segments(rows, events)
    actions = []
    for segment in segments:
        start_tick, end_tick = segment[0]["tick"], segment[-1]["tick"]
        for i in range(1, len(segment)):
            if pounce_launch(segment[i - 1], segment[i]):
                end, evidence = landing_window(segment, i)
                actions.append(action(segment, i - 1, end, "pounce", launch=i, end_evidence=evidence,
                                      anomaly=capture == "032112"))
        for kind, first, last in REVIEWED_WINDOWS.get(capture, ()):
            if not start_tick <= first <= end_tick:
                continue
            i = first - start_tick
            if kind == "ordinary_jump" and i:
                end, evidence = landing_window(segment, i)
                actions.append(action(segment, i - 1, end, kind, launch=i, end_evidence=evidence))
            elif last is not None and last <= end_tick:
                actions.append(action(segment, i, last - start_tick, kind, end_evidence="reviewed_window"))

    transitions = []
    for tick, grouped in groupby(events, key=lambda event: event["tick"]):
        records = list(grouped)
        transitions.append({
            "after_tick": tick,
            "events": records,
            "before_cells": sample_cells(rows[tick - 1]) if tick else None,
            "after_cells": sample_cells(rows[tick]) if tick < len(rows) else None,
        })
    return {
        "capture": capture, "purpose": CAPTURES[capture], "ticks": summary["ticks"],
        "complete": summary["complete"], "stop_reason": summary.get("reason"), "rooms": summary["rooms"],
        "throw_event_field": summary["actual_throws"] is not None, "actual_throws": summary["actual_throws"],
        "transitions": transitions,
        "room_segments": [{"room": s[0]["room"], "start": s[0]["tick"], "end": s[-1]["tick"]} for s in segments],
        "ends_with_jump_held": bool(rows and rows[-1]["jump"]),
        "actions": sorted(actions, key=lambda item: item["start_tick"]),
    }


def sample_cells(row):
    return {"room": row["room"], "chunks": [[int(v // TILE) for v in vector(row, chunk + "_position")]
                                           for chunk in ("a", "b")]}


def extract_captures(directory):
    results = []
    for capture in CAPTURES:
        files = sorted(directory.glob(f"20261211-{capture}-*.jsonl"))
        if len(files) != 1:
            raise ValueError(f"{capture}: expected one matching recording, found {len(files)}")
        results.append(analyze_capture(files[0], capture))
    return {"schema": 1, "ticks_per_second": TICKS_PER_SECOND, "world_units_per_tile": TILE, "captures": results}


def local_output(path):
    if not path.resolve().is_relative_to(Path("runtime").resolve()):
        raise ValueError("Write derived movement reports under the ignored runtime directory")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--captures", type=Path,
                        default=Path(os.environ.get("LOCALAPPDATA", ".")) / "SlugGPS" / "movement")
    parser.add_argument("--output", type=Path,
                        default=Path("runtime/navigation-builder/calibration/actions.json"))
    args = parser.parse_args()
    try:
        write_json(local_output(args.output), extract_captures(args.captures), pretty=True)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.exit(1, f"movement_calibration: {exc}\n")
    print(args.output)


if __name__ == "__main__":
    main()

"""Summarize a locally recorded SlugGPS movement JSONL file (no game needed)."""
import argparse
import json
import math
from pathlib import Path

EVENTS = {"shortcut_enter", "shortcut_exit", "room_changed"}
VECTORS = ("a_position", "a_velocity", "b_position", "b_velocity")


def summarize(path, *, observe=None):
    result = {"ticks": 0, "rooms": [], "events": [], "complete": False,
              "throw_input_ticks": 0, "throw_button_ticks": None, "actual_throws": None}
    started = False
    with Path(path).open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            row = json.loads(line)
            kind = row.get("kind")
            def require(condition, message):
                if not condition:
                    raise ValueError(f"line {line_number}: {message}")
            require(row.get("schema") == 1 and not result["complete"], "invalid schema or data after end")
            if not started:
                require(kind == "start" and row.get("tick") == 0 and 0 < row.get("tick_limit", 0) <= 1800,
                        "missing valid start")
                started = True
                result.update(campaign=row.get("campaign"), tick_limit=row["tick_limit"])
            elif kind == "tick":
                require(row.get("tick") == result["ticks"] + 1 <= result["tick_limit"], "invalid tick sequence")
                require(row.get("room") and all(
                    isinstance(row.get(key), dict) and all(
                        isinstance(row[key].get(axis), (int, float)) and math.isfinite(row[key][axis])
                        for axis in ("x", "y"))
                    for key in VECTORS), "missing room or finite body-chunk values")
                require(all(type(row.get(key)) is int and abs(row[key]) <= 1 for key in ("input_x", "input_y"))
                        and all(type(row.get(key)) is bool for key in ("jump", "grab", "throw_item")),
                        "invalid game input")
                result["throw_input_ticks"] += int(row["throw_item"])
                if any(k in row for k in ("throw_button", "throw_occurred", "thrown_type")):
                    require(type(row.get("throw_button")) is bool and type(row.get("throw_occurred")) is bool,
                            "invalid throw evidence")
                    if result["actual_throws"] is None:
                        result.update(throw_button_ticks=0, actual_throws=[])
                    result["throw_button_ticks"] += int(row["throw_button"])
                    if row["throw_occurred"]:
                        require(isinstance(row.get("thrown_type"), str) and row["thrown_type"],
                                "missing thrown item type")
                        result["actual_throws"].append(dict(tick=row["tick"], room=row["room"],
                            thrown_type=row["thrown_type"]))
                result["ticks"] += 1
            elif kind in EVENTS or kind == "end":
                require(row.get("tick") == result["ticks"], "event does not follow the last observed tick")
                if kind == "end":
                    result.update(complete=True, reason=row.get("reason"))
                else:
                    result["events"].append({key: row.get(key) for key in (
                        "kind", "tick", "room", "from_room", "has_shortcut_tile", "shortcut_x", "shortcut_y")})
            else:
                require(False, "unknown record type")
            if observe is not None:
                observe(row)
            room = row.get("room")
            if room and room not in result["rooms"]:
                result["rooms"].append(room)
    if not started:
        raise ValueError("empty movement capture")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(summarize(args.file), ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()

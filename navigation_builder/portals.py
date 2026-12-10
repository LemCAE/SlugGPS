"""Classify raw shortcut mouths for inspection without changing the P7 solver."""

from collections import Counter, defaultdict

from .dataset import Room
from .geometry import extract
from .reachability import exits_for

ROLES = ("player_endpoint", "player_internal", "creature_only", "inactive_exit", "unclassified")


def classify_portals(room, geometry, rooms=None):
    exits = exits_for(room)
    by_mouth = defaultdict(list)
    for exit in exits:
        for mouth in exit.mouths:
            by_mouth[mouth].append(exit)
    links = {link["slot"]: link for link in room.instance["links"]}
    uncertain_internal = set(geometry.anomalies.get("unresolved_internal_shortcut", ()))
    pipes = sorted(room.terrain["shortcuts"], key=lambda pipe: pipe["start"])
    counts = Counter(dict.fromkeys(ROLES, 0))
    reasons = Counter()
    internal_pairs = set()
    rows = []
    for pipe in pipes:
        kind, start, end = pipe["kind"], tuple(pipe["start"]), tuple(pipe["end"])
        slots = by_mouth[start]
        active = [exit for exit in slots if exit.status == "exported"]
        extra = {}
        role, reason = "unclassified", "unknown_shortcut_kind"
        if kind == "exit":
            if len(active) == 1 and len(active[0].mouths) == 1 and active[0].target:
                exit = active[0]
                link = links[exit.slot]
                target_tags = rooms.get(exit.target, {}).get("tags", []) if rooms is not None else []
                role, reason = "player_endpoint", "matched_exported_world_slot"
                extra = {"slot": exit.slot, "target": exit.target, "world_link_kind": link.get("kind"),
                         "target_slots": link.get("target_slots", []), "target_tags": target_tags}
            elif active:
                reason = "ambiguous_exported_world_slot"
            elif slots and all(exit.status == "disconnected" for exit in slots):
                role, reason = "inactive_exit", "world_slot_disconnected"
            else:
                reason = "no_confirmed_world_slot"
        elif kind == "normal":
            if start not in uncertain_internal and end not in uncertain_internal:
                role, reason = "player_internal", "reciprocal_unbranched_shortcut"
                internal_pairs.add(tuple(sorted((start, end))))
            else:
                reason = "internal_shortcut_trace_unresolved"
        elif kind in ("den", "npc"):
            role = "creature_only"
            reason = "creature_den" if kind == "den" else "npc_transport"
        elif kind == "transport":
            reason = "area_transport_runtime_destination_unresolved"
        elif kind == "dead":
            reason = "trace_has_no_recognized_terminal"
        counts[role] += 1
        if role == "unclassified":
            reasons[reason] += 1
        rows.append({**pipe, "role": role, "reason": reason, "matched_slots": [exit.slot for exit in slots],
                     "start_code": geometry.raw(*start), "end_code": geometry.raw(*end), **extra})
    confirmed = {row["slot"] for row in rows if row["role"] == "player_endpoint"}
    endpoints = counts["player_endpoint"]
    exported = sum(e.status == "exported" for e in exits)
    raw_exits = sum(pipe["kind"] == "exit" for pipe in pipes)
    return {
        "counts": counts, "raw_mouths": len(rows), "player_internal_passages": len(internal_pairs),
        "ordered_raw_mouth_pairs": len(pipes) * (len(pipes) - 1),
        "ordered_raw_exit_mouth_pairs": raw_exits * (raw_exits - 1),
        "ordered_player_endpoint_pairs": endpoints * (endpoints - 1),
        "ordered_exported_slot_pairs": exported * (exported - 1),
        "unclassified_reasons": reasons,
        "unconfirmed_exported_slots": [e.slot for e in exits if e.status == "exported" and e.slot not in confirmed],
        "shortcuts": rows,
    }


def audit_room(room, geometry, rooms):
    return {"room": "/".join(room.instance[key] for key in ("map_id", "region", "room")),
            "terrain_sha256": room.instance["terrain"], "room_asset": room.instance["room_asset"],
            "world": room.instance["world"], "world_links": room.instance["links"],
            **classify_portals(room, geometry, rooms)}


def audit_dataset(dataset):
    groups = defaultdict(list)
    for key, instance in dataset.rooms.items():
        groups[instance["terrain"]].append(key)
    roles = Counter(dict.fromkeys(ROLES, 0))
    kinds, reasons, totals = Counter(), Counter(), Counter()
    unresolved = {}
    for digest, keys in sorted(groups.items()):
        terrain = dataset.terrain(digest)
        geometry = extract(terrain)
        for key in sorted(keys):
            instance = dataset.rooms[key]
            room = Room(instance, terrain, dataset.manifest["room_assets"][instance["room_asset"]], None)
            report = classify_portals(room, geometry)
            roles.update(report["counts"])
            kinds.update(row["kind"] for row in report["shortcuts"])
            reasons.update(report["unclassified_reasons"])
            for field in ("raw_mouths", "player_internal_passages", "ordered_raw_mouth_pairs",
                          "ordered_raw_exit_mouth_pairs", "ordered_player_endpoint_pairs", "ordered_exported_slot_pairs"):
                totals[field] += report[field]
            if report["unclassified_reasons"] or report["unconfirmed_exported_slots"]:
                unresolved[key] = {"mouth_reasons": report["unclassified_reasons"],
                                   "unconfirmed_exported_slots": report["unconfirmed_exported_slots"]}
    return {"dataset_sha256": dataset.manifest["content_sha256"], "room_instances": len(dataset.rooms),
            "unique_terrains": len(groups), **totals, "mouth_roles": roles, "raw_shortcut_kinds": kinds,
            "unclassified_reasons": reasons, "unclassified_instances": unresolved}

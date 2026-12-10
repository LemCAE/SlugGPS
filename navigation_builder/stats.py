"""Summarize source coverage, room topology and stored payload sizes."""

from collections import Counter, defaultdict

from .dataset import FLAGS, MANIFEST, VERSION, terrain_counts, terrain_path

LIMITATIONS = [
    "Vanilla, Downpour and native Watcher world files only. Community previews are excluded.",
    "Baked node codes and connectivity row are preserved. Border exit coordinates, baked connectivity semantics, "
    "and runtime topology and transit conditions are unresolved.",
    "Room settings templates and runtime scripts/effects are not evaluated. Placed objects keep their raw fields. "
    "Only the existing campaign filter interpretation is applied.",
    "World spawn lines are kept alongside the existing static spawn interpretation. "
    "Runtime respawns and special scripted spawns are unresolved.",
    "directed_exit_pairs counts ordered pairs of raw exit-type mouths, including sealed exits. "
    "shortcut_entrance_count_distribution includes every raw shortcut mouth. For instance-level player "
    "endpoints and their ordered pair counts, run navigation_builder portals.",
]


def summarize(dataset):
    manifest = dataset.manifest
    usage = Counter(room["terrain"] for room in dataset.rooms.values())
    instance_count = len(dataset.rooms)
    terrain_count = len(usage)
    sizes, exits, entrances, shortcuts = Counter(), Counter(), Counter(), Counter()
    types, flags, instance_types, instance_flags = Counter(), Counter(), Counter(), Counter()
    special_instances, special_terrains = Counter(), Counter()
    total_size = (dataset.root / MANIFEST).stat().st_size
    for digest, instances in usage.items():
        terrain = dataset.terrain(digest)
        total_size += terrain_path(dataset.root, digest).stat().st_size
        sizes[f'{terrain["width"]}x{terrain["height"]}'] += instances
        kinds = Counter(pipe["kind"] for pipe in terrain["shortcuts"])
        exits[kinds["exit"]] += instances
        entrances[len(terrain["shortcuts"])] += instances
        shortcuts.update({kind: count * instances for kind, count in kinds.items()})
        type_counts, flag_counts = terrain_counts(terrain)
        types.update(type_counts)
        flags.update(flag_counts)
        instance_types.update({kind: count * instances for kind, count in type_counts.items()})
        instance_flags.update({flag: count * instances for flag, count in flag_counts.items()})
        special_terrains.update(flag_counts.keys())
        special_instances.update({flag: instances for flag in flag_counts})

    counts = Counter(f'{room["map_id"]}/{room["region"]}' for room in dataset.rooms.values())
    failures = Counter(key.rsplit("/", 1)[0] for key in manifest["rejected"])
    coverage = defaultdict(dict)
    outside_room_spawns = Counter()
    for key, world in manifest["worlds"].items():
        campaign, region = key.split("/")
        coverage[campaign][region] = {"role": world["role"], "exported": counts[key], "rejected": failures[key]}
        outside_room_spawns.update({key: sum(len(entries) for entries in world.get(
            "spawns_outside_room_list", {}).values())})

    room_issues, diagnostics = Counter(), {}
    link_statuses, water_rooms, unmapped_spawns = Counter(), Counter(), 0
    for key, room in dataset.rooms.items():
        asset = manifest["room_assets"][room["room_asset"]]
        water_rooms["dry" if asset["water_level_tile"] == -1 else "water"] += 1
        settings = manifest["settings"].get(room["settings"], {})
        issues = set(room["issues"] + asset["issues"] + settings.get("issues", []))
        missing_spawns = sum(spawn["tile"] is None for spawn in room["spawns"])
        unmapped_spawns += missing_spawns
        if missing_spawns:
            issues.add("spawn_without_tile")
        link_statuses.update(link["status"] for link in room["links"])
        if any(link["status"] == "missing_target" for link in room["links"]):
            issues.add("missing_world_link_target")
        if issues:
            room_issues.update(issues)
            diagnostics[key] = sorted(issues)

    return {
        "schema_version": VERSION, "dataset_sha256": manifest["content_sha256"],
        "game_version": manifest["game_version"], "source_kind": manifest["source_kind"],
        "selection": manifest["selection"], "campaign_regions": dict(coverage),
        "world_room_instances": instance_count + len(manifest["rejected"]),
        "exported_room_instances": instance_count, "unique_terrains": terrain_count,
        "terrain_duplication_rate": (instance_count - terrain_count) / instance_count if instance_count else None,
        "room_sizes_tiles": sizes, "room_exit_count_distribution": exits,
        "shortcut_entrance_count_distribution": entrances, "shortcut_kind_counts": shortcuts,
        "water_room_counts": water_rooms,
        "directed_exit_pairs": sum(count * n * (n - 1) for n, count in exits.items()),
        "terrain_type_cells": {kind: {"unique_terrain_cells": count, "instance_cells": instance_types[kind]}
                               for kind, count in types.items()},
        "tile_flags": {flag: {"name": FLAGS.get(flag), "unique_terrain_cells": count,
                              "instance_cells": instance_flags[flag], "terrains": special_terrains[flag],
                              "room_instances": special_instances[flag]} for flag, count in flags.items()},
        "unknown_terrain_types": sorted(set(types) - set(range(5))),
        "unknown_tile_flags": sorted(set(flags) - FLAGS.keys()),
        "compressed_dataset_bytes": total_size,
        "link_statuses": link_statuses, "spawn_nodes_without_tile": unmapped_spawns,
        "spawn_nodes_outside_room_list": {key: n for key, n in outside_room_spawns.items() if n},
        "rejected_counts": Counter(room["reason"] for room in manifest["rejected"].values()),
        "rejected_rooms": manifest["rejected"], "room_issue_counts": room_issues, "room_issues": diagnostics,
        "source_issues": manifest["issues"], "limitations": LIMITATIONS,
    }

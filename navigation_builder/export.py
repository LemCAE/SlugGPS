"""Read installed world and room files. No game process or service is required."""

from collections import defaultdict
from functools import cache
from hashlib import sha256
from math import hypot, isfinite

from server.app.campaigns import BASE, DLC, WATCHER, region_groups
from server.app.details import (GATE, UNFILTERED, InstalledDetails, campaign_filters,
                                parse_world_details, placed_fields)
from server.app.maps import ROOM, InstalledMapProvider, campaign_lines, campaign_matches, parse_world_lines
from tools.discovery import ASSETS

from .dataset import (COORDINATES, MANIFEST, VERSION, content_hash, decode_geometry,
                      require, seal, terrain_path, write_json)


def baked_nodes(line):
    if not line:
        return None
    generation, count, creature_types, *rows = line.rstrip("|").split("|")
    generation, count, creature_types = map(int, (generation, count, creature_types))
    require(count == len(rows) and creature_types >= 0, "Invalid baked abstract node count")
    nodes = []
    for index, row in enumerate(rows):
        kind, length, submerged, camera, width = map(int, row.split(",")[:5])
        nodes.append({"index": index, "type_code": kind, "shortcut_length": length,
                      "submerged": submerged, "camera_index": camera, "entrance_width": width})
    return {"generation": generation, "creature_type_count": creature_types, "nodes": nodes}


def level_items(line, width, height):
    items, issues = [], []
    for row in filter(None, line.split("|")):
        try:
            kind, column, row_from_top, *_ = map(int, row.split(","))
        except ValueError:
            issues.append("invalid_level_item")
            continue
        x, y = column - 1, height - row_from_top
        if not (0 <= x < width and 0 <= y < height):
            issues.append("level_item_out_of_bounds")
        if kind not in (0, 1):
            issues.append("unknown_level_item_type")
        items.append({"type_code": kind, "kind": {0: "Rock", 1: "Spear"}.get(kind),
                      "tile": [x, y], "position": [20 * x + 10, 20 * y + 10],
                      "base_spawn_chance": {0: 0.75, 1: 0.6}.get(kind)})
    return items, issues


def room_asset(lines, terrain, water):
    width, height = terrain["width"], terrain["height"]
    header = lines[1].split("|")
    issues = []
    if len(header) < 3 or header[2] not in ("0", "1"):
        issues.append("unknown_water_front_flag")
    if not -1 <= water < height:
        issues.append("water_level_outside_room")
    try:
        nodes = baked_nodes(lines[9])
    except ValueError:
        nodes = None
        issues.append("invalid_baked_nodes")
    items, item_issues = level_items(lines[5], width, height)
    return {
        "water_level_tile": water,
        "water_in_front": header[2] == "1" if len(header) >= 3 and header[2] in ("0", "1") else None,
        "room_header": lines[:9], "baked_abstract_node_row": lines[9],
        "baked_abstract_nodes": nodes, "level_items": items, "issues": issues + item_issues,
    }


def settings_data(lines):
    rows, issues = [], []
    for fields in placed_fields(lines):
        try:
            x, y = map(float, fields[1:3])
            require(isfinite(x) and isfinite(y), "Nonfinite object position")
        except ValueError:
            issues.append("invalid_placed_object")
            continue
        rows.append({"kind": fields[0], "position": [x, y], "data_fields": fields[3:]})
    return {"lines": lines, "placed_objects": rows, "issues": issues}


def world_sections(lines, campaign):
    sections = defaultdict(list)
    active = None
    for line in campaign_lines(lines, campaign):
        if line in ("ROOMS", "CREATURES", "CONDITIONAL LINKS"):
            active = line
        elif line.startswith("END "):
            active = None
        elif active:
            sections[active].append(line)
    return sections


def installed_worlds(provider):
    variants = (
        ("", BASE, (provider.base,)),
        ("downpour-", BASE | DLC, (provider.merged, provider.dlc, provider.base) if provider.dlc.is_dir() else ()),
        ("", WATCHER, (provider.watcher,) if provider.watcher.is_dir() else ()),
    )
    for prefix, campaigns, roots in variants:
        files = {}
        for root in roots:
            for path in sorted(root.glob("*/world_*.txt")):
                if path.stem == f"world_{path.parent.name}":
                    files.setdefault(path.parent.name.upper(), path)
        for campaign in campaigns:
            map_id = prefix + campaign
            for code, path in sorted(files.items()):
                yield map_id, campaign, code, path
            if map_id == "watcher":
                # The existing catalog also recognizes native Watcher variants stored under base/merged roots.
                for code, entry in provider.catalog.get("watcher", {}).items():
                    if code not in files:
                        yield map_id, campaign, code, entry[3]


def world_links(name, slots, terrain, region_key, region_links):
    nodes = [node for node in terrain["nodes"] if node["kind"] == "exit"]
    starts = defaultdict(list)
    for pipe in terrain["shortcuts"]:
        if pipe["kind"] == "exit":
            starts[pipe["node"]].append(pipe["start"])
    rows = []
    for slot, target in enumerate(slots):
        gate = GATE.fullmatch(name)
        if target == "DISCONNECTED" and gate:
            map_id, region = region_key.split("/")
            a, b = gate.groups()
            if a != b and region in (a, b):
                other = b if a == region else a
                remote_key = f"{map_id}/{other}"
                remote_links = region_links.get(remote_key, {}).get(name, ([], None))[0]
                if slot < len(remote_links) and remote_links[slot] in region_links[remote_key]:
                    rows.append({"slot": slot, "declared": target, "kind": "gate",
                                 "target": f"{remote_key}/{name}", "target_slots": [slot],
                                 "next_room": remote_links[slot]})
                    continue
        reverse = region_links[region_key].get(target, ([], None))[0]
        rows.append({"slot": slot, "declared": target, "kind": "room",
                     "target": None if target == "DISCONNECTED" or not target else f"{region_key}/{target}",
                     "target_slots": [i for i, link in enumerate(reverse) if link == name]})
    for row in rows:
        slot = row["slot"]
        row["node_tile"] = nodes[slot]["tile"] if slot < len(nodes) else None
        row["entrances"] = starts[slot]
    return rows


def export_game(game, output, room_names=()):
    game, output = game.resolve(), output.resolve()
    require(not output.is_relative_to(game), "The export directory must be outside the game installation")
    provider = InstalledMapProvider(game, output / "unused-map-cache")
    details = InstalledDetails(provider)
    assets = game / ASSETS
    manifest = {
        "schema_version": VERSION, "coordinates": COORDINATES, "source_kind": "installed_game",
        "game_version": provider.version, "sources": {}, "worlds": {}, "rooms": {},
        "room_assets": {}, "settings": {}, "rejected": {},
        "selection": sorted(room_names), "issues": [],
    }
    sources, rooms, rejected = (manifest[key] for key in ("sources", "rooms", "rejected"))

    def source(path, data):
        relative = path.relative_to(assets).as_posix()
        sources[relative] = sha256(data).hexdigest()
        return relative

    @cache
    def text_source(path):
        data = path.read_bytes()
        return source(path, data), data.decode("utf-8-sig").splitlines()

    @cache
    def extract_terrain(path):
        try:
            data = path.read_bytes()
            relative, lines = source(path, data), data.decode("utf-8-sig").splitlines()
            terrain, water = decode_geometry(lines)
        except (OSError, ValueError) as exc:
            return None, None, str(exc).replace(str(game), "<game>")
        digest = content_hash(terrain)
        if digest not in written:
            write_json(terrain_path(output, digest), terrain)
            written.add(digest)
        asset = room_asset(lines, terrain, water)
        manifest["room_assets"][relative] = asset
        topology = {key: terrain[key] for key in ("width", "height", "nodes", "shortcuts")}
        return relative, (digest, topology), None

    @cache
    def atlas_sizes(path):
        sizes = {}
        relative, lines = text_source(path)
        for line in lines:
            name, sep, raw = line.partition(":")
            fields = raw.split(",")
            if sep and len(fields) == 4 and all(field.strip().isdigit() for field in fields):
                sizes[name.strip().upper()] = tuple(map(int, fields[2:]))
        return relative, sizes

    written, declarations, world_features = set(), {}, {}
    world_list = list(installed_worlds(provider))
    require(bool(world_list), "No installed world files found")
    for map_id, campaign, code, path in world_list:
        region_key = f"{map_id}/{code}"
        try:
            relative, lines = text_source(path)
            regions = parse_world_lines(lines, campaign)
            sections = world_sections(lines, campaign)
            require(bool(sections["ROOMS"]), "Missing ROOMS section")
            world_features[region_key] = parse_world_details(lines, campaign)
        except (OSError, ValueError) as exc:
            manifest["issues"].append({"kind": "invalid_world", "region": region_key,
                                       "detail": str(exc).replace(str(game), "<game>")})
            continue
        declarations[region_key] = regions
        invalid_rows = [line for line in sections["ROOMS"] if ":" not in line or
                        not ROOM.fullmatch(line.partition(":")[0].strip())]
        if invalid_rows:
            manifest["issues"].append({"kind": "invalid_world_room_rows", "region": region_key,
                                       "rows": invalid_rows})
        story, optional = region_groups(map_id)
        manifest["worlds"][region_key] = {
            "source": relative, "role": "story" if code in story else "optional" if code in optional else "other",
            "campaign": campaign, "variant": "downpour" if map_id.startswith("downpour-") else
            "watcher" if map_id == "watcher" else "base",
            "room_lines": sections["ROOMS"], "conditional_links": sections["CONDITIONAL LINKS"],
            "creature_lines": sections["CREATURES"],
        }
    available = {key.split("/")[0] for key in declarations}
    for map_id in [*BASE, *(f"downpour-{key}" for key in BASE | DLC), *WATCHER]:
        if map_id not in available:
            manifest["issues"].append({"kind": "campaign_without_native_world", "map_id": map_id})
        if map_id in available or map_id in WATCHER:
            story, optional = region_groups(map_id)
            for code in (*story, *optional):
                if f"{map_id}/{code}" not in declarations:
                    manifest["issues"].append({"kind": "region_without_native_world", "region": f"{map_id}/{code}"})

    matched = set()
    for map_id, campaign, code, _ in world_list:
        region_key = f"{map_id}/{code}"
        if region_key not in declarations:
            continue
        tags, spawns = world_features[region_key]
        world = manifest["worlds"][region_key]
        world["spawns_outside_room_list"] = {name: [{"node": i, "entries": entries} for i, entries in by_node.items()]
                                            for name, by_node in spawns.items() if name not in declarations[region_key]}
        replacements = {}
        for line in world["conditional_links"]:
            fields = [field.strip() for field in line.split(":")]
            if len(fields) == 4 and fields[1].upper() == "REPLACEROOM" and campaign_matches(fields[0], campaign):
                replacements[fields[2].upper()] = fields[3].upper()
        files = provider.files(map_id, code)
        atlas_ref, sizes = None, {}
        if files:
            try:
                atlas_ref, sizes = atlas_sizes(files[1])
            except (OSError, UnicodeError) as exc:
                manifest["issues"].append({"kind": "invalid_atlas_rectangles", "region": region_key,
                                           "detail": str(exc).replace(str(game), "<game>")})
        for name, (slots, _) in declarations[region_key].items():
            if room_names and name not in room_names:
                continue
            matched.add(name)
            key = f"{region_key}/{name}"
            file_name = replacements.get(name, name)
            room_file = details.room_path(map_id, file_name, ("",))
            if not room_file:
                rejected[key] = {"reason": "missing_room_file", "file_room": file_name}
                continue
            relative, decoded, error = extract_terrain(room_file)
            if error is not None:
                rejected[key] = {"reason": "invalid_room_file", "detail": error,
                                 "source": room_file.relative_to(assets).as_posix()}
                continue
            digest, terrain = decoded
            width, height = terrain["width"], terrain["height"]
            issues = []
            if name in sizes and sizes[name] != (width, height):
                # The native grid is still self-consistent and can be analyzed without the atlas.
                issues.append("atlas_size_mismatch")
            if name not in sizes:
                issues.append("no_atlas_room_rectangle")
            suffixes = ("_settings-inv", "_settings-sofanthiel") if campaign == "inv" else (f"_settings-{campaign}",)
            settings_file = details.room_path(map_id, file_name, (*suffixes, "_settings"))
            settings_ref, excluded = None, []
            if settings_file:
                try:
                    settings_ref, lines = text_source(settings_file)
                    if settings_ref not in manifest["settings"]:
                        manifest["settings"][settings_ref] = settings_data(lines)
                    settings = manifest["settings"][settings_ref]
                    objects = settings["placed_objects"]
                    filters = list(campaign_filters(
                        [(obj["kind"], *obj["position"], next(iter(obj["data_fields"]), "")) for obj in objects],
                        campaign))
                    excluded = [index for index, obj in enumerate(objects)
                                if obj["kind"] not in UNFILTERED | {"Filter"}
                                and any(hypot(obj["position"][0] - x, obj["position"][1] - y) < radius
                                        for x, y, radius in filters)]
                except (OSError, UnicodeError) as exc:
                    settings_ref = None
                    issues.append("invalid_settings_file")
                    manifest["issues"].append({"kind": "invalid_settings_file", "room": key,
                                               "detail": str(exc).replace(str(game), "<game>")})
            else:
                issues.append("no_room_settings_file")
            nodes = terrain["nodes"]
            baked = manifest["room_assets"][relative]["baked_abstract_nodes"]
            links = world_links(name, slots, terrain, region_key, declarations)
            if any(link["node_tile"] is None for link in links):
                issues.append("world_exit_slot_without_tile_node")
            if sum(node["kind"] == "exit" for node in nodes) > len(slots):
                issues.append("tile_exit_node_without_world_slot")
            rooms[key] = {
                "map_id": map_id, "region": code, "room": name, "terrain": digest,
                "world": world["source"], "room_asset": relative, "settings": settings_ref,
                "atlas_size": sizes.get(name), "atlas_rectangles": atlas_ref,
                "excluded_placed_object_indices": excluded,
                "tags": tags.get(name, []), "links": links, "issues": issues,
                "spawns": [{"node": i, "tile": nodes[i]["tile"] if i < len(nodes) else None,
                            "baked_node_present": baked is not None and i < len(baked["nodes"]),
                            "entries": entries} for i, entries in sorted(spawns.get(name, {}).items())],
            }
    for room in rooms.values():
        for link in room["links"]:
            target = link["target"]
            link["status"] = (
                "disconnected" if target is None else "exported" if target in rooms else
                "rejected" if target in rejected else "outside_selection"
                if room_names and target.rsplit("/", 1)[1] in declarations.get(target.rsplit("/", 1)[0], {})
                else "missing_target"
            )
    for name in sorted(set(room_names) - matched):
        manifest["issues"].append({"kind": "requested_room_not_found", "room": name})
    manifest = seal(manifest)
    write_json(output / MANIFEST, manifest)
    return manifest

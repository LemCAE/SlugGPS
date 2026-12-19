"""Room detail adapter for the same installed assets used by the region atlas."""
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
import json
from base64 import b64encode
from io import BytesIO
from PIL import Image
import math
import re

from .campaigns import region_groups
from .maps import GATE_ROOM, LEGACY_CAMPAIGNS, campaign_lines, has_room_bounds, parse_world, position, read, room_path
from .room_geometry import CARDINAL, load_room, movement_reach, navigation_topology

SAFE_SYMBOL = re.compile(r"[A-Za-z0-9_-]{1,80}")
GATE = re.compile(r"GATE_([A-Z0-9]+)_([A-Z0-9]+)")
SPAWN_PARTS = re.compile(r"-(?![^{}]*\})")
SPAWN_LIST = re.compile(r",(?![^{}]*\})")
FOOD = set("DandelionPeach GooieDuck LillyPuck GlowWeed DangleFruit KarmaFlower Mushroom SlimeMold "
           "SeedCob WaterNut NeedleEgg JellyFish BigJellyFish VultureGrub Hazer DeadHazer "
           "DeadVultureGrub FireEgg EggBugEgg FlyLure".split())
ITEMS = set("BubbleGrass SporePlant FirecrackerPlant FlareBomb Lantern SingularityBomb Spear Rock "
            "ExplosiveSpear ElectricSpear ScavengerBomb Grenade NeedleEgg FireEgg JellyFish "
            "GrappleWorm PuffBall LillyPuck SpearMasterPearl EnergyCell RarefactionCell".split())
TOKENS = {"BlueToken", "GreenToken", "RedToken", "WhiteToken", "GoldToken", "DevToken", "CollectToken", "UnlockToken"}
UNFILTERED = {"CustomDecal", "SuperSlope", "CurvedSlope", "LocalTerrain", "TerrainHandle"}
SPECIES = {
    "lizard": set("green pink blue white black yellow cyan red salamander eel caramel strawberry "
                  "train zoop spitlizard strawberrylizard eellizard trainlizard".split()),
    "insect": set("centipede smallcentipede redcentipede centiwing dropbug eggbug firebug bigspider "
                  "spitterspider smallspider spider mother spider bigneedleworm smallneedleworm lanternmouse "
                  "yeek stowaway".split()),
    "flying": set("vulture kingvulture mirosvulture cicadaa cicadab fly batfly needleworm inspector smallmoth bigmoth".split()),
    "aquatic": set("leech sealeech jungleleech snail jetfish leviathan bigjellyfish aquapede "
                   "garbageworm waterglowworm".split()),
    "scavenger": set("scavenger elitescavenger scavengerelite scavengerking kingscavenger scavengerdisciple scavengertemplar".split()),
}


def group_species(creature):
    key = re.sub(r"[^a-z0-9]", "", creature.lower())
    if key.endswith("lizard"):
        return "lizard"
    if "centipede" in key or "spider" in key:
        return "insect"
    for group, names in SPECIES.items():
        if key in names:
            return group
    return "other"


def split_spawn(text):
    species, *options = [part.strip() for part in SPAWN_PARTS.split(text.strip())]
    attrs = next((option[1:-1] for option in options if option.startswith("{") and option.endswith("}")), "")
    number = next((option for option in reversed(options) if re.fullmatch(r"\d+(?:\.\d+)?", option)), None)
    return species, attrs, number


def conditions(attrs):
    keys = re.split(r"[,;\s]+", attrs.lower())
    return {"night": "night" in keys, "precycle": any(key in ("precycle", "pre_cycle") for key in keys),
            "attributes": attrs or None}


def preview_den(den):
    def creature_entry(name, attrs):
        name = name or "NONE"
        return {"creature": name, "group": group_species(name), **conditions((attrs or "").strip("{}"))}

    entries = []
    for source in den["raw_spawns"]:
        entry = {**creature_entry(source["creature"], source.get("spawn_data")), "count": source["amount"]}
        if source.get("is_lineage") and source.get("lineage"):
            entry["lineage"] = [
                {**creature_entry(name, attrs), "chance": float(chance)} for name, chance, attrs in
                zip(source["lineage"], source["lineage_probs"], source["lineage_data"])
            ]
        entries.append(entry)
    return {**{key: den[key] for key in ("den", "point") if key in den}, "entries": entries}


@lru_cache(maxsize=24)
def world_details(path, campaign):
    return parse_world_details(read(path).splitlines(), campaign)


def parse_world_details(lines, campaign):
    section = ""
    tags, spawns = {}, defaultdict(lambda: defaultdict(list))
    for line in campaign_lines(lines, campaign):
        if line in ("ROOMS", "CREATURES", "CONDITIONAL LINKS"):
            section = line
            continue
        if line.startswith("END "):
            section = ""
            continue
        fields = [part.strip() for part in re.split(r"\s+:\s+", line)]
        if section == "ROOMS" and len(fields) > 2:
            tags[fields[0].upper()] = [tag for field in fields[2:] for tag in re.split(r"\s*,\s*", field) if tag]
        if section != "CREATURES" or len(fields) < 2:
            continue
        if fields[0] == "LINEAGE" and len(fields) >= 4 and fields[2].isdigit():
            entries = []
            for step in SPAWN_LIST.split(fields[3]):
                creature, attrs, chance = split_spawn(step)
                if creature:
                    entries.append({"creature": creature, "group": group_species(creature),
                                    "chance": float(chance) if chance is not None else 0,
                                    **conditions(attrs)})
            if entries:
                spawns[fields[1].upper()][int(fields[2])].append({
                    "lineage": entries, "creature": entries[0]["creature"], "count": 1, "night": len(fields) > 4,
                })
        elif fields[0] != "LINEAGE":
            for entry in SPAWN_LIST.split(fields[1]):
                idx, split, rest = entry.strip().partition("-")
                if not split or not idx.isdigit():
                    continue
                creature, attrs, count = split_spawn(rest)
                if creature:
                    spawns[fields[0].upper()][int(idx)].append({
                        "creature": creature, "group": group_species(creature),
                        "count": int(count) if count is not None and count.isdigit() else 1, **conditions(attrs),
                    })
    return tags, spawns


def chart_tile(room, tile):
    return position(room, tile[0] * 20 + 10, tile[1] * 20 + 10)


def special_groups(specials):
    patches = {"hive": set(), "wormgrass": set()}
    for kind, tile in specials:
        if kind in patches:
            patches[kind].add(tile)
        else:
            yield kind, tile, 1
    for kind, cells in patches.items():
        for origin in sorted(cells):
            if origin not in cells:
                continue
            cells.remove(origin)
            patch = [origin]
            for x, y in patch:
                for dx, dy in CARDINAL:
                    neighbor = (x + dx, y + dy)
                    if neighbor in cells:
                        cells.remove(neighbor)
                        patch.append(neighbor)
            x = sum(cell[0] for cell in patch) / len(patch)
            y = sum(cell[1] for cell in patch) / len(patch)
            point = min(patch, key=lambda cell: ((cell[0] - x) ** 2 + (cell[1] - y) ** 2, cell))
            yield kind, point, len(patch)


def object_group(kind, tags, symbols):
    if kind in FOOD:
        return "food"
    if "Pearl" in kind:
        return "pearl"
    if kind in TOKENS:
        return "unlock"
    if kind == "ScavengerOutpost":
        return "toll"
    if kind == "ScavengerTreasury" and "SCAVTRADER" in tags:
        return "merchant"
    if kind in ITEMS or kind in symbols.get("objects", {}):
        return "items"
    if SAFE_SYMBOL.fullmatch(kind) and not kind.endswith("Filter"):
        return "other"
    return None


def placed_fields(lines):
    split = re.compile(r",\s*(?=[^,\s>]+><)")
    for line in lines:
        if not line.startswith("PlacedObjects:"):
            continue
        for entry in split.split(line.partition(":")[2].strip()):
            entry = entry.strip().removesuffix(",")
            if entry:
                yield entry.split("><")


def placed_rows(lines):
    for fields in placed_fields(lines):
        if len(fields) < 3:
            continue
        try:
            x, y = map(float, fields[1:3])
        except ValueError:
            continue
        yield fields[0], x, y, fields[3] if len(fields) > 3 else ""


def campaign_filters(rows, campaign):
    for kind, x, y, data in rows:
        fields = data.split("~")
        if kind != "Filter" or len(fields) < 5:
            continue
        selector = fields[4].lower()
        if selector.isdigit():
            allowed = {name for index, name in LEGACY_CAMPAIGNS.items()
                       if int(index) < len(selector) and selector[int(index)] == "1"}
            excluded = campaign not in allowed
        else:
            excluded = campaign in selector.split("|")
        if excluded:
            try:
                yield x, y, math.hypot(*map(float, fields[:2]))
            except ValueError:
                continue


def read_objects(settings, room, tags, symbols, campaign):
    if not settings:
        return []
    rows = list(placed_rows(read(settings).splitlines()))
    filters = list(campaign_filters(rows, campaign))
    found = []
    for kind, x, y, data in rows:
        group = object_group(kind, tags, symbols)
        if not group or not (0 <= x <= room["width"] * 20 and 0 <= y <= room["height"] * 20):
            continue
        if kind not in UNFILTERED and any(math.hypot(x - cx, y - cy) < radius for cx, cy, radius in filters):
            continue
        sprite = next((symbols[key][kind] for key in ("objects", "mechanical", "decorative")
                       if kind in symbols.get(key, {})), None)
        found.append({"kind": kind, "group": group, "point": position(room, x, y), "sprite": sprite,
                      "condition": data[:100] if group in ("pearl", "unlock") else None})
    return found


class InstalledDetails:
    def __init__(self, provider):
        self.maps = provider
        self.flat_locks = [Lock() for _ in range(32)]
        self.cached_flat = lru_cache(maxsize=8)(self._load_flat)
        self.disk_hits = 0
        self.symbol_root = provider.cache.parent / "map-symbols"

    @lru_cache(maxsize=1)
    def symbols(self):
        manifest = self.symbol_root / "manifest.json"
        if not manifest.is_file():
            return {}
        return json.loads(read(manifest))

    def room_path(self, map_id, room, suffixes):
        return room_path(self.maps.game, map_id, room, suffixes)

    @lru_cache(maxsize=192)
    def navigation_room(self, map_id, code, name):
        region = self.maps.region(map_id, code)
        room = region["rooms"].get(name) if region and region["source"] == "installed_game" else None
        path = self.room_path(map_id, name, ("",)) if has_room_bounds(room) else None
        if not path:
            return None
        try:
            topology = navigation_topology(path)
        except (OSError, ValueError):
            return None
        if (topology.width, topology.height) != (room["width"], room["height"]):
            return None
        return room, topology, path

    def room_zone(self, map_id, code, name, point, *, at_exit=False):
        entry = self.navigation_room(map_id, code, name) if point is not None else None
        if entry is None:
            return None
        room, topology, _ = entry
        x, y = math.floor(point[1] - room["x"]), math.floor(point[0] - room["y"])
        return topology.zone(x, y, at_exit=at_exit)

    def traversal(self, map_id, code, name, entry, exit_point):
        nav = self.navigation_room(map_id, code, name) if entry is not None and exit_point is not None else None
        if nav is None:
            return ("unverified",)
        room, topology, path = nav
        start = math.floor(entry[1] - room["x"]), math.floor(entry[0] - room["y"])
        end = math.floor(exit_point[1] - room["x"]), math.floor(exit_point[0] - room["y"])
        start_zone, end_zone = topology.zone(*start), topology.zone(*end, at_exit=True)
        if start_zone is None or end_zone is None:
            return ("unverified",)
        if start_zone != end_zone:
            return None
        end_index = end[1] * topology.width + end[0]
        supported = movement_reach(path, start, False)[end_index]
        conditions = []
        if not supported:
            conditions.append("ascent" if end[1] > start[1] + 2 else "movement")
        if topology.grass and not movement_reach(path, start, True)[end_index]:
            grass_on_leg = any(min(start[0], end[0]) <= x <= max(start[0], end[0])
                               and min(start[1], end[1]) - 6 <= y <= max(start[1], end[1]) + 6
                               and topology.zone(x, y) == start_zone
                               for x, y in topology.grass)
            if supported or grass_on_leg:
                conditions.append("rain_deer" if self.has_rain_deer(map_id, code) else "worm_grass")
        return tuple(conditions)

    @lru_cache(maxsize=24)
    def has_rain_deer(self, map_id, code):
        _, _, spawns = self.world(map_id, code)
        return any(entry["creature"].lower() in ("deer", "raindeer", "rain deer")
                   for dens in spawns.values() for entries in dens.values() for entry in entries)

    def gate_exit(self, map_id, code, name, target_region):
        detail = self.room_detail(map_id, code, name)
        return next((marker["point"] for marker in detail.get("markers", ()) if marker["kind"] == "gate_crossing"
                     and marker["target"]["region"] == target_region), None)

    @lru_cache(maxsize=24)
    def world(self, map_id, code):
        world = self.maps.files(map_id, code)[3]
        campaign = map_id.split("-")[-1]
        tags, spawns = world_details(world, campaign)
        return parse_world(world, campaign), tags, spawns

    def flat_image(self, map_id, code, palette="light-walls"):
        region = self.maps.region(map_id, code)
        if not region or not region.get("flat"):
            return None
        key = (map_id, code, palette)
        with self.flat_locks[hash(key) % len(self.flat_locks)]:
            return self.cached_flat(*key)

    def _load_flat(self, map_id, code, palette):
        region = self.maps.region(map_id, code)
        # Geometry depends on actual room files, including mod overrides.
        inputs = []
        for name, room in region["rooms"].items():
            if not has_room_bounds(room) or "flat" not in room:
                continue
            path = self.room_path(map_id, name, ("",))
            stat = path.stat() if path else None
            inputs.append((name, room["flat"], room["width"], room["height"],
                           str(path), stat and (stat.st_size, stat.st_mtime_ns)))
        key = json.dumps(["flat-v2", region["flat"], palette, inputs])
        output = self.maps.cache / (sha256(key.encode()).hexdigest() + ".svg")
        if output.is_file():
            svg = output.read_text(encoding="utf8")
            if svg.startswith("<svg ") and svg.endswith("</svg>"):
                self.disk_hits += 1
                return svg
        svg = self._render_flat(map_id, code, palette, region)
        output.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=output.parent, delete=False) as file:
            temporary = Path(file.name)
        try:
            temporary.write_text(svg, encoding="utf8")
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
        return svg

    def _render_flat(self, map_id, code, palette, region):
        height, width = region["flat"]["bounds"][1]
        walls, air = ("#233833", "#53706b") if palette == "dark-walls" else ("#53706b", "#233833")
        parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">']
        for room in region["rooms"].values():
            if not has_room_bounds(room) or "flat" not in room:
                continue
            y, x = room["flat"]
            w, h = room["width"], room["height"]
            parts.append(f'<g transform="translate({x} {height - y - h})">')
            detail = self.room_detail(map_id, code, room["id"])
            geometry = detail.get("geometry")
            if geometry:
                parts.append(f'<rect width="{w}" height="{h}" fill="{air}"/>')
                if (water := geometry["water"]) is not None:
                    parts.append(f'<rect width="{w}" y="{h - water - 1}" height="{water + 1}" fill="#315758"/>')
                for key, fill in (("background", "#2c4540"), ("walls", walls)):
                    if geometry[key]:
                        parts.append(f'<path fill="{fill}" d="{geometry[key]}"/>')
            elif detail.get("reason") == "atlas_size_mismatch":
                # Use the atlas rectangle only for display. No inferred tile coordinates.
                layer = self.maps.layer_image(map_id, code, room["layer"], palette)
                with Image.open(layer) as atlas:
                    left, bottom = room["x"], atlas.height - room["y"]
                    crop = atlas.crop((left, bottom - h, left + w, bottom))
                buffer = BytesIO()
                crop.save(buffer, "PNG")
                encoded = b64encode(buffer.getvalue()).decode("ascii")
                parts.append(f'<rect width="{w}" height="{h}" fill="{air}"/>')
                parts.append(f'<image width="{w}" height="{h}" style="image-rendering:pixelated" '
                             f'href="data:image/png;base64,{encoded}"/>')
            else:
                parts.append(f'<rect width="{w}" height="{h}" fill="#233833" stroke="#66827a" '
                             'stroke-width="0.5" stroke-dasharray="2 2"/>')
            parts.append('</g>')
        parts.append('</svg>')
        return ''.join(parts)

    def destination(self, dataset, links, room, kind, index, endpoint):
        if kind == "normal":
            return {"room": room["id"], "region": dataset["id"], "point": chart_tile(room, endpoint),
                    "tile": endpoint}, kind
        if kind != "exit" or index is None:
            return None, kind
        name, code, map_id = room["id"], dataset["id"], dataset["map_id"]
        fields = links.get(name, ([], None))[0]
        target = fields[index] if index < len(fields) else None
        if target in dataset["rooms"]:
            paired_room = dataset["rooms"][target]
            if not has_room_bounds(paired_room):
                return {"room": target, "region": code, "point": None, "tile": None}, kind
            candidates = [edge for edge in dataset["connections"][name] if edge["target"] == target]
            matched = next((edge for edge in candidates if edge.get("exit_slot") == index), None)
            if matched is None:
                matched = next((edge for edge in candidates if edge.get("arrival") is not None), None)
            reverse = matched["arrival"] if matched else None
            tile = (round(reverse[1] - paired_room["x"] - .5), round(reverse[0] - paired_room["y"] - .5)) if reverse else None
            return {"room": target, "region": code, "point": reverse, "tile": tile}, kind
        gate = GATE_ROOM.fullmatch(name)
        if gate:
            other = (self.maps.resolve_gate_partner(map_id, code, name)
                     if hasattr(self.maps, "resolve_gate_partner") else None)
            if other and other != code:
                remote_world = self.world(map_id, other)[0]
                remote_fields = remote_world.get(name, ([], None))[0]
                if index < len(remote_fields) and remote_fields[index] in remote_world:
                    region = self.maps.region(map_id, other)
                    remote_room = region["rooms"].get(name) if region and region["source"] == "installed_game" else None
                    if remote_room is not None and remote_fields[index] in region["rooms"]:
                        if has_room_bounds(remote_room):
                            remote_point, remote_tile = chart_tile(remote_room, endpoint), endpoint
                        else:
                            remote_point, remote_tile = None, None
                        return {"room": name, "region": other, "point": remote_point,
                                "tile": remote_tile, "next_room": remote_fields[index]}, "gate_crossing"
        return None, "sealed" if target == "DISCONNECTED" else "exit"

    @lru_cache(maxsize=32)
    def echoes(self, map_id, code):
        region = self.maps.region(map_id, code)
        story, optional = region_groups(map_id)
        if region["source"] != "installed_game" or (code not in story and code not in optional):
            return {}
        campaign = map_id.split("-")[-1]
        result = {}
        # Candidate IDs from the 1.11.8 base and Downpour GhostSpot records.
        # Read only the selected campaign's placements, never infer a location from the ID.
        candidates = ("CC_C12", "CL_D05", "LC_HIGHESTPOINT", "LF_B01", "MS_COMMS",
                      "SB_A10", "SH_A08", "SI_B11", "SL_WALL06", "UG_C02", "UW_A14")
        for name in candidates:
            if name not in region["rooms"]:
                continue
            settings = self.room_path(map_id, name, (f"_settings-{campaign}", "_settings"))
            if not settings:
                continue
            path = self.room_path(map_id, name, ("",))
            room = region["rooms"][name]
            if not path or not has_room_bounds(room):
                continue
            with path.open(encoding="utf-8-sig", errors="replace") as stream:
                stream.readline()
                dimensions = stream.readline().strip().split("|", 1)[0]
            if dimensions != f'{room["width"]}*{room["height"]}':
                continue
            for item in read_objects(settings, room, (), self.symbols(), campaign):
                if item["kind"] == "GhostSpot":
                    result[name] = item
        return result

    @lru_cache(maxsize=128)
    def room_detail(self, map_id, code, name):
        region = self.maps.region(map_id, code)
        room = region["rooms"][name]
        if region["source"] == "community_preview":
            return {"available": True, "tags": room.get("preview_tags", []), "anchor": room.get("poi_point"),
                    "geometry": None, "markers": [], "objects": [], "unmapped_spawns": [],
                    "spawns": [preview_den(den) for den in room.get("preview_spawns", [])]}
        links, world_tags, spawns = self.world(map_id, code)
        tags = world_tags.get(name, [])
        if not has_room_bounds(room):
            return {"available": False, "reason": "missing_atlas_rect", "tags": tags}
        path = self.room_path(map_id, name, ("",))
        if not path:
            return {"available": False, "reason": "missing_room_file", "tags": tags}
        try:
            width, height, nodes, entrances, specials, geometry = load_room(path)
        except (OSError, ValueError):
            return {"available": False, "reason": "invalid_room_file", "tags": tags}
        if (width, height) != (room["width"], room["height"]):
            return {"available": False, "reason": "atlas_size_mismatch", "tags": tags}
        campaign = map_id.split("-")[-1]
        properties = self.room_path(map_id, name, (f"_settings-{campaign}", "_settings"))
        markers, den_entrances = [], {}
        for kind, first, end, trace, node in entrances:
            target, rendered_kind = self.destination(region, links, room, kind, node, first if kind == "exit" else end)
            if kind == "den" and node is not None:
                den_entrances[node] = chart_tile(room, first)
            markers.append({
                "id": f"{first[0]}:{first[1]}", "kind": rendered_kind, "tile": first, "point": chart_tile(room, first),
                "end": chart_tile(room, end), "target": target, "path": [chart_tile(room, point) for point in trace],
            })
        for kind, tile, tile_count in special_groups(specials):
            markers.append({"id": f"{tile[0]}:{tile[1]}/{kind}", "kind": kind,
                            "tile": tile, "point": chart_tile(room, tile), "tile_count": tile_count})
        anchor = chart_tile(room, nodes[0]) if nodes else None
        entrance = next((marker["point"] for marker in markers if marker["kind"] == "exit"), None)
        if room["poi"] and entrance:
            anchor = entrance
        objects = read_objects(properties, room, tags, self.symbols(), campaign)
        for tag, group in (("SCAVTRADER", "merchant"), ("SCAVOUTPOST", "toll")):
            if entrance and tag in tags and not any(obj["group"] == group for obj in objects):
                objects.append({"kind": tag, "group": group, "point": entrance,
                                "sprite": None, "placement": "entrance"})
        return {"available": True, "tags": tags, "geometry": geometry, "markers": markers,
                "anchor": anchor, "objects": objects,
                "spawns": [{"den": index, "tile": nodes[index], "point": chart_tile(room, nodes[index]),
                            "entrance": den_entrances.get(index), "entries": entries}
                           for index, entries in spawns.get(name, {}).items() if index < len(nodes)],
                "unmapped_spawns": [{"den": index, "entries": entries}
                                    for index, entries in spawns.get(name, {}).items() if index >= len(nodes)]}

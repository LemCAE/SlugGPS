from collections import deque
from functools import lru_cache
from hashlib import sha256
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
import re

from PIL import Image

from tools.discovery import ASSETS
from .campaigns import BASE, DLC, WATCHER, SLUGCATS, canonical_campaign, map_choice, region_groups
from .watcher import WatcherArchive
REGION_LABELS = {
    "SU": "郊区", "HI": "工业区", "DS": "排水系统", "CC": "烟囱天篷",
    "GW": "垃圾堆", "SI": "空中群岛", "SH": "阴影城堡", "SL": "海岸线",
    "LF": "农场阵列", "UW": "外部", "SB": "地下", "SS": "五块卵石",
    "OE": "外缘", "LC": "大都会", "MS": "垃圾荒海", "RM": "消融巨构",
    "LM": "仰望皓月", "DM": "仰望皓月", "CL": "静寂构造", "UG": "地下管道",
    "VS": "管道堆场", "HR": "地平线",
}
ROOM = re.compile(r"^[A-Za-z0-9_ -]+$")
CAMPAIGN_FILTER = re.compile(r"^\(([^)]+)\)\s*(.*)$")
LEGACY_CAMPAIGNS = {"0": "white", "1": "yellow", "2": "red", "3": "night"}


def read(path):
    return path.read_text(encoding="utf-8-sig", errors="replace")


def campaign_matches(selector, campaign):
    names = selector.lower().strip()
    excludes = names.startswith(("x-", "!"))
    names = names.removeprefix("x-").removeprefix("!")
    included = canonical_campaign(campaign) in (canonical_campaign(LEGACY_CAMPAIGNS.get(name, name))
                                                for name in re.split(r"\s*,\s*", names))
    return included != excludes


def campaign_lines(lines, campaign):
    for line in lines:
        line = line.split("//", 1)[0].strip()
        match = CAMPAIGN_FILTER.match(line)
        if match:
            if not campaign_matches(match[1], campaign):
                continue
            line = match[2]
        if line:
            yield line


def parse_world(path, campaign):
    section = ""
    rooms = {}
    hidden = set()
    exclusive: dict[str, bool] = {}
    overrides = []
    for line in campaign_lines(read(path).splitlines(), campaign):
        if line in ("ROOMS", "CONDITIONAL LINKS", "CREATURES"):
            section = line
            continue
        if line.startswith("END "):
            section = ""
            continue
        parts = [part.strip() for part in line.split(":")]
        if section == "ROOMS" and len(parts) >= 2 and ROOM.fullmatch(parts[0]):
            tags = parts[2].upper() if len(parts) > 2 else ""
            links = [item.strip().upper() for item in parts[1].split(",")]
            rooms[parts[0].upper()] = (
                links, "shelter" if "SHELTER" in tags else "gate" if "GATE" in tags else None
            )
        if section == "CONDITIONAL LINKS" and len(parts) >= 3:
            enabled = campaign_matches(parts[0], campaign)
            action = parts[1].upper()
            if action == "EXCLUSIVEROOM":
                room = parts[2].upper()
                exclusive[room] = exclusive.get(room, False) or enabled
            if action == "HIDEROOM" and enabled:
                hidden.add(parts[2].upper())
            if enabled and len(parts) == 4 and action not in {"HIDEROOM", "EXCLUSIVEROOM"}:
                overrides.append(tuple(part.upper() for part in parts[1:]))
    for source, old, new in overrides:
        if source in rooms and old in rooms[source][0]:
            exits = rooms[source][0]
            exits[exits.index(old)] = new
    return {key: value for key, value in rooms.items() if key not in hidden and exclusive.get(key, True)}


def position(room, x, y):
    return [round(room["y"] + y / 20, 3), round(room["x"] + x / 20, 3)]


def center(room):
    return position(room, room["width"] * 10, room["height"] * 10)


def flat_layout(rooms, origins, connections):
    if not rooms or not rooms.keys() <= origins.keys():
        return None
    placed = {}
    # Keep normally connected rooms at their authored positions ahead of alternate rooms.
    for name in sorted(rooms, key=lambda key: (not connections[key], key)):
        room = rooms[name]
        x, y = origins[name]
        right, top = x + room["width"], y + room["height"]
        for left, bottom, edge, ceiling in sorted(placed.values()):
            if left < right and x < edge and bottom < top and y < ceiling:
                x = edge + 5
                right = x + room["width"]
        placed[name] = x, y, right, top
    left = min(box[0] for box in placed.values())
    bottom = min(box[1] for box in placed.values())
    for name, (x, y, _, _) in placed.items():
        rooms[name]["flat"] = [y - bottom, x - left]
    return [[0, 0], [max(box[3] for box in placed.values()) - bottom,
                     max(box[2] for box in placed.values()) - left]]


class InstalledMapProvider:
    def __init__(self, game: Path | None, cache: Path):
        self.game = game
        self.cache = cache
        self.base = game / ASSETS / "world" if game else None
        self.dlc = game / ASSETS / "mods/moreslugcats/world" if game else None
        self.watcher = game / ASSETS / "mods/watcher/world" if game else None
        self.merged = game / ASSETS / "mergedmods/world" if game else None
        self.watcher_archive = WatcherArchive(cache.parent / "watcher-preview")
        version = game / ASSETS / "GameVersion.txt" if game else None
        self.version = read(version).strip() if version and version.is_file() else None
        self.catalog = {}
        if self.base:
            self.catalog = self._index()

    def _index(self):
        def codes(root):
            return ({p.name for p in root.iterdir() if p.is_dir() and re.fullmatch("[a-z0-9]{2,4}", p.name)}
                    if root.is_dir() else set())

        variants = (
            ("", BASE, codes(self.base), [self.base], [self.base]),
            ("downpour-", BASE | DLC, codes(self.base) | codes(self.dlc) if self.dlc.is_dir() else set(),
             [self.dlc, self.base], [self.merged, self.dlc, self.base]),
            ("", WATCHER, codes(self.watcher) | codes(self.merged) | codes(self.base),
             [self.watcher, self.merged, self.base], [self.watcher, self.merged, self.base]),
        )
        entries = {}
        for prefix, campaigns, candidates, layers, world_roots in variants:
            for campaign, code in ((campaign, code) for campaign in campaigns for code in sorted(candidates)):
                bundle = None
                specific = ("-inv", "-sofanthiel") if campaign == "inv" else (f"-{campaign}",)
                for root in layers:
                    suffixes = specific if campaign == "watcher" and root != self.watcher else (*specific, "")
                    directory = root / code
                    for suffix in suffixes:
                        files = (directory / f"map_{code}{suffix}.png",
                                 directory / f"map_image_{code}{suffix}.txt",
                                 directory / f"map_{code}{suffix}.txt")
                        if all(path.is_file() for path in files):
                            bundle = files
                            break
                    if bundle:
                        break
                if not bundle:
                    continue
                world = next((p for root in world_roots if (p := root / code / f"world_{code}.txt").is_file()), None)
                if not world:
                    continue
                english_path = next(
                    (p for root in layers for suffix in (*specific, "")
                     if (p := root / code / f"displayname{suffix}.txt").is_file()), None
                )
                entries.setdefault(prefix + campaign, {})[code.upper()] = (
                    *bundle, world, read(english_path).strip() if english_path else code.upper()
                )
        return entries

    def maps(self):
        entries = []
        for key in dict.fromkeys([*self.catalog, "watcher"]):
            campaign = key.split("-")[-1]
            label, english, icon, mode = SLUGCATS[campaign]
            regions = self.regions(key)
            native = len(self.catalog.get(key, {}))
            entries.append({"id": key, "campaign": campaign,
                            "variant": "watcher" if key == "watcher" else "downpour" if "-" in key else "base",
                            "name": label, "english": english, "icon": icon, "mode": mode,
                            "region_count": len(regions), "native_region_count": native})
        return entries

    def regions(self, map_id):
        installed = self.catalog.get(map_id)
        if installed is None and map_id != "watcher":
            return None
        installed = installed or {}
        records = dict(self.watcher_archive.regions) if map_id == "watcher" else {}
        records.update({code: entry[-1] for code, entry in installed.items()})
        story, optional = region_groups(map_id)
        return [{"id": key, "name": REGION_LABELS.get(key, records[key]), "english": records[key],
                 "role": "story" if key in story else "optional" if key in optional else "other",
                 "source": "installed_game" if key in installed else "community_preview"}
                for key in dict.fromkeys([*story, *optional, *sorted(records)]) if key in records]

    def files(self, map_id, code):
        return self.catalog.get(map_id, {}).get(code)

    @lru_cache(maxsize=32)
    def region(self, map_id, code):
        files = self.files(map_id, code)
        if files is None:
            return self.watcher_archive.load(code) if map_id == "watcher" else None
        atlas, rect_file, layout_file, world, english = files
        with Image.open(atlas) as image:
            width, total_height = image.size
        if total_height % 3:
            raise ValueError(f"{code}: expected a three-layer atlas")
        height = total_height // 3
        layout, dev_origins = {}, {}
        endpoint_tiles = {}
        for line in read(layout_file).splitlines():
            name, separator, raw = line.partition(":")
            if not separator:
                continue
            if name.strip() == "Connection":
                fields = [field.strip() for field in raw.split(",")]
                if len(fields) >= 6 and all(re.fullmatch(r"-?\d+", f) for f in fields[2:6]):
                    a, b, ax, ay, bx, by = fields[:6]
                    directions = fields[6:8]
                    for index, (source, target, x, y) in enumerate(((a, b, ax, ay), (b, a, bx, by))):
                        direction = directions[index] if index < len(directions) else ""
                        endpoint_tiles[source.upper(), target.upper()] = (
                            int(x), int(y), int(direction) if direction in {"0", "1", "2", "3"} else None
                        )
            else:
                fields = raw.strip().split("><")
                if len(fields) >= 5 and fields[4].strip() in {"0", "1", "2"}:
                    name = name.strip().upper()
                    layout[name] = int(fields[4])
                    try:
                        dev_x, dev_y = map(float, fields[2:4])
                    except ValueError:
                        continue
                    if all(isfinite(value) for value in (dev_x, dev_y)):
                        dev_origins[name] = (round(dev_x / 2), round(dev_y / 2))
        game_rooms = parse_world(world, map_id.split("-")[-1])
        rooms = {}
        for line in read(rect_file).splitlines():
            raw_name, separator, raw = line.partition(":")
            name = raw_name.strip().upper()
            numbers = raw.strip().split(",")
            if not separator or len(numbers) != 4 or not all(n.strip().isdigit() for n in numbers):
                continue
            if name not in game_rooms:
                continue
            x, atlas_y, w, h = map(int, numbers)
            depth = layout.get(name)
            if depth is None:
                continue
            y = atlas_y - depth * height
            if not (w > 0 and h > 0 and 0 <= x <= width - w and 0 <= y <= height - h):
                continue
            rooms[name] = {"id": name, "x": x, "y": y, "width": w, "height": h, "layer": depth,
                           "poi": game_rooms[name][1]}
        connections = {}

        def endpoint(source, target):
            tile = endpoint_tiles.get((source, target))
            room = rooms[source]
            if tile and 0 <= tile[0] < room["width"] and 0 <= tile[1] < room["height"]:
                return position(room, tile[0] * 20 + 10, tile[1] * 20 + 10), tile[2]
            return None, None

        for source in rooms:
            room = rooms[source]
            outgoing = game_rooms[source][0]
            edges = []
            for target in dict.fromkeys(outgoing):
                if target not in rooms:
                    continue
                exit_point, direction = endpoint(source, target)
                arrival, arrival_direction = endpoint(target, source)
                edges.append({"target": target, "exit": exit_point,
                              "arrival": arrival, "direction": direction, "arrival_direction": arrival_direction,
                              "one_way": source not in game_rooms[target][0],
                              "availability": "unknown" if room["poi"] == "gate" or rooms[target]["poi"] == "gate" else "layout"})
            connections[source] = edges
        url = f"/api/maps/{map_id}/regions/{code}/layers"
        revision = atlas.stat().st_mtime_ns
        flat_bounds = flat_layout(rooms, dev_origins, connections)
        return {
            "id": code, "map_id": map_id, "english": english, "name": REGION_LABELS.get(code, english),
            "bounds": [[0, 0], [height, width]], "rooms": rooms, "connections": connections,
            "layers": [{"id": i, "image": f"{url}/{i}.png?rev={revision}"} for i in range(3)],
            "flat": {"bounds": flat_bounds, "image": f"{url}/flat.svg?rev={revision}-{layout_file.stat().st_mtime_ns}"}
            if flat_bounds else None,
            "source": "installed_game", "version": self.version,
        }

    def layer_image(self, map_id, code, layer, palette_mode="light-walls"):
        files = self.files(map_id, code)
        if not files or layer not in range(3):
            return None
        atlas = files[0]
        info = atlas.stat()
        key = f"v2|{atlas}|{info.st_mtime_ns}|{info.st_size}|{layer}"
        if palette_mode == "dark-walls":
            key += "|dark-walls"
        output = self.cache / (sha256(key.encode()).hexdigest() + ".png")
        if output.is_file():
            return output
        self.cache.mkdir(parents=True, exist_ok=True)
        palette = [(0, 0, 0, 0)] * 256
        palette[:8] = [(0, 0, 0, 0), (83, 112, 107, 255), (38, 67, 63, 240), (63, 91, 83, 245),
                       (64, 121, 128, 255), (48, 97, 105, 246), (50, 82, 76, 245), (58, 93, 94, 240)]
        if palette_mode == "dark-walls":
            solid, air = palette[1:3]
            palette[1:3] = [(*air[:3], solid[3]), (*solid[:3], air[3])]
        with Image.open(atlas) as image:
            width, full_height = image.size
            if full_height % 3:
                raise ValueError("Invalid depth atlas")
            height = full_height // 3
            top = (2 - layer) * height
            crop = image.crop((0, top, width, top + height)).convert("RGB")
            colors = crop.getcolors(512)
            if not colors:
                raise ValueError("Unrecognized in-game map palette")
            indexed = crop.quantize(colors=max(2, min(256, len(colors))))
            rgb_palette = indexed.getpalette()
            lut = []
            for red, green, blue in zip(rgb_palette[::3], rgb_palette[1::3], rgb_palette[2::3]):
                if green >= 128:
                    shade = 0
                elif blue >= 128:
                    shade = 4 if red >= 192 else 5
                elif red >= 192:
                    shade = 2
                else:
                    shade = 3 if red >= 64 else 1
                lut.append(palette[shade])
            indexed.putpalette([component for rgba in lut for component in rgba], "RGBA")
            with NamedTemporaryFile(dir=self.cache, suffix=".png", delete=False) as temporary:
                name = Path(temporary.name)
                indexed.convert("RGBA").save(temporary, format="PNG", optimize=True)
        try:
            name.replace(output)
        finally:
            name.unlink(missing_ok=True)
        return output

    def resolve(self, map_id, code, player, game_version):
        if not map_id or not code or not player.room:
            return {"precision": "unavailable"}
        region = self.region(map_id, code)
        room = region["rooms"].get(player.room.upper()) if region else None
        if not room:
            return {"precision": "unavailable"}
        matching_room = (
            region["source"] == "installed_game" and self.version is not None and game_version == self.version
            and player.realized is True
            and (room["width"], room["height"]) == (player.width_tiles, player.height_tiles)
        )
        precision, point = "room", center(room)
        if matching_room and player.in_shortcut is True:
            x, y = player.shortcut_tile_x, player.shortcut_tile_y
            if x is not None and y is not None and x < room["width"] and y < room["height"]:
                precision, point = "shortcut", position(room, x * 20 + 10, y * 20 + 10)
        elif (matching_room and player.in_shortcut is False and player.x is not None and player.y is not None
              and 0 <= player.x <= room["width"] * 20 and 0 <= player.y <= room["height"] * 20):
            precision, point = "position", position(room, player.x, player.y)
        return {"precision": precision, "room": room["id"], "layer": room["layer"], "point": point}

    def resolve_creature(self, map_id, code, creature, game_version):
        room_name = creature.get("room")
        if not map_id or not code or not room_name:
            return {"precision": "unavailable"}
        target_code = code.upper()
        creature_region = creature.get("region")
        if creature_region and creature_region.upper() != target_code:
            return {"precision": "unavailable", "reason": "region_mismatch"}
        region = self.region(map_id, target_code)
        room = region["rooms"].get(room_name.upper()) if region else None
        if not room:
            return {"precision": "unavailable"}
        width_tiles = creature.get("width_tiles")
        height_tiles = creature.get("height_tiles")
        size_matches = (width_tiles is None and height_tiles is None) or (width_tiles, height_tiles) == (
            room["width"], room["height"]
        )
        matching_room = (
            region["source"] == "installed_game"
            and self.version is not None
            and game_version == self.version
            and size_matches
        )
        reported = creature.get("precision")
        if creature.get("in_den") is True or reported == "unavailable":
            return {"precision": "room", "room": room["id"], "layer": room["layer"]}
        if creature.get("in_shortcut") is True:
            sx, sy = creature.get("shortcut_tile_x"), creature.get("shortcut_tile_y")
            if (matching_room and sx is not None and sy is not None
                    and 0 <= sx < room["width"] and 0 <= sy < room["height"]):
                return {"precision": "tile", "source_kind": "shortcut", "room": room["id"],
                        "layer": room["layer"], "point": position(room, sx * 20 + 10, sy * 20 + 10)}
            return {"precision": "room", "room": room["id"], "layer": room["layer"]}
        if creature.get("realized") is True and reported == "precise":
            x, y = creature.get("x"), creature.get("y")
            if (matching_room and width_tiles == room["width"] and height_tiles == room["height"]
                    and x is not None and y is not None
                    and -20 <= x <= room["width"] * 20 + 20 and -20 <= y <= room["height"] * 20 + 20):
                cx = min(max(float(x), 0.0), room["width"] * 20.0)
                cy = min(max(float(y), 0.0), room["height"] * 20.0)
                return {"precision": "precise", "room": room["id"], "layer": room["layer"],
                        "point": position(room, cx, cy)}
            return {"precision": "room", "room": room["id"], "layer": room["layer"]}
        if reported == "tile":
            tx, ty = creature.get("tile_x"), creature.get("tile_y")
            if matching_room and tx is not None and ty is not None and 0 <= tx < room["width"] and 0 <= ty < room["height"]:
                return {"precision": "tile", "room": room["id"], "layer": room["layer"],
                        "point": position(room, tx * 20 + 10, ty * 20 + 10)}
        return {"precision": "room", "room": room["id"], "layer": room["layer"]}


def find_route(region, start, target):
    rooms = region["rooms"]
    if start not in rooms or target != "@shelter" and target not in rooms:
        raise ValueError("unknown_room")
    visited = {start: None}
    queue = deque([start])
    while queue:
        room = queue.popleft()
        if room == target or target == "@shelter" and rooms[room]["poi"] == "shelter":
            path = [room]
            links = []
            while visited[room]:
                room, link = visited[room]
                links.append(link)
                path.append(room)
            return {"rooms": path[::-1], "links": links[::-1], "availability": "unverified_in_game"}
        for edge in region["connections"].get(room, []):
            next_room = edge["target"]
            if next_room not in visited and edge["availability"] != "blocked":
                visited[next_room] = (room, edge)
                queue.append(next_room)
    raise ValueError("no_route")


def find_region_route(provider, map_id, start_region, start, target_region, target):
    if start_region == target_region:
        data = provider.region(map_id, start_region)
        result = find_route(data, start, target)
        result["steps"] = [{"region": start_region, "room": room} for room in result["rooms"]]
        result["total_steps"] = len(result["links"])
        return result
    start_data = provider.region(map_id, start_region)
    target_data = provider.region(map_id, target_region)
    if not start_data or not target_data or start not in start_data["rooms"] or target not in target_data["rooms"]:
        raise ValueError("unknown_room")
    regions = {start_region: start_data, target_region: target_data}
    initial = (start_region, start)
    final = (target_region, target)
    before = {initial: None}
    pending = deque([initial])
    while pending:
        node = pending.popleft()
        if node == final:
            steps = [final]
            links = []
            while before[node] is not None:
                node, edge = before[node]
                steps.append(node)
                links.append(edge)
            steps.reverse()
            links.reverse()
            first_crossing = next(index for index, edge in enumerate(links) if edge["availability"] == "region_gate")
            return {"rooms": [room for code, room in steps[:first_crossing + 1]], "links": links[:first_crossing],
                    "steps": [{"region": code, "room": room} for code, room in steps],
                    "total_steps": len(links), "availability": "unverified_in_game",
                    "transition": {"gate": steps[first_crossing][1], "region": steps[first_crossing + 1][0]}}
        code, room = node
        data = regions[code]
        choices = [((code, edge["target"]), edge) for edge in data["connections"][room]
                   if edge["availability"] != "blocked"]
        gate = re.fullmatch(r"GATE_([A-Z0-9]+)_([A-Z0-9]+)", room)
        if gate and code in gate.groups() and data["rooms"][room]["poi"] == "gate":
            other = gate[2] if gate[1] == code else gate[1]
            if other not in regions:
                regions[other] = provider.region(map_id, other)
            other_data = regions[other]
            if (other_data and other_data.get("source") != "community_preview"
                    and other_data["rooms"].get(room, {}).get("poi") == "gate"):
                choices.append(((other, room), {"target": room, "exit": None,
                                                "one_way": None, "availability": "region_gate"}))
        for step, edge in choices:
            if step not in before:
                before[step] = (node, edge)
                pending.append(step)
    raise ValueError("no_route")

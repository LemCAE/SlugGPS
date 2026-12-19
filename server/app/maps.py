from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
import json
import re

from PIL import Image

from tools.discovery import ASSETS
from .campaigns import BASE, DLC, WATCHER, SLUGCATS, canonical_campaign, map_choice, region_groups
from .flat_guides import apply_guide_with_status, GUIDES, CAMPAIGN_GUIDES
from .flat_placement import improve_flat_placement
from .room_geometry import read_room_tiles
from .route_search import shortest_path
from .watcher import WatcherArchive
# https://rainworld.miraheze.org/wiki/Regions/zh-hans
REGION_LABELS = {
    "SU": "郊区", "HI": "工业区", "DS": "排水系统", "CC": "烟囱天棚",
    "GW": "垃圾堆", "SI": "天空群岛", "SH": "阴影城堡", "SL": "海岸线",
    "LF": "农场阵列", "UW": "外缘", "SB": "地下", "SS": "五块卵石",
    "OE": "外层空间", "LC": "大都会", "MS": "被浸没的巨构建筑", "RM": "腐化之地",
    "LM": "海滨设施", "DM": "仰望皓月", "CL": "无声构造", "UG": "地下森林",
    "VS": "管道堆场", "HR": "魔方节点",
    "WSKA": "暴雨铁路", "WSKB": "烈日巷", "WRFA": "珊瑚洞穴", "WRRA": "锈蚀残骸",
    "WPGA": "柱林", "WARF": "以太山脊", "WSKD": "隐蔽堆层", "WMPA": "迁徙之路",
    "WTDA": "炎热沙漠", "WTDB": "凄凉地带", "WARG": "表面", "WARD": "冷库",
    "WBLA": "不毛之地", "WARE": "供热管道", "WRFB": "涡流泵", "WSKC": "风暴海岸",
    "WVWA": "翠绿水道", "WVWB": "断裂通道", "WARB": "盐化区", "WARC": "腐臭幽谷",
    "WPTA": "信号尖塔", "WARA": "破碎露台", "WAUA": "上古城市", "WORA": "外缘（观望者）",
    "WHIR": "腐化工厂", "WSUR": "欲坠边缘", "WDSR": "衰败隧道", "WGWR": "受侵染的废土",
    "WSSR": "不幸演化", "WRSA": "恶魔",
}
# Campaign displayname files override the base area, including its translation.
SAINT_LABELS = {
    "SU": "郊外漂流场", "HI": "冰雪纪念碑", "CC": "孤塔", "GW": "冰川荒地",
    "VS": "贫瘠导管", "SL": "冷冽海岸", "SI": "风啸尖塔", "LF": "凄凉田野",
    "SB": "原始地下世界",
}


def region_label(map_id, code, english):
    if map_id == "downpour-saint" and code in SAINT_LABELS:
        return SAINT_LABELS[code]
    return REGION_LABELS.get(code, english)


ROOM = re.compile(r"^[A-Za-z0-9_ -]+$")
GATE_ROOM = re.compile(r"^GATE_([A-Z0-9]+)_([A-Z0-9]+)$")
CAMPAIGN_FILTER = re.compile(r"^\(([^)]+)\)\s*(.*)$")
LEGACY_CAMPAIGNS = {"0": "white", "1": "yellow", "2": "red", "3": "night"}


def read(path):
    return path.read_text(encoding="utf-8-sig", errors="replace")


def room_path(game, map_id, room, suffixes):
    if not game:
        return None
    assets = game / ASSETS
    variant = "watcher" if map_id == "watcher" else "moreslugcats" if map_id.startswith("downpour-") else None
    roots = (assets / "mergedmods", assets / "mods" / variant, assets) if variant else (assets,)
    key = room.lower()
    folders = [f"world/{key.split('_')[0]}-rooms", "world/gates", "world/gates/gate_shelters",
               "world/gate shelters", "levels"]
    # Campaign-specific settings take priority over unqualified settings across all sources.
    return next((path for suffix in suffixes for folder in folders for root in roots
                 if (path := root / folder / f"{key}{suffix}.txt").is_file()), None)


def has_room_bounds(room):
    return (room is not None and room.get("geometry_status") != "logical_only"
            and room.get("x") is not None and room.get("y") is not None
            and (room.get("width") or 0) > 0 and (room.get("height") or 0) > 0)


def room_exit_tile_for_slot(game, map_id, room, slot):
    """Resolve a room exit tile for an explicit world connection slot."""
    if not has_room_bounds(room):
        return None
    path = room_path(game, map_id, room["id"], ("",))
    if not path:
        return None
    try:
        width, height, _, _, _, entrances = read_room_tiles(path)
    except (OSError, ValueError):
        return None
    if (width, height) != (room["width"], room["height"]):
        return None
    tiles = [tile for kind, tile, _, _, index in entrances if kind == "exit" and index == slot]
    return (*tiles[0], None) if len(tiles) == 1 else None


def room_exit_tile(game, map_id, room, links, target):
    """Resolve a missing atlas connection only for an unambiguous native exit."""
    if links.count(target) != 1:
        return None
    return room_exit_tile_for_slot(game, map_id, room, links.index(target))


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
    return parse_world_lines(read(path).splitlines(), campaign)


def parse_world_lines(lines, campaign):
    section = ""
    rooms = {}
    hidden = set()
    exclusive: dict[str, bool] = {}
    overrides = []
    for line in campaign_lines(lines, campaign):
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
    # Numeric selectors count DISCONNECTED slots from one in the original list.
    # Multiple overrides can target different slots of the same room.
    disconnected = {
        source: [i for i, target in enumerate(rooms[source][0]) if target == "DISCONNECTED"]
        for source, old, _ in overrides if old.isdecimal() and source in rooms
    }
    for source, old, new in overrides:
        if source not in rooms:
            continue
        exits = rooms[source][0]
        if old.isdecimal():
            slots = disconnected[source]
            number = int(old)
            if 1 <= number <= len(slots):
                exits[slots[number - 1]] = new
        elif old in exits:
            exits[exits.index(old)] = new
    return {key: value for key, value in rooms.items() if key not in hidden and exclusive.get(key, True)}


def position(room, x, y):
    return [round(room["y"] + y / 20, 3), round(room["x"] + x / 20, 3)]


def center(room):
    return position(room, room["width"] * 10, room["height"] * 10)


def flat_layout(rooms, origins, connections):
    if not rooms or not rooms.keys() <= origins.keys():
        return None
    outward = ((1, 0), (0, 1), (-1, 0), (0, -1))
    neighbors = {name: {} for name in rooms}
    for source, edges in connections.items():
        for edge in edges:
            target = edge["target"]
            if source == target or edge.get("availability") == "blocked":
                continue
            neighbors[source][target] = (edge.get("exit"), edge.get("arrival"), edge.get("direction"), edge.get("arrival_direction"))
            neighbors[target].setdefault(source, (edge.get("arrival"), edge.get("exit"),
                                                  edge.get("arrival_direction"), edge.get("direction")))
    placed = {}

    def overlaps(x, y, width, height):
        return [box for box in placed.values() if box[0] < x + width and x < box[2]
                and box[1] < y + height and y < box[3]]

    def clear_on_axis(origin, width, height, axis, sign):
        point = list(origin)
        size = (width, height)[axis]
        while blocked := overlaps(*point, width, height):
            point[axis] = (max(box[axis + 2] for box in blocked) + 5 if sign > 0
                           else min(box[axis] for box in blocked) - size - 5)
        return tuple(point)

    def placement_cost(name, point):
        room = rooms[name]
        x, y = point
        original_x, original_y = origins[name]
        displacement = abs(x - original_x) + abs(y - original_y)
        penalty = 0
        for peer, (out, incoming, direction, arrival_dir) in sorted(neighbors[name].items()):
            other = rooms[peer]
            base_x, base_y = origins[peer]
            next_x, next_y = placed[peer][:2] if peer in placed else (base_x, base_y)
            # Give authored left/right order priority when room centers are clearly separated.
            width_delta = (other["width"] - room["width"]) / 2
            authored = base_x - original_x + width_delta
            now = next_x - x + width_delta
            if abs(authored) >= 8 and authored * now < 0:
                penalty += 20 + abs(now) * 2
            if out is None or incoming is None:
                continue
            dx = next_x + incoming[1] - other["x"] - (x + out[1] - room["x"])
            dy = next_y + incoming[0] - other["y"] - (y + out[0] - room["y"])
            penalty += .2 * (abs(dx) + abs(dy))
            for facing, sign in ((direction, 1), (arrival_dir, -1)):
                if facing is not None:
                    fx, fy = outward[facing]
                    penalty += .85 * max(0, -sign * (dx * fx + dy * fy))
        return displacement + penalty / max(1, len(neighbors[name]))

    for name in sorted(rooms, key=lambda key: (-len(neighbors[key]), origins[key], key)):
        room = rooms[name]
        width, height = room["width"], room["height"]
        origin = origins[name]
        x, y = origin
        if overlaps(x, y, width, height):
            choices = [clear_on_axis(origin, width, height, axis, sign) for axis in (0, 1) for sign in (-1, 1)]
            x, y = min(choices, key=lambda point: (placement_cost(name, point), point))
        placed[name] = x, y, x + width, y + height
    left, bottom = improve_flat_placement(rooms, neighbors, placed)
    for name, (x, y, _, _) in placed.items():
        rooms[name]["flat"] = [y - bottom, x - left]
    return [[0, 0], [max(box[3] for box in placed.values()) - bottom,
                     max(box[2] for box in placed.values()) - left]]


def watcher_origins(code, rooms, origins, connections):
    """Anchor shared rooms to the vanilla Wiki layout, keeping Watcher-only wings intact."""
    guide = CAMPAIGN_GUIDES.get((code, "white")) or GUIDES.get((code, False))
    if not guide or code == "LF":  # Only a short fragment of Farm Arrays remains.
        return origins
    result = {}
    for name in rooms:
        anchor = guide.get(name) or guide.get(name.removesuffix("W"))
        if anchor:
            result[name] = anchor[:2]
    if not result:
        return origins
    # Translate each extra component relative to its connection to the shared map.
    pending = set(rooms) - result.keys()
    while pending:
        group = [min(pending)]
        pending.remove(group[0])
        joins = []
        for name in group:
            for edge in connections[name]:
                other = edge["target"]
                if other in pending:
                    pending.remove(other)
                    group.append(other)
                elif other in result:
                    joins.append((name, other))
        if joins:
            start, neighbor = joins[0]
            x, y = result[neighbor]
            dx = x - origins[start][0]
            dy = y + rooms[neighbor]["height"] + 50 - origins[start][1]
            if len(group) > 1:
                dy = max(pos[1] + rooms[key]["height"] - origins[i][1] + 30
                         for i in group for key, pos in result.items()
                         if pos[0] - rooms[i]["width"] - 20 < origins[i][0] + dx < pos[0] + rooms[key]["width"] + 20)
            for i in group:
                result[i] = origins[i][0] + dx, origins[i][1] + dy
        else:
            result.update((i, origins[i]) for i in group)
    return result


def cached_layout(cache, rooms, origins, connections):
    key = json.dumps(["placement-v3", rooms, origins, connections])
    output = cache / (sha256(key.encode()).hexdigest() + ".layout.json")
    if output.is_file():
        try:
            bounds, positions = json.loads(output.read_text(encoding="utf8"))
            if positions.keys() == rooms.keys():
                for name, position in positions.items():
                    rooms[name]["flat"] = position
                return bounds
        except (ValueError, AttributeError, TypeError):
            pass  # Rebuild incomplete cache entries from installed assets.
    bounds = flat_layout(rooms, origins, connections)
    if bounds:
        cache.mkdir(parents=True, exist_ok=True)
        payload = json.dumps([bounds, {k: v["flat"] for k, v in rooms.items()}])
        with NamedTemporaryFile(dir=cache, delete=False) as file:
            temporary = Path(file.name)
        try:
            temporary.write_text(payload, encoding="utf8")
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
    return bounds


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
        self.gate_ambiguities = set()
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
        # These five Watcher variants ship a room layout but no map_image table.
        # Never substitute the ordinary campaign's atlas for their different rooms.
        for code in ("su", "hi", "cc", "sh", "lf"):
            folder = self.base.parent / "consolefiles/watcher/world" / code
            layout = folder / f"map_{code}-watcher.txt"
            world = folder / f"world_{code}.txt"
            if layout.is_file() and world.is_file() and self.watcher.is_dir():
                label = self.base / code / "displayname.txt"
                english = read(label).strip() if label.is_file() else code.upper()
                entries.setdefault("watcher", {}).setdefault(code.upper(), (None, None, layout, world, english))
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
        return [{"id": key, "name": region_label(map_id, key, records[key]), "english": records[key],
                 "role": "story" if key in story else "optional" if key in optional else "other",
                 "source": ("installed_layout" if installed[key][0] is None else "installed_game")
                 if key in installed else "community_preview"}
                for key in dict.fromkeys([*story, *optional, *sorted(records)]) if key in records]

    def files(self, map_id, code):
        return self.catalog.get(map_id, {}).get(code)

    @lru_cache(maxsize=24)
    def _gate_index(self, map_id):
        """Lightweight world-only gate index over active campaign regions."""
        installed = self.catalog.get(map_id)
        if not installed:
            return {}
        story, optional = region_groups(map_id)
        valid = set(story) | set(optional)
        campaign = map_id.split("-")[-1]
        index = defaultdict(list)
        for code in sorted(valid):
            entry = installed.get(code)
            if not entry:
                continue
            world = parse_world(entry[3], campaign)
            for name, (links, poi) in world.items():
                if poi == "gate" and GATE_ROOM.fullmatch(name):
                    if any(target in world and target != name for target in links):
                        index[name].append(code)
        return {name: tuple(codes) for name, codes in index.items()}

    def resolve_gate_partner(self, map_id, code, gate_name):
        """Resolve the unique partner region for a gate within the active campaign."""
        code = code.upper()
        gate_name = gate_name.upper()
        if not GATE_ROOM.fullmatch(gate_name):
            return None
        candidates = self._gate_index(map_id).get(gate_name, ())
        if code not in candidates:
            return None
        others = [item for item in candidates if item != code]
        if len(others) == 1:
            return others[0]
        if len(others) > 1:
            self.gate_ambiguities.add((map_id, gate_name, candidates))
        return None

    @lru_cache(maxsize=32)
    def region(self, map_id, code):
        files = self.files(map_id, code)
        if files is None:
            preview = self.watcher_archive.load(code) if map_id == "watcher" else None
            if preview and code in REGION_LABELS:
                return {**preview, "name": REGION_LABELS[code]}
            return preview
        atlas, rect_file, layout_file, world, english = files
        generated = atlas is None
        if generated:
            width = total_height = 0
        else:
            with Image.open(atlas) as image:
                width, total_height = image.size
        if total_height % 3:
            raise ValueError(f"{code}: expected a three-layer atlas")
        height = total_height // 3
        layout, dev_origins = {}, {}
        endpoint_pairs = defaultdict(list)
        for line in read(layout_file).splitlines():
            name, separator, raw = line.partition(":")
            if not separator:
                continue
            if name.strip() == "Connection":
                fields = [field.strip() for field in raw.split(",")]
                if len(fields) >= 6 and all(re.fullmatch(r"-?\d+", f) for f in fields[2:6]):
                    a, b, ax, ay, bx, by = fields[:6]
                    directions = fields[6:8]
                    dir_a = int(directions[0]) if len(directions) > 0 and directions[0] in {"0", "1", "2", "3"} else None
                    dir_b = int(directions[1]) if len(directions) > 1 and directions[1] in {"0", "1", "2", "3"} else None
                    ua, ub = a.upper(), b.upper()
                    iax, iay, ibx, iby = int(ax), int(ay), int(bx), int(by)
                    pair_a = (iax, iay, dir_a, ibx, iby, dir_b)
                    pair_b = (ibx, iby, dir_b, iax, iay, dir_a)
                    if pair_a not in endpoint_pairs[ua, ub]:
                        endpoint_pairs[ua, ub].append(pair_a)
                    if pair_b not in endpoint_pairs[ub, ua]:
                        endpoint_pairs[ub, ua].append(pair_b)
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
        if generated:
            available = game_rooms.keys() & dev_origins.keys()
            incoming = {target for key in available for target in game_rooms[key][0]}
            for name in sorted(available):
                links, poi = game_rooms[name]
                if poi == "gate" and name not in incoming and not available.intersection(links):
                    continue
                path = room_path(self.game, map_id, name, ("",))
                if not path:
                    continue
                with path.open(encoding="utf-8-sig", errors="replace") as f:
                    f.readline()
                    dimensions = f.readline().partition("|")[0].strip()
                if not re.fullmatch(r"[1-9]\d*\*[1-9]\d*", dimensions):
                    continue
                w, h = map(int, dimensions.split("*"))
                x, y = dev_origins[name]
                rooms[name] = dict(id=name, x=x, y=y, width=w, height=h, layer=0, poi=game_rooms[name][1])
        for line in (() if generated else read(rect_file).splitlines()):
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
        # Downpour lists two variants in the very same atlas rectangle. Keep
        # the connected one when the other has all its exits explicitly sealed.
        if code == "SU" and map_id.startswith("downpour-") and {"SU_B14", "SU_B14SAINT"} <= rooms.keys():
            active, unused = ("SU_B14SAINT", "SU_B14") if map_id == "downpour-saint" else ("SU_B14", "SU_B14SAINT")
            if (all(rooms[active][k] == rooms[unused][k] for k in ("x", "y", "layer", "width", "height"))
                    and any(target in rooms for target in game_rooms[active][0])
                    and set(game_rooms[unused][0]) == {"DISCONNECTED"}
                    and not any(unused in links for links, _ in game_rooms.values())):
                del rooms[unused]
        # Recover gate rooms that exist in world_*.txt with active links even
        # when map_image_*.txt omits their atlas rectangle.
        for name, (outgoing, poi) in game_rooms.items():
            if poi == "gate" and GATE_ROOM.fullmatch(name) and name not in rooms:
                if any(target in game_rooms and target != name for target in outgoing):
                    rooms[name] = {"id": name, "x": None, "y": None, "width": None, "height": None,
                                   "layer": None, "poi": "gate", "geometry_status": "logical_only"}
        connections = {}
        tile_cache = {}

        def slot_tile(room_name, slot_index):
            key = (room_name, slot_index)
            if key not in tile_cache:
                tile_cache[key] = room_exit_tile_for_slot(self.game, map_id, rooms[room_name], slot_index)
            return tile_cache[key]

        def in_bounds(room, tx, ty):
            return has_room_bounds(room) and 0 <= tx < room["width"] and 0 <= ty < room["height"]

        for source, room in rooms.items():
            outgoing = game_rooms[source][0]
            src_drawable = has_room_bounds(room)
            edges = []
            for slot, target in enumerate(outgoing):
                if target not in rooms:
                    continue
                target_room = rooms[target]
                dst_drawable = has_room_bounds(target_room)
                parallel = outgoing.count(target) > 1
                entries = endpoint_pairs.get((source, target), ())
                exit_point = direction = exit_source = None
                arrival = arrival_direction = None

                if src_drawable:
                    chosen = None
                    if parallel:
                        native = slot_tile(source, slot)
                        if native:
                            chosen = next((item for item in entries if item[0] == native[0] and item[1] == native[1]), None)
                            if chosen is None and in_bounds(room, native[0], native[1]):
                                exit_point = position(room, native[0] * 20 + 10, native[1] * 20 + 10)
                                exit_source = "room_exit"
                        elif len(entries) == 1:
                            chosen = entries[0]
                    elif len(entries) == 1:
                        chosen = entries[0]
                    elif len(entries) > 1:
                        native = slot_tile(source, slot)
                        if native:
                            chosen = next((item for item in entries if item[0] == native[0] and item[1] == native[1]), None)
                        if chosen is None:
                            chosen = entries[0]
                    elif source != target and source in game_rooms[target][0]:
                        native = slot_tile(source, slot)
                        if native and in_bounds(room, native[0], native[1]):
                            exit_point = position(room, native[0] * 20 + 10, native[1] * 20 + 10)
                            exit_source = "room_exit"

                    if chosen is not None:
                        sx, sy, sdir, dx, dy, ddir = chosen
                        if in_bounds(room, sx, sy):
                            exit_point = position(room, sx * 20 + 10, sy * 20 + 10)
                            direction = sdir
                            exit_source = "atlas"
                        if dst_drawable and in_bounds(target_room, dx, dy):
                            arrival = position(target_room, dx * 20 + 10, dy * 20 + 10)
                            arrival_direction = ddir

                if dst_drawable and arrival is None and source != target:
                    target_links = game_rooms[target][0]
                    if target_links.count(source) == 1:
                        native_dst = slot_tile(target, target_links.index(source))
                        if native_dst and in_bounds(target_room, native_dst[0], native_dst[1]):
                            arrival = position(target_room, native_dst[0] * 20 + 10, native_dst[1] * 20 + 10)
                    elif parallel and entries:
                        arrivals = {(item[3], item[4], item[5]) for item in entries if in_bounds(target_room, item[3], item[4])}
                        if len(arrivals) == 1:
                            dx, dy, ddir = next(iter(arrivals))
                            arrival = position(target_room, dx * 20 + 10, dy * 20 + 10)
                            arrival_direction = ddir

                edge = {
                    "target": target,
                    "exit": exit_point,
                    "arrival": arrival,
                    "direction": direction,
                    "arrival_direction": arrival_direction,
                    "exit_slot": slot,
                    "one_way": source not in game_rooms[target][0],
                    "availability": "unknown" if room["poi"] == "gate" or target_room["poi"] == "gate" else "layout",
                }
                if exit_source:
                    edge["exit_source"] = exit_source
                if target_room.get("geometry_status") == "logical_only" and target_room["poi"] == "gate":
                    partner = self.resolve_gate_partner(map_id, code, target)
                    if partner:
                        edge["gate_target_region"] = partner
                edges.append(edge)
            connections[source] = edges
        url = f"/api/maps/{map_id}/regions/{code}/layers"
        revision = (atlas or layout_file).stat().st_mtime_ns
        drawable_rooms = {k: v for k, v in rooms.items() if has_room_bounds(v)}
        flat_bounds, flat_status, flat_guide = apply_guide_with_status(code, map_id, drawable_rooms)
        if flat_bounds is None:
            drawable_connections = {
                k: [e for e in edges if e["target"] in drawable_rooms]
                for k, edges in connections.items() if k in drawable_rooms
            }
            if generated:
                dev_origins = watcher_origins(code, drawable_rooms, dev_origins, drawable_connections)
            flat_bounds = cached_layout(self.cache, drawable_rooms, dev_origins, drawable_connections)
        if generated:
            if not flat_bounds:
                raise ValueError(f"{code}: missing Watcher room geometry")
            height, width = flat_bounds[1]
            for name, edges in connections.items():
                for edge in edges:
                    for field, key in (("exit", name), ("arrival", edge["target"])):
                        if edge[field] is not None:
                            room = drawable_rooms[key]
                            y, x = room["flat"]
                            edge[field] = [edge[field][0] + y - room["y"], edge[field][1] + x - room["x"]]
            for room in drawable_rooms.values():
                room["y"], room["x"] = room["flat"]
        flat_rev = (sha256(json.dumps(sorted((k, v["flat"]) for k, v in drawable_rooms.items())).encode()).hexdigest()[:10]
                    if flat_bounds else "")
        flat_url = f"{url}/flat.svg?rev=5-{flat_rev}-{revision}-{layout_file.stat().st_mtime_ns}"
        rifts = []
        if generated:
            for name, room in drawable_rooms.items():
                settings = room_path(self.game, map_id, name, ("_settings-watcher", "_settings"))
                if not settings:
                    continue
                for x, y, target, dest in re.findall(
                    r"(?:WarpPoint|SpinningTopSpot)><([-\d.]+)><([-\d.]+)><[^,~]+~[^~]+~Watcher~(?:Watcher~)?(\w+)~(\w+)~", read(settings)
                ):
                    rifts.append(dict(room=name, point=position(room, float(x), float(y)),
                                      target_region=target.upper(), target_room=dest.upper()))
        return {
            "rifts": rifts,
            "id": code, "map_id": map_id, "english": english, "name": region_label(map_id, code, english),
            "bounds": [[0, 0], [height, width]], "rooms": rooms, "connections": connections,
            "layers": [{"id": 0, "image": flat_url}] if generated else [{"id": i, "image": f"{url}/{i}.png?rev={revision}"} for i in range(3)],
            "flat": {"bounds": flat_bounds, "image": flat_url}
            if flat_bounds else None,
            "flat_status": flat_status, "flat_guide": flat_guide,
            "source": "installed_layout" if generated else "installed_game", "version": self.version,
        }

    def layer_image(self, map_id, code, layer, palette_mode="light-walls"):
        files = self.files(map_id, code)
        if not files or not files[0] or layer not in range(3):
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
        if not has_room_bounds(room):
            return {"precision": "room", "room": room["id"], "layer": None}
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
        if not has_room_bounds(room):
            return {"precision": "room", "room": room["id"], "layer": None}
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
    code = region.get("id", "")
    return search_route(lambda _: region, code, start, code, target)


def find_region_route(provider, map_id, start_region, start, target_region, target, *, details=None, start_tile=None):
    resolve_gate = ((lambda code, room: provider.resolve_gate_partner(map_id, code, room))
                    if hasattr(provider, "resolve_gate_partner") else None)
    return search_route(lambda code: provider.region(map_id, code), start_region, start, target_region, target,
                        map_id=map_id, details=details, start_tile=start_tile, resolve_gate=resolve_gate)


TRAVERSAL_COST = {"unverified": 1, "movement": 2, "ascent": 3, "worm_grass": 4, "rain_deer": 5}


def search_route(get_region, start_region, start, target_region, target, *, map_id=None, details=None, start_tile=None,
                 resolve_gate=None):
    start_data, target_data = get_region(start_region), get_region(target_region)
    if (not start_data or not target_data or start not in start_data["rooms"]
            or (target != "@shelter" and target not in target_data["rooms"])):
        raise ValueError("unknown_room")
    regions = {start_region: start_data, target_region: target_data}
    anchor = None
    room = start_data["rooms"][start]
    if start_tile and has_room_bounds(room) and 0 <= start_tile[0] < room["width"] and 0 <= start_tile[1] < room["height"]:
        anchor = tuple(position(room, start_tile[0] * 20 + 10, start_tile[1] * 20 + 10))
    initial = (start_region, start, anchor)

    def is_goal(node):
        code, room, _ = node
        return code == target_region and (room == target or
                                           target == "@shelter" and regions[code]["rooms"][room]["poi"] == "shelter")

    def expand(node):
        code, room, entry = node
        data = regions[code]
        choices = [(code, edge) for edge in data["connections"].get(room, []) if edge["availability"] != "blocked"]
        gate = GATE_ROOM.fullmatch(room)
        if (start_region != target_region and gate and data.get("source") != "community_preview"
                and data["rooms"][room]["poi"] == "gate"):
            if resolve_gate is not None:
                other = resolve_gate(code, room)
            elif code in gate.groups():
                other = gate[2] if gate[1] == code else gate[1]
            else:
                other = None
            if other and other != code:
                if other not in regions:
                    regions[other] = get_region(other)
                other_data = regions[other]
                if (other_data and other_data.get("source") != "community_preview"
                        and other_data["rooms"].get(room, {}).get("poi") == "gate"
                        and any(edge["availability"] != "blocked" for edge in other_data["connections"].get(room, ()))):
                    choices.append((other, {"target": room, "availability": "region_gate", "one_way": None,
                                            "exit": details.gate_exit(map_id, code, room, other) if details else None,
                                            "arrival": details.gate_exit(map_id, other, room, code) if details else None}))
        for next_code, edge in choices:
            conditions = details.traversal(map_id, code, room, entry, edge.get("exit")) if details else ()
            if conditions is None:
                continue
            next_room = edge["target"]
            arrival = edge.get("arrival")
            known = details and details.room_zone(map_id, next_code, next_room, arrival, at_exit=True)
            step = (next_code, next_room, tuple(arrival) if known else None)
            cost = 1 + sum(TRAVERSAL_COST[condition] for condition in conditions)
            yield step, cost, (edge, conditions)

    goal, before = shortest_path(initial, is_goal, expand)
    if goal is None:
        raise ValueError("no_route")
    return route_result(goal, before)


def route_result(node, before):
    steps, links, cautions = [node], [], []
    while before[node] is not None:
        node, (edge, conditions) = before[node]
        steps.append(node)
        links.append(edge)
        if conditions:
            cautions.append({"region": node[0], "room": node[1], "conditions": list(conditions)})
    steps.reverse()
    links.reverse()
    crossing = next((i for i, edge in enumerate(links) if edge["availability"] == "region_gate"), len(links))
    result = {"rooms": [room for _, room, _ in steps[:crossing + 1]], "links": links[:crossing],
              "steps": [{"region": code, "room": room} for code, room, _ in steps],
              "total_steps": len(links), "availability": "unverified_in_game", "cautions": cautions[::-1]}
    if crossing < len(links):
        transition = {"gate": steps[crossing][1], "region": steps[crossing + 1][0]}
        if links[crossing].get("exit") is not None:
            transition["exit"] = links[crossing]["exit"]
        result["transition"] = transition
    return result

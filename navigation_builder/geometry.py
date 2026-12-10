"""P1 semantic masks in Phase 0 grid order. Source codes remain authoritative."""

from collections import Counter
from dataclasses import dataclass
from enum import IntFlag
from html import escape
from functools import cached_property

from server.app.room_geometry import AIR, ENTRANCE, FLOOR, SLOPE, SOLID

from .dataset import FLAGS, VERSION, Room, tile_cell
from .debug import svg_room

GEOMETRY_VERSION = 1


class Feature(IntFlag):
    SOLID = 1
    OPEN = 2
    ONE_WAY = 4
    SLOPE = 8
    SUPPORT = 16
    WALL_LEFT = 32
    WALL_RIGHT = 64
    LEDGE_LEFT = 128
    LEDGE_RIGHT = 256
    CLEAR_ABOVE = 512
    CORRIDOR_H = 1024
    CORRIDOR_V = 2048
    BEAM_V = 4096
    BEAM_H = 8192
    PORTAL = 16384
    PIPE = 32768
    HAZARD = 65536


# Only uniquely constrained orientations are accepted. Values describe solid corners.
SLOPES = {
    (True, False, True, False): "lower_left",
    (False, True, True, False): "lower_right",
    (True, False, False, True): "upper_left",
    (False, True, False, True): "upper_right",
}
FLAG_FEATURE = {1: Feature.BEAM_V, 2: Feature.BEAM_H, 3: Feature.PIPE, 11: Feature.HAZARD}
FEATURE_NAMES = {feature.name.lower(): feature.value for feature in Feature}


@dataclass
class Geometry:
    terrain: dict
    masks: list[int]
    slopes: dict
    anomalies: dict

    @property
    def width(self):
        return self.terrain["width"]

    @cached_property
    def hazard_cells(self):
        return frozenset(self.points(Feature.HAZARD))

    @property
    def height(self):
        return self.terrain["height"]

    def index(self, x, y):
        if 0 <= x < self.width and 0 <= y < self.height:
            return x * self.height + self.height - 1 - y
        return None

    def at(self, x, y):
        index = self.index(x, y)
        return self.masks[index] if index is not None else 0

    def raw(self, x, y):
        index = self.index(x, y)
        if index is not None:
            return self.terrain["palette"][self.terrain["cells"][index]]

    def points(self, flag):
        for index, mask in enumerate(self.masks):
            if mask & flag:
                yield tile_cell(index, self.height)

    def payload(self):
        return {"geometry_version": GEOMETRY_VERSION, "feature_bits": FEATURE_NAMES,
                "portal_feature_scope": "all_raw_shortcut_mouths",
                "terrain": self.terrain, "masks": self.masks,
                "slopes": self.slopes, "anomalies": self.anomalies}


def extract(terrain):
    width, height = terrain["width"], terrain["height"]
    palette, cells = terrain["palette"], terrain["cells"]
    kinds = [palette[code][0] for code in cells]
    masks = []
    slopes, anomalies = {}, {}
    base = []
    invalid = []
    for kind, *flags in palette:
        mask = {AIR: Feature.OPEN, SOLID: Feature.SOLID, SLOPE: Feature.SLOPE,
                FLOOR: Feature.ONE_WAY | Feature.OPEN, ENTRANCE: Feature.PORTAL | Feature.OPEN}.get(kind, 0)
        for flag in set(flags):
            mask |= FLAG_FEATURE.get(flag, 0)
        base.append(int(mask))
        invalid.append(kind not in range(5) or bool(set(flags) - FLAGS.keys()))

    open_kinds = (AIR, ENTRANCE, FLOOR)
    for i, (kind, code) in enumerate(zip(kinds, cells)):
        x, y = tile_cell(i, height)
        left = kinds[i - height] if x else -1
        right = kinds[i + height] if x + 1 < width else -1
        below = kinds[i + 1] if y else -1
        above = kinds[i - 1] if y + 1 < height else -1
        mask = base[code]
        if invalid[code]:
            anomalies.setdefault("unknown_tile_code", []).append(i)
        if kind == SLOPE:
            orientation = SLOPES.get(tuple(k == SOLID for k in (left, right, below, above)))
            slopes[i] = orientation
            if orientation is None:
                anomalies.setdefault("unresolved_slope", []).append(i)
        if kind in open_kinds:
            if below in (SOLID, FLOOR):
                mask |= Feature.SUPPORT.value
                if left in open_kinds and x and y and kinds[i - height + 1] in open_kinds:
                    mask |= Feature.LEDGE_LEFT.value
                if right in open_kinds and x + 1 < width and y and kinds[i + height + 1] in open_kinds:
                    mask |= Feature.LEDGE_RIGHT.value
            if above in open_kinds:
                mask |= Feature.CLEAR_ABOVE.value
            if left == SOLID:
                mask |= Feature.WALL_LEFT.value
            if right == SOLID:
                mask |= Feature.WALL_RIGHT.value
            if above == below == SOLID and (left in open_kinds or right in open_kinds):
                mask |= Feature.CORRIDOR_H.value
            if left == right == SOLID and (above in open_kinds or below in open_kinds):
                mask |= Feature.CORRIDOR_V.value
        masks.append(mask)
    pipes = terrain["shortcuts"]
    reverse = {tuple(pipe["start"]): tuple(pipe["end"]) for pipe in pipes if pipe["kind"] == "normal"}
    # A reciprocal trace is necessary. Branches along it still leave the routing unresolved.
    pipe_cells = set()
    for i, code in enumerate(cells):
        if base[code] & Feature.PIPE:
            pipe_cells.add(tile_cell(i, height))
    for pipe in pipes:
        start, end = tuple(pipe["start"]), tuple(pipe["end"])
        if pipe["kind"] == "dead":
            anomalies.setdefault("dead_shortcut", []).append(start)
        if pipe["kind"] == "normal":
            linear = all(sum((x + dx, y + dy) in pipe_cells
                             for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
                         == (1 if (x, y) in (start, end) else 2) for x, y in pipe["path"])
            if reverse.get(end) != start or not linear:
                anomalies.setdefault("unresolved_internal_shortcut", []).append(start)
    return Geometry(terrain, masks, slopes, anomalies)


def environment(room):
    """Keep unresolved room rules separate from the shared geometry."""
    asset, instance = room.room_asset, room.instance
    settings = room.settings or {}
    lines = settings.get("lines", [])
    reasons = []
    template = [line.partition(":")[2].strip() for line in lines if line.startswith("Template:")]
    effects = [line.partition(":")[2].strip() for line in lines if line.startswith("Effects:")]
    keys = [line for line in lines if any(word in line.partition(":")[0].lower()
                                         for word in ("gravity", "water", "flood", "rain"))]
    if asset["water_level_tile"] != -1:
        reasons.append("water_model_missing")
    if any(name and name.upper() != "NONE" for name in template):
        reasons.append("settings_template_unresolved")
    if any(effects) or keys:
        reasons.append("settings_effects_unresolved")
    if room.settings is None and instance["map_id"] != "fixture":
        reasons.append("room_settings_unavailable")
    if asset["issues"] or settings.get("issues"):
        reasons.append("room_environment_source_issue")
    return {"water_level_tile": asset["water_level_tile"], "water_in_front": asset["water_in_front"],
            "room_asset": instance["room_asset"], "settings": instance["settings"], "template": template,
            "effects": effects, "environment_settings": keys, "unresolved": reasons,
            "placed_objects": settings.get("placed_objects", []),
            "excluded_placed_object_indices": instance["excluded_placed_object_indices"],
            "level_items": asset["level_items"], "spawns": instance["spawns"],
            "source_issues": sorted(set(asset["issues"] + settings.get("issues", []) + instance["issues"]))}


def geometry_svg(room, geometry, classified=None):
    height = geometry.height
    colors = {Feature.SUPPORT: "#79eb7f", Feature.CORRIDOR_H: "#ffb468",
              Feature.CORRIDOR_V: "#f0a3ff", Feature.CLEAR_ABOVE: "#87aee4"}
    elements = []
    for flag, color in colors.items():
        for x, y in geometry.points(flag):
            offset = .75 if flag == Feature.SUPPORT else .33
            elements.append(f'<circle cx="{x+.5}" cy="{height-y-1+offset}" r=".09" fill="{color}"/>')
    for index, direction in geometry.slopes.items():
        x, y = tile_cell(index, height)
        elements.append(f'<circle cx="{x+.5}" cy="{height-y-.5}" r=".18" fill="#ffcf61">'
                        f'<title>{escape(direction or "unresolved slope")}</title></circle>')
    return svg_room(room, classified).replace("</svg>", "\n".join(elements) + "\n</svg>")


def geometry_report(dataset):
    usage = Counter(room["terrain"] for room in dataset.rooms.values())
    totals, weighted, anomalies = Counter(), Counter(), {}
    slope_counts = Counter()
    flags = list(FEATURE_NAMES.items())
    for digest, instances in sorted(usage.items()):
        geometry = extract(dataset.terrain(digest))
        distribution = Counter(geometry.masks)
        for name, flag in flags:
            count = sum(n for mask, n in distribution.items() if mask & flag)
            totals[name] += count
            weighted[name] += count * instances
        slope_counts.update(direction or "unresolved" for direction in geometry.slopes.values())
        if geometry.anomalies:
            anomalies[digest] = geometry.anomalies
    environment_issues = {}
    for key, instance in sorted(dataset.rooms.items()):
        info = environment(Room(instance, {}, dataset.manifest["room_assets"][instance["room_asset"]],
                                dataset.manifest["settings"].get(instance["settings"])))
        if info["unresolved"] or info["source_issues"]:
            environment_issues[key] = {"unresolved": info["unresolved"], "source_issues": info["source_issues"]}
    return {"dataset_sha256": dataset.manifest["content_sha256"], "dataset_schema": VERSION,
            "geometry_version": GEOMETRY_VERSION, "game_version": dataset.manifest["game_version"],
            "portal_feature_scope": "all_raw_shortcut_mouths",
            "room_instances": len(dataset.rooms), "unique_terrains": len(usage),
            "unique_terrain_feature_cells": totals, "room_instance_feature_cells": weighted,
            "unique_terrain_slope_orientations": slope_counts, "terrain_anomalies": anomalies,
            "affected_room_terrains": {key: room["terrain"] for key, room in sorted(dataset.rooms.items())
                                       if room["terrain"] in anomalies},
            "instance_issues": environment_issues, "rejected_rooms": dataset.manifest["rejected"]}

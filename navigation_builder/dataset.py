"""Versioned, content-addressed room data. Requires only the standard library."""

from collections import Counter
from dataclasses import dataclass
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from server.app.room_geometry import ENTRANCE, NODE_FLAGS, TILE_SPECIAL, Tile, decode_room_tiles

VERSION = 1
MANIFEST = "dataset.json.gz"
COORDINATES = {
    "origin": "bottom_left", "axes": ["right", "up"], "grid_unit": "tile",
    "position_unit": "game_unit", "game_units_per_tile": 20, "tile_center_offset": 10,
    "tile_order": "columns_left_to_right_top_to_bottom",
}
FLAGS = {
    1: "vertical_beam", 2: "horizontal_beam", 3: "shortcut_path",
    6: "background_wall", **NODE_FLAGS, **TILE_SPECIAL,
}
DIGEST = re.compile(r"[0-9a-f]{64}")


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def content_hash(value):
    return sha256(json_bytes(value)).hexdigest()


def write_file(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        staged = Path(temporary.name)
        try:
            temporary.write(data)
            temporary.close()
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def write_json(path, value, *, pretty=False):
    data = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False).encode("utf-8")
            if pretty else json_bytes(value))
    write_file(path, gzip.compress(data, mtime=0) if path.suffix == ".gz" else data + b"\n")


def read_json(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def seal(manifest):
    return {**manifest, "content_sha256": content_hash(manifest)}


def check_manifest(manifest):
    require(manifest["schema_version"] == VERSION, "Unsupported schema_version")
    require(manifest["coordinates"] == COORDINATES, "Unsupported coordinate system")
    payload = {key: value for key, value in manifest.items() if key != "content_sha256"}
    require(manifest["content_sha256"] == content_hash(payload), "Dataset SHA-256 mismatch")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def terrain_path(root, digest):
    require(isinstance(digest, str) and DIGEST.fullmatch(digest), "Invalid terrain SHA-256")
    return root / "terrain" / f"{digest}.json.gz"


def tile_cell(index, height):
    return index // height, height - 1 - index % height


def decode_geometry(lines):
    codes = []
    width, height, water, grid, nodes, entrances = decode_room_tiles(lines, tile_codes=codes)
    palette = {code: index for index, code in enumerate(dict.fromkeys(codes))}
    terrain = {
        "width": width, "height": height, "palette": list(palette),
        "cells": [palette[code] for code in codes],
        "nodes": [{"index": i, "tile": cell, "kind": grid[cell].node} for i, cell in enumerate(nodes)],
        "shortcuts": [{"kind": kind, "start": start, "end": end, "path": path, "node": node}
                      for kind, start, end, path, node in entrances],
    }
    return terrain, water


def tiles(terrain):
    """Decode to (x, y) -> Tile for algorithms and the existing SVG renderer."""
    palette = [
        Tile(kind, frozenset(flags), next((NODE_FLAGS[f] for f in reversed(flags) if f in NODE_FLAGS), None))
        for kind, *flags in terrain["palette"]
    ]
    return {tile_cell(i, terrain["height"]): palette[code] for i, code in enumerate(terrain["cells"])}


def check_terrain(terrain):
    w, h = terrain["width"], terrain["height"]
    require(type(w) is int and type(h) is int and 0 < w * h <= 350_000 and w > 0 and h > 0,
            "Invalid terrain dimensions")
    palette, cells = terrain["palette"], terrain["cells"]
    require(bool(palette) and all(p and all(type(n) is int for n in p) for p in palette),
            "Invalid terrain palette")
    require(len(cells) == w * h and all(type(c) is int and 0 <= c < len(palette) for c in cells),
            "Invalid terrain grid")
    grid = tiles(terrain)
    nodes = terrain["nodes"]
    for index, node in enumerate(nodes):
        cell = tuple(node["tile"])
        require(node["index"] == index and cell in grid and grid[cell].node == node["kind"],
                "Invalid abstract tile node")
    starts = set()
    for pipe in terrain["shortcuts"]:
        path = [tuple(cell) for cell in pipe["path"]]
        require(bool(path) and all(cell in grid and grid[cell].pipe for cell in path[1:])
                and path[0] in grid and grid[path[0]].terrain == ENTRANCE
                and path[0] == tuple(pipe["start"]) and path[-1] == tuple(pipe["end"])
                and all(abs(ax - bx) + abs(ay - by) == 1 for (ax, ay), (bx, by) in zip(path, path[1:])),
                "Invalid shortcut path")
        index = pipe["node"]
        require(index is None or (0 <= index < len(nodes) and nodes[index]["tile"] == pipe["end"]),
                "Invalid shortcut node reference")
        starts.add(path[0])
    require(starts == {cell for cell, tile in grid.items() if tile.terrain == ENTRANCE}
            and len(starts) == len(terrain["shortcuts"]), "Missing or duplicate shortcut entrance")


@dataclass(frozen=True)
class Room:
    instance: dict
    terrain: dict
    room_asset: dict
    settings: dict | None


class Dataset:
    def __init__(self, root):
        self.root = Path(root)
        self.manifest = read_json(self.root / MANIFEST)
        check_manifest(self.manifest)

    @property
    def rooms(self):
        return self.manifest["rooms"]

    def terrain(self, digest):
        path = terrain_path(self.root, digest)
        terrain = read_json(path)
        require(content_hash(terrain) == digest, f"Terrain SHA-256 mismatch for {path.name}")
        return terrain

    def room(self, key):
        instance = self.rooms[key]
        return Room(instance, self.terrain(instance["terrain"]),
                    self.manifest["room_assets"][instance["room_asset"]],
                    self.manifest["settings"].get(instance["settings"]))

    def check(self):
        for digest in sorted({room["terrain"] for room in self.rooms.values()}):
            try:
                check_terrain(self.terrain(digest))
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{digest}: {exc}") from exc
        for key, room in self.rooms.items():
            expected = "/".join(room[field] for field in ("map_id", "region", "room"))
            region = "/".join((room["map_id"], room["region"]))
            require(key == expected and region in self.manifest["worlds"], f"Invalid room identity: {key}")
            require(room["room_asset"] in self.manifest["room_assets"]
                    and (room["settings"] is None or room["settings"] in self.manifest["settings"]),
                    f"Invalid environment reference: {key}")
            require(all(link["status"] != "exported" or link["target"] in self.rooms
                        for link in room["links"]), f"Invalid connection reference: {key}")
        require(not self.rooms.keys() & self.manifest["rejected"].keys(), "Exported a rejected room")


def terrain_counts(terrain):
    by_type, by_flag = Counter(), Counter()
    for index, count in Counter(terrain["cells"]).items():
        kind, *flags = terrain["palette"][index]
        by_type[kind] += count
        by_flag.update({flag: count for flag in flags})
    return by_type, by_flag

"""Compile small, hand-authored tile grids into the same portable dataset."""

from hashlib import sha256
import json

from .dataset import (COORDINATES, MANIFEST, VERSION, content_hash, decode_geometry,
                      require, seal, terrain_path, write_json)


def build_fixtures(source, output):
    raw = source.read_bytes()
    spec = json.loads(raw)
    manifest = {
        "schema_version": VERSION, "coordinates": COORDINATES, "source_kind": "synthetic",
        "game_version": None, "sources": {source.name: sha256(raw).hexdigest()}, "selection": [],
        "worlds": {"fixture/TEST": {"source": source.name, "role": "fixture", "campaign": "fixture",
                                    "variant": "synthetic"}},
        "room_assets": {}, "settings": {}, "rooms": {}, "rejected": {}, "issues": [],
    }
    for name, room in spec["rooms"].items():
        rows = room["rows"]
        width, height = len(rows[0]), len(rows)
        require(all(len(row) == width for row in rows), f"{name}: inconsistent row widths")
        water = room.get("water_level_tile", -1)
        values = (spec["legend"][row[x]] for x in range(width) for row in rows)
        lines = [name, f"{width}*{height}|{water}|0", *([""] * 9), "|".join(values) + "|"]
        terrain, water = decode_geometry(lines)
        digest = content_hash(terrain)
        write_json(terrain_path(output, digest), terrain)
        asset = f"{source.name}#{name}"
        manifest["room_assets"][asset] = {"water_level_tile": water, "water_in_front": False,
                                          "baked_abstract_nodes": None, "level_items": [], "issues": []}
        manifest["rooms"][f"fixture/TEST/{name}"] = {
            "room": name, "map_id": "fixture", "region": "TEST", "terrain": digest,
            "world": source.name, "room_asset": asset, "settings": None, "atlas_size": None,
            "excluded_placed_object_indices": [], "tags": [], "links": [], "spawns": [], "issues": [],
        }
    write_json(output / MANIFEST, seal(manifest))

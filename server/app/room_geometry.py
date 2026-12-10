"""Decode installed Rain World room map topology for the read-only chart."""
from array import array
from dataclasses import dataclass
from functools import lru_cache

AIR, SOLID, SLOPE, FLOOR, ENTRANCE = range(5)
TILE_SPECIAL = {7: "hive", 8: "waterfall", 10: "garbagehole", 11: "wormgrass"}
NODE_FLAGS = {4: "exit", 5: "den", 9: "npc", 12: "transport"}
CARDINAL = ((-1, 0), (0, -1), (1, 0), (0, 1))


@dataclass(frozen=True)
class Tile:
    terrain: int
    flags: frozenset[int]
    node: str | None

    @property
    def pipe(self):
        return self.node is not None or 3 in self.flags


def trace_pipe(start, tiles):
    current = previous = start
    path = [start]
    visited = {start}
    while True:
        x, y = current
        delta = x - previous[0], y - previous[1]
        straight = (delta,) if delta != (0, 0) else ()
        options = (*straight, *CARDINAL)
        next_tile = next(((x + dx, y + dy) for dx, dy in options
                          if (x + dx, y + dy) != previous
                          and (tile := tiles.get((x + dx, y + dy))) is not None and tile.pipe), None)
        if next_tile in visited or next_tile is None:
            return "dead", current, path
        path.append(next_tile)
        visited.add(next_tile)
        tile = tiles[next_tile]
        if tile.terrain == ENTRANCE:
            return "normal", next_tile, path
        if tile.node:
            return tile.node, next_tile, path
        previous, current = current, next_tile


def chart_geometry(tiles, width, height, water):
    """Build compact cartographic paths. SVG uses the top edge as its origin."""
    walls, outlines, beams, backwalls = [], [], [], []

    def solid(x, y):
        return (tile := tiles.get((x, y))) is not None and tile.terrain == SOLID

    for y in range(height):
        top = height - y - 1
        # Runs keep long rows of identical tiles compact.
        for kind, parts in (("solid", walls), ("background", backwalls)):
            start = None
            for x in range(width + 1):
                tile = tiles.get((x, y))
                matched = tile is not None and (tile.terrain == SOLID if kind == "solid"
                                                else tile.terrain != SOLID and 6 in tile.flags)
                if matched and start is None:
                    start = x
                elif not matched and start is not None:
                    parts.append(f"M{start} {top}h{x - start}v1H{start}z")
                    start = None
        for x in range(width):
            tile = tiles[x, y]
            if tile.terrain == SOLID:
                if not solid(x, y + 1):
                    outlines.append(f"M{x} {top}h1")
                if not solid(x, y - 1):
                    outlines.append(f"M{x} {top + 1}h1")
                if not solid(x - 1, y):
                    outlines.append(f"M{x} {top}v1")
                if not solid(x + 1, y):
                    outlines.append(f"M{x + 1} {top}v1")
            elif tile.terrain == SLOPE:
                if solid(x - 1, y):
                    if solid(x, y - 1):
                        walls.append(f"M{x} {top}v1h1z")
                    elif solid(x, y + 1):
                        walls.append(f"M{x} {top}h1L{x} {top+1}z")
                elif solid(x + 1, y):
                    if solid(x, y - 1):
                        walls.append(f"M{x+1} {top}v1h-1z")
                    elif solid(x, y + 1):
                        walls.append(f"M{x} {top}h1v1z")
            elif tile.terrain == FLOOR:
                outlines.append(f"M{x} {top+.5}h1")
            if 1 in tile.flags:
                beams.append(f"M{x+.5} {top}v1")
            if 2 in tile.flags:
                beams.append(f"M{x} {top+.5}h1")
    return {"walls": "".join(walls), "edge": "".join(outlines), "beams": "".join(beams),
            "background": "".join(backwalls), "water": water if 0 <= water < height else None}


@lru_cache(maxsize=8)
def read_room_tiles(path):
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    return decode_room_tiles(lines)


def decode_room_tiles(lines, *, tile_codes=None):
    if len(lines) < 12:
        raise ValueError("Missing room tile row")
    dimensions, *metadata = lines[1].split("|")
    width, height = map(int, dimensions.split("*"))
    if width < 1 or height < 1 or width * height > 350_000:
        raise ValueError("Room tile dimensions out of range")
    encoded = lines[11].removesuffix("|").split("|")
    if len(encoded) != width * height:
        raise ValueError("Room dimensions disagree with tile row")
    water = int(metadata[0]) if metadata else -1
    tiles = {}
    for index, encoded_tile in enumerate(encoded):
        terrain, *flags = map(int, encoded_tile.split(","))
        if tile_codes is not None:
            tile_codes.append((terrain, *flags))
        cell = index // height, height - 1 - index % height
        node = next((NODE_FLAGS[flag] for flag in reversed(flags) if flag in NODE_FLAGS), None)
        tiles[cell] = Tile(terrain, frozenset(flags), node)
    # Abstract nodes are grouped by type, then scan top rows from left to right.
    in_node_order = sorted(tiles, key=lambda cell: (-cell[1], cell[0]))
    nodes = tuple(cell for kind in ("exit", "den", "transport") for cell in in_node_order
                  if tiles[cell].node == kind)
    index_of = {cell: index for index, cell in enumerate(nodes)}
    entrances = []
    for start, tile in tiles.items():
        if tile.terrain == ENTRANCE:
            kind, end, path_points = trace_pipe(start, tiles)
            entrances.append((kind, start, end, path_points, index_of.get(end)))
    return width, height, water, tiles, nodes, entrances


@lru_cache(maxsize=56)
def load_room(path):
    width, height, water, tiles, nodes, entrances = read_room_tiles(path)
    specials = [(kind, cell) for cell, tile in tiles.items()
                for flag, kind in TILE_SPECIAL.items() if flag in tile.flags]
    return width, height, nodes, entrances, specials, chart_geometry(tiles, width, height, water)


@dataclass(frozen=True)
class RoomTopology:
    width: int
    height: int
    zones: array
    exits: frozenset[tuple[int, int]]
    supports: bytes
    grass: frozenset[tuple[int, int]]
    shortcuts: dict[tuple[int, int], tuple[int, int]]

    def zone(self, x, y, *, at_exit=False):
        if not (0 <= x < self.width and 0 <= y < self.height) or (at_exit and (x, y) not in self.exits):
            return None
        return self.zones[y * self.width + x] or None


@lru_cache(maxsize=192)
def navigation_topology(path):
    width, height, water, tiles, _, entrances = read_room_tiles(path)
    available = {(x, y) for (x, y), tile in tiles.items() if tile.terrain != SOLID}
    shortcuts = {start: end for kind, start, end, _, _ in entrances if kind == "normal"}
    shortcuts = {start: end for start, end in shortcuts.items() if shortcuts.get(end) == start}
    zones = array("I", [0]) * (width * height)
    zone = 0
    for origin in tiles:
        if origin not in available:
            continue
        zone += 1
        available.remove(origin)
        pending = [origin]
        while pending:
            x, y = pending.pop()
            zones[y * width + x] = zone
            neighbors = [(x + dx, y + dy) for dx, dy in CARDINAL]
            if (x, y) in shortcuts:
                neighbors.append(shortcuts[x, y])
            for cell in neighbors:
                if cell in available:
                    available.remove(cell)
                    pending.append(cell)
    exits = frozenset(start for kind, start, _, _, _ in entrances if kind == "exit")
    supports = bytearray(width * height)
    grass = set()
    beams = {cell for cell, tile in tiles.items() if tile.flags & {1, 2}}
    for (x, y), tile in tiles.items():
        if 11 in tile.flags:
            grass.update((x, y + dy) for dy in range(3) if (x, y + dy) in tiles)
        if tile.terrain == SOLID:
            continue
        footing = any((below := tiles.get((x, y - dy))) is not None and below.terrain in (SOLID, SLOPE, FLOOR)
                      for dy in (1, 2, 3))
        wall_jump = all((side := tiles.get((x + dx, y))) is not None and side.terrain == SOLID for dx in (-1, 1))
        supports[y * width + x] = footing or wall_jump or 0 <= y <= water or any((x + dx, y) in beams for dx in (-1, 0, 1))
    return RoomTopology(width, height, zones, exits, bytes(supports), frozenset(grass), shortcuts)


@lru_cache(maxsize=256)
def movement_reach(path, start, avoid_grass):
    """An estimate from solid ground, beams, water and drops, without simulating jumps."""
    topology = navigation_topology(path)
    width, height = topology.width, topology.height
    reached = bytearray(width * height)
    if not topology.zone(*start):
        return bytes(reached)
    hazards = topology.grass if avoid_grass else ()
    pending = [start]
    reached[start[1] * width + start[0]] = 1
    while pending:
        x, y = pending.pop()
        supported = topology.supports[y * width + x]
        pipe = topology.shortcuts.get((x, y))
        neighbors = [(x + dx, y + dy) for dx, dy in CARDINAL]
        if pipe:
            neighbors.append(pipe)
        for nx, ny in neighbors:
            cell = (nx, ny)
            if cell in hazards or not topology.zone(nx, ny):
                continue
            index = ny * width + nx
            if reached[index]:
                continue
            landing = topology.supports[index]
            if cell != pipe and ((ny > y and not (supported and landing)) or (ny == y and not (supported or landing))):
                continue
            reached[index] = 1
            pending.append(cell)
    return bytes(reached)

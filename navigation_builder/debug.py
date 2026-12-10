"""Render local tile coordinates for debugging."""

from html import escape

from server.app.room_geometry import ENTRANCE, FLOOR, SLOPE, SOLID, chart_geometry

from .dataset import tiles


ROLE_STYLE = {
    "player_endpoint": ("@", "#6fe0ba"),
    "player_internal": ("o", "#7bb7f5"),
    "creature_only": ("c", "#cc9ce4"),
    "inactive_exit": ("x", "#828c91"),
    "unclassified": ("?", "#f2b76f"),
}


def ascii_room(room, classified=None):
    grid = tiles(room.terrain)
    width, height = (room.terrain[key] for key in ("width", "height"))
    water = room.room_asset["water_level_tile"]

    mouths = {tuple(row["start"]): ROLE_STYLE[row["role"]][0] for row in classified or ()}

    def symbol(x, y):
        tile = grid[x, y]
        for flag, mark in ((11, "!"), (8, "w"), (10, "g"), (7, "h")):
            if flag in tile.flags:
                return mark
        if tile.terrain == ENTRANCE:
            return mouths.get((x, y), "O")
        if tile.node:
            return {"exit": "E", "den": "D", "npc": "N", "transport": "T"}[tile.node]
        if tile.pipe:
            return ":"
        if tile.terrain:
            return {SOLID: "#", SLOPE: "/", FLOOR: "="}.get(tile.terrain, "?")
        return {frozenset({1, 2}): "+", frozenset({1}): "|", frozenset({2}): "-"}.get(
            tile.flags & {1, 2}, "~" if water != -1 and y <= water else ".")

    return "\n".join("".join(symbol(x, y) for x in range(width)) for y in reversed(range(height)))


def svg_room(room, classified=None):
    grid = tiles(room.terrain)
    width, height = (room.terrain[key] for key in ("width", "height"))
    water = room.room_asset["water_level_tile"]
    shapes = chart_geometry(grid, width, height, water)
    result = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
              f'<rect width="{width}" height="{height}" fill="#162024"/>']
    if water >= 0:
        depth = min(height, water + 1)
        result.append(f'<rect width="{width}" y="{height - depth}" height="{depth}" fill="#235369"/>')
    for key, fill, stroke, weight in (("background", "#263a40", "none", 0), ("walls", "#53636a", "none", 0),
                                      ("edge", "none", "#96a4a8", .09), ("beams", "none", "#e2c085", .13)):
        if shapes[key]:
            result.append(f'<path d="{shapes[key]}" fill="{fill}" stroke="{stroke}" stroke-width="{weight}"/>')
    for (x, y), tile in grid.items():
        for flag, color in ((7, "#dcb95d"), (8, "#5ab7e7"), (10, "#a995ba"), (11, "#e16669")):
            if flag in tile.flags:
                result.append(f'<rect x="{x}" y="{height - y - 1}" width="1" height="1" fill="{color}" opacity=".65"/>')
    pipes = room.terrain["shortcuts"] if classified is None else classified
    for pipe in pipes:
        points = " ".join(f"{x + .5},{height - y - .5}" for x, y in pipe["path"])
        x, y = pipe["start"]
        role = pipe.get("role")
        _, color = ROLE_STYLE.get(role, ("O", "#6fe0ba"))
        if role:
            label = f'{role}: {pipe["kind"]} ({x}, {y})'
            if pipe.get("target"):
                label += f' → {pipe["target"]}'
            result.append(f'<g data-shortcut-role="{role}" data-mouth="{x},{y}"><title>{escape(label)}</title>')
        dash = ' stroke-dasharray=".25 .15"' if role in ("unclassified", "inactive_exit") else ""
        result.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width=".15" opacity=".65"{dash}/>')
        fill = "none" if role in ("unclassified", "inactive_exit") else color
        result.append(f'<circle cx="{x + .5}" cy="{height - y - .5}" r=".23" fill="{fill}" stroke="{color}" stroke-width=".08"/>')
        if role:
            result.append("</g>")
    return "\n".join([*result, "</svg>", ""])

"""Campaign overview. Coordinates are flat tiles, positive y down."""

import heapq
import math
import re
from .maps import has_room_bounds, read, room_path

layout = {
    "OE": (0, 3590, "efb175", 1920, 340),
    "LF": (2070, 2080, "8ac6df", 750, 390),
    "SU": (3830, 2570, "63e6b4", 660, 320),
    "HI": (5260, 2390, "70d7e6", 615, 260),
    "SI": (3790, 1020, "f3c7a0", 640, 320),
    "CC": (5490, 785, "ff9560", 470, 540),
    "SS": (8210, 0, "dea2ff", 490, 670),
    "UW": (7200, 1000, "f5c169", 290, 680),
    "SH": (7010, 2740, "aa9bdc", 1070, 290),
    "VS": (6030, 3510, "e48fba", 660, 390),
    "DS": (4520, 4120, "c68cfc", 560, 300),
    "SB": (3430, 4970, "e17a71", 1110, 430),
    "GW": (6110, 4540, "b8d769", 930, 220),
    "SL": (8590, 4190, "87cdc6", 1160, 405),
    "MS": (11150, 3570, "689ff1", 1040, 770),
}

aliases = {"LM": "SL", "DM": "MS", "UG": "DS", "CL": "SH", "RM": "SS"}
layout.update(
    LC=(7950, -1850, "ffd370", 700, 500),
    HR=(4000, 6500, "ef9185", 850, 450),
)


def locks(provider, map_id):
    result = {}
    roots = [provider.base]
    if map_id.startswith("downpour-") or map_id == "watcher":
        roots.extend([provider.dlc.parent / "modify/world", provider.merged])
    for root in roots:
        path = root / "gates/locks.txt"
        if path.is_file():
            for line in read(path).splitlines():
                fields = [s.strip() for s in line.removeprefix("[ADD]").split(":")]
                if len(fields) >= 3 and fields[0].startswith("GATE_"):
                    result[fields[0]] = fields[1:3]
    return result


def requirements(pair, values):
    # Gate names do not reliably encode physical left and right.
    sides = [p[3] for p in pair]
    if sides[0] is None and sides[1] is not None:
        sides[0] = 1 - sides[1]
    if sides[1] is None and sides[0] is not None:
        sides[1] = 1 - sides[0]
    if sides[0] == sides[1] or not values:
        return {p[0]: "?" for p in pair}
    return {p[0]: values[i] for p, i in zip(pair, sides)}


def position(data, c, r, slot, watcher):
    key = aliases.get(c, c)
    if watcher or key not in layout:
        x, y = slot[0], slot[1]
        color = list(layout.values())[len(data) % len(layout)][2]
        tx, ty = r["w"] / 2, r["h"] / 2
    else:
        x, y, color, tx, ty = layout[key]
        if key != c or c in ("LC", "HR"):
            tx, ty = r["w"] / 2, r["h"] / 2

    # Keep the original anchors unless the campaign geometry actually overlaps.
    def clear(u, v):
        for p in data.values():
            if (
                u + r["w"] <= p["x"]
                or v + r["h"] <= p["y"]
                or u >= p["x"] + p["w"]
                or v >= p["y"] + p["h"]
            ):
                continue
            for a, b, w, h, _ in r["rooms"].values():
                for x, y, width, height, _ in p["rooms"].values():
                    dx = x + p["x"] - u - a
                    dy = y + p["y"] - v - b
                    if -width < dx < w and -height < dy < h:
                        return False
        return True

    if not clear(x, y):
        for n in range(1, 200):
            candidates = [
                (x + i * 100, y + j * 100)
                for i in range(-n, n + 1)
                for j in range(-n, n + 1)
                if max(abs(i), abs(j)) == n
            ]
            found = next(
                (
                    (u, v)
                    for u, v in sorted(candidates, key=lambda p: math.dist(p, (x, y)))
                    if clear(u, v)
                ),
                None,
            )
            if found:
                x, y = found
                break
    r.update(x=x, y=y, color="#" + color, tx=x + tx, ty=y + ty)


def portal_records(room, settings):
    """Read directed destinations separately from candidate landing rooms."""
    for kind, payload in re.findall(
        r"(WarpPoint|SpinningTopSpot|DynamicWarpTarget)><[^,<>]+><[^,<>]+><([^,\n]*)",
        settings,
    ):
        fields = payload.strip().split("~")
        if kind == "DynamicWarpTarget":
            if len(fields) >= 5 and fields[2] != "999":
                yield (
                    room,
                    "bad" if fields[4] == "true" else "landing",
                    None,
                    None,
                    fields[2],
                )
            continue
        if kind == "SpinningTopSpot":
            if len(fields) < 5 or fields[2] != "Watcher":
                continue
            target, dest = fields[3:5]
            category = "echoRipple" if fields[8:9] == ["true"] else "echo"
        else:
            if len(fields) < 6 or fields[2] not in ("Watcher", "NULL"):
                continue
            target, dest = fields[4:6]
            category = "ripple" if fields[25:26] == ["true"] else "warp"
        # OverWorld.InitiateSpecialWarp_WarpPoint resolves these blank fields
        # at travel time. Do not turn an arbitrary dynamic roll into a fixed edge.
        source = room.partition("_")[0]
        if category in ("ripple", "echoRipple") and dest == "NULL":
            if source == "WARA":
                target = "WAUA"  # E01, B02B or BATH, according to progression.
            else:
                target, dest = "WRSA", "WRSA_L01"
        elif target == "NULL" and source in {"WGWR", "WHIR", "WSUR", "WDSR"}:
            category, target = (
                "rot",
                "WORA",
            )  # conditional alternative to a dynamic roll
        yield (
            room,
            category,
            None if target == "NULL" else target.upper(),
            None if dest == "NULL" else dest.upper(),
            None,
        )


def overview(provider, map_id, items):
    data = {}
    gates = {}
    warps = []
    walls = {}
    cost = {}
    step = 10
    watcher = map_id == "watcher"
    slot = [0, 0]
    bottom = 0
    for item in items:
        if item["role"] == "other" and not watcher:
            continue
        c = item["id"]
        region = provider.region(map_id, c)
        if not region:
            continue
        flat = region.get("flat")
        h, w = (flat or region)["bounds"][1]
        rooms = {}
        for i, m in region["rooms"].items():
            if not has_room_bounds(m):
                continue
            y, x = m["flat"] if flat else (m["y"], m["x"])
            rooms[i] = [x, h - y - m["height"], m["width"], m["height"], m.get("poi")]
        if not rooms:
            continue
        r = dict(
            w=w,
            h=h,
            rooms=rooms,
            name=item["name"],
            image=flat["image"] if flat else None,
            links=[],
        )
        position(data, c, r, slot, watcher)
        data[c] = r
        slot[0] += max(w, 1800) + 650
        bottom = max(bottom, slot[1] + h)
        if len(data) % 6 == 0:
            slot = [0, bottom + 720]

        def project(i, p):
            m = region["rooms"][i]
            a, b, _, height, _ = rooms[i]
            return [b + height - p[0] + m["y"], a + p[1] - m["x"]]

        connections = region.get("connections", {})
        for i, edges in connections.items():
            for e in edges:
                j = e["target"]
                if i in rooms and j in rooms and e.get("exit") and e.get("arrival"):
                    r["links"].append(
                        [
                            i,
                            j,
                            project(i, e["exit"]),
                            project(j, e["arrival"]),
                            e.get("direction"),
                            e.get("arrival_direction"),
                        ]
                    )
        for i, m in region["rooms"].items():
            if not i.startswith("GATE_") or not provider.resolve_gate_partner(
                map_id, c, i
            ):
                continue
            side = None
            if i in rooms:
                a, b, width, height, _ = rooms[i]
                u = a + width / 2
                v = b + height / 2
                sides = {
                    int(e["exit"][1] > m["x"] + width / 2)
                    for e in connections.get(i, [])
                    if e.get("exit")
                }
                if len(sides) == 1:
                    side = sides.pop()
            else:
                point = next(
                    (
                        project(j, e["exit"])
                        for j, es in connections.items()
                        if j in rooms
                        for e in es
                        if e["target"] == i and e.get("exit")
                    ),
                    None,
                )
                if not point:
                    continue
                v, u = point
            gates.setdefault(i, []).append((c, u + r["x"], v + r["y"], side))
        if watcher:
            records = []
            for i in rooms:
                path = room_path(
                    provider.game, map_id, i, ("_settings-watcher", "_settings")
                )
                if path:
                    records.extend(portal_records(i, read(path)))
            known = {(i, b, j) for i, _, b, j, _ in records}
            for rift in region.get("rifts", []):
                key = rift["room"], rift["target_region"], rift["target_room"]
                if key not in known and key[0] in rooms:
                    records.append((key[0], "warp", key[1], key[2], None))
            r["portals"] = list(dict.fromkeys(records))
            for i, _, target, j, _ in r["portals"]:
                if target and target != c and j:
                    warps.append((c, i, target, j))
        if not watcher:
            for i, (u, v, b, h1, _) in rooms.items():
                a = r["x"] + u
                t = r["y"] + v
                for X in range(
                    math.floor((a - 40) / step), math.ceil((a + b + 40) / step)
                ):
                    for Y in range(
                        math.floor((t - 40) / step), math.ceil((t + h1 + 40) / step)
                    ):
                        d = max(
                            a - X * step,
                            X * step - a - b,
                            t - Y * step,
                            Y * step - t - h1,
                        )
                        if d <= 3:
                            walls[X, Y] = (c, i)
                        elif d < 36:
                            cost[X, Y] = max(
                                cost.get((X, Y), 0), 1.6 if d < 14 else 0.38
                            )
    edges = []
    values = locks(provider, map_id) if gates else {}
    pairs = [(i, p) for i, p in gates.items() if len(p) == 2]
    for i, pair in sorted(
        pairs, key=lambda item: math.dist(item[1][0][1:3], item[1][1][1:3])
    ):
        edges.append(
            dict(
                id=i,
                a=pair[0][0],
                b=pair[1][0],
                points=(
                    [list(point[1:3]) for point in pair]
                    if watcher
                    else route(pair, walls, cost, step)
                ),
                karma=requirements(pair, values.get(i)),
            )
        )
    return dict(
        islands=watcher,
        regions=data,
        edges=edges,
        warps=[
            p
            for p in dict.fromkeys(warps)
            if p[3] in data.get(p[2], {}).get("rooms", {})
        ],
    )


def route(pair, walls, cost, step):
    z = [(round(x / step), round(y / step)) for c, x, y, l in pair]
    ignore = {walls.get(k) for k in z}
    (x, y), (u, v) = z
    dist = {}
    came = {}
    q = [(0, 0, x, y, 2)]
    while q and len(dist) < 120000:
        _, g, x, y, axis = heapq.heappop(q)
        if g > dist.get((x, y, axis), 0):
            continue
        if (x, y) == (u, v):
            break
        for a, b, j in ((x + 1, y, 0), (x - 1, y, 0), (x, y + 1, 1), (x, y - 1, 1)):
            if (a, b) in walls and walls[a, b] not in ignore:
                continue
            h = g + 1 + cost.get((a, b), 0) + (14 if axis != 2 and j != axis else 0)
            if h >= dist.get((a, b, j), 1e9):
                continue
            dist[a, b, j] = h
            came[a, b, j] = (x, y, axis)
            heapq.heappush(q, (h + 1.2 * (abs(a - u) + abs(b - v)), h, a, b, j))
    else:
        a, b = [list(p[1:3]) for p in pair]
        return [a, [a[0], b[1]], b]
    pts = []
    last = -1
    while True:
        if last != axis:
            pts.append([x * step, y * step])
        cost[x, y] = cost.get((x, y), 0) + 4
        if axis == 2:
            break
        last = axis
        x, y, axis = came[x, y, axis]
    pts.reverse()
    for n, nb in [(0, 1), (-1, -2)]:
        _, x, y, _ = pair[n]
        if len(pts) > 2:
            ax = 0 if pts[n][0] == pts[nb][0] else 1
            pts[nb][ax] = (x, y)[ax]
        pts[n] = [x, y]
    return pts

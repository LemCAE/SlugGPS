"""Conservative local placement improvements for the flat projection."""

from math import hypot

OUTWARD = ((1, 0), (0, 1), (-1, 0), (0, -1))


def portal(room, box, point):
    return box[0] + point[1] - room["x"], box[1] + point[0] - room["y"]


def intersects(a, b, box):
    lo, hi = 0., 1.
    for i in (0, 1):
        delta = b[i] - a[i]
        if not delta:
            if not box[i] <= a[i] <= box[i + 2]:
                return False
            continue
        ends = sorted(((box[i] - a[i]) / delta, (box[i + 2] - a[i]) / delta))
        lo, hi = max(lo, ends[0]), min(hi, ends[1])
        if lo > hi:
            return False
    return True


def crosses(a, b, c, d):
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def curve(a, b, direction, arrival):
    # Same control points and subdivision as the flat map's rendered connection.
    if direction not in range(4) or arrival not in range(4):
        return (a, b)
    span = hypot(b[0] - a[0], b[1] - a[1]) / 4
    first = tuple(x + v * span for x, v in zip(a, OUTWARD[direction]))
    last = tuple(x + v * span for x, v in zip(b, OUTWARD[arrival]))
    result = []
    for i in range(13):
        t = i / 12
        u = 1 - t
        result.append(tuple(u ** 3 * p + 3 * u ** 2 * t * q + 3 * u * t ** 2 * r + t ** 3 * s
                            for p, q, r, s in zip(a, first, last, b)))
    return result


def place_shelters(rooms, neighbors, placed, left, bottom):
    for name in sorted(rooms):
        room = rooms[name]
        if room.get("poi") != "shelter" or len(neighbors[name]) != 1:
            continue
        parent, (mouth, parent_mouth, facing, parent_facing) = next(iter(neighbors[name].items()))
        if mouth is None or parent_mouth is None or rooms[parent].get("poi") == "shelter":
            continue
        old, parent_box = placed[name], placed[parent]
        w, h = room["width"], room["height"]
        a = portal(rooms[parent], parent_box, parent_mouth)
        old_port = portal(room, old, mouth)
        if not (old[0] <= old_port[0] <= old[2] and old[1] <= old_port[1] <= old[3]
                and parent_box[0] <= a[0] <= parent_box[2] and parent_box[1] <= a[1] <= parent_box[3]):
            continue
        old_distance = hypot(a[0] - old_port[0], a[1] - old_port[1])
        if old_distance < 16:
            continue
        obstacles = [box for key, box in placed.items() if key not in (name, parent)]
        blocked = [(x - 3, y - 3, right + 3, top + 5) for x, y, right, top in obstacles]
        lines = []
        for key in sorted(neighbors):
            for target, (out, incoming, direction, arrival) in sorted(neighbors[key].items()):
                if key >= target or name in (key, target) or out is None or incoming is None:
                    continue
                points = curve(portal(rooms[key], placed[key], out),
                               portal(rooms[target], placed[target], incoming), direction, arrival)
                lines.append((bounds(points), tuple(zip(points, points[1:]))))

        def crossings(points):
            area = bounds(points)
            return sum(any(crosses(p, q, r, s) for p, q in zip(points, points[1:]) for r, s in line)
                       for other, line in lines if touches(area, other))

        old_crossings = crossings(curve(a, old_port, parent_facing, facing))

        def through_shelter(box):
            return sum(any(intersects(p, q, box) for p, q in line)
                       for area, line in lines if touches(area, box))

        old_through = through_shelter(old)
        local_x, local_y = old_port[0] - old[0], old_port[1] - old[1]
        best = None
        x0, y0, x1, y1 = parent_box
        for gap in (6, 10, 14):
            for slide in (0, -6, 6, -12, 12, -16, 16, -20, 20, -24, 24, -36, 36):
                dx, dy = round(a[0] - local_x + slide), round(a[1] - local_y + slide)
                for x, y in ((x0 - w - gap, dy), (x1 + gap, dy), (dx, y0 - h - gap), (dx, y1 + gap)):
                    box = x, y, x + w, y + h
                    if x < left or y < bottom or any(
                        l < x + w and x < r and b < y + h + 5 and y < t for l, b, r, t in blocked
                    ):
                        continue
                    b = portal(room, box, mouth)
                    vx, vy = b[0] - a[0], b[1] - a[1]
                    distance = hypot(vx, vy)
                    if distance + 4 >= old_distance:
                        continue
                    points = curve(a, b, parent_facing, facing)
                    if any(clip_count(points, obstacle) for obstacle in obstacles):
                        continue
                    crossing = crossings(points)
                    if crossing > old_crossings or through_shelter(box) > old_through:
                        continue
                    turn_cost = 0
                    for direction, sign in ((parent_facing, 1), (facing, -1)):
                        if direction in range(4):
                            fx, fy = OUTWARD[direction]
                            turn_cost += max(0, -sign * (vx * fx + vy * fy))
                    score = distance + .5 * turn_cost + 20 * crossing
                    candidate = (score, box)
                    if best is None or candidate < best:
                        best = candidate
        if best:
            placed[name] = best[1]
    return left, bottom


def bounds(points):
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def touches(a, b, gap=0):
    return a[0] < b[2] + gap and a[2] + gap > b[0] and a[1] < b[3] + gap and a[3] + gap > b[1]


def clip_count(points, box):
    return touches(bounds(points), box) and any(intersects(a, b, box) for a, b in zip(points, points[1:]))


def improve_flat_placement(rooms, neighbors, placed):
    """One bounded relaxation of ordinary rooms, then attach eligible shelter leaves."""
    left = min(box[0] for box in placed.values())
    bottom = min(box[1] for box in placed.values())
    links = {(key, peer): data for key, peers in neighbors.items() for peer, data in peers.items()
             if key < peer and None not in data[:2]}
    incident = {name: [] for name in rooms}
    for edge in sorted(links):
        for end in edge:
            incident[end].append(edge)

    def make_path(edge, moved=None, candidate=None):
        key, peer = edge
        out, incoming, direction, arrival = links[edge]
        a, b = (portal(rooms[name], candidate if name == moved else placed[name], point)
                for name, point in ((key, out), (peer, incoming)))
        points = curve(a, b, direction, arrival)
        vx, vy = b[0] - a[0], b[1] - a[1]
        turns = sum(max(0, -sign * (vx * OUTWARD[d][0] + vy * OUTWARD[d][1]))
                    for d, sign in ((direction, 1), (arrival, -1)) if d in range(4))
        return points, bounds(points), hypot(vx, vy) + .5 * turns

    paths = {edge: make_path(edge) for edge in links}
    offsets = ((-8, 0), (8, 0), (0, -8), (0, 8), (-16, 0), (16, 0), (0, -16), (0, 16),
               (-8, -8), (-8, 8), (8, -8), (8, 8))
    for name in sorted(rooms, key=lambda key: (-len(neighbors[key]), key)):
        edges = incident[name]
        if rooms[name].get("poi") or not edges or len(edges) != len(neighbors[name]):
            continue
        old = placed[name]
        others = {key: box for key, box in placed.items() if key != name}
        other_lines = {edge: path for edge, path in paths.items() if name not in edge}
        near_room = [points for points, area, _ in other_lines.values() if touches(area, old, 16)]

        def trouble(active, box):
            clips = sum(clip_count(points, box) for points in near_room)
            crossings = 0
            for edge, (points, area, _) in active.items():
                clips += sum(1 for peer, obstacle in others.items()
                             if peer not in edge and touches(area, obstacle) and clip_count(points, obstacle))
                for other, (line, other_area, _) in other_lines.items():
                    if not set(edge).isdisjoint(other) or not touches(area, other_area):
                        continue
                    crossings += any(crosses(a, b, c, d) for a, b in zip(points, points[1:])
                                     for c, d in zip(line, line[1:]))
            return clips, crossings

        current = {edge: paths[edge] for edge in edges}
        old_clips, old_crossings = trouble(current, old)
        best_cost = sum(path[2] for path in current.values()) + 32 * old_clips + 18 * old_crossings - 2
        best = None
        for dx, dy in offsets:
            box = old[0] + dx, old[1] + dy, old[2] + dx, old[3] + dy
            if box[0] < left or box[1] < bottom or any(touches(box, other, 4) for other in others.values()):
                continue
            # Preserve clearly authored neighbor order in both axes, even for multi-exit rooms.
            reverses = False
            for peer in neighbors[name]:
                other = others[peer]
                for axis, offset in enumerate((dx, dy)):
                    separation = (other[axis] + other[axis + 2] - old[axis] - old[axis + 2]) / 2
                    if abs(separation) >= 8 and separation * (separation - offset) < 0:
                        reverses = True
            if reverses:
                continue
            active = {edge: make_path(edge, name, box) for edge in edges}
            clips, crossings = trouble(active, box)
            if clips > old_clips or crossings > old_crossings:
                continue
            cost = sum(path[2] for path in active.values()) + .4 * hypot(dx, dy) + 32 * clips + 18 * crossings
            if cost < best_cost:
                best_cost = cost
                best = box, active
        if best:
            placed[name], active = best
            paths.update(active)

    return place_shelters(rooms, neighbors, placed, left, bottom)

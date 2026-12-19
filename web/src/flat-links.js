// Flat map coordinates are [y, x], in tiles. Route from the most detailed
// available endpoints, then share the result with navigation.
const OUT = [[0, 1], [1, 0], [0, -1], [-1, 0]];
const distance = (a, b) => Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]);
const between = (x, a, b) => a <= x && x <= b;
const BEND = 7;
// Try a local detour for a junction or two crossings, but keep an isolated
// crossing if avoiding it would require a long trip around another room.
const CROSSING = 48;
const JUNCTION = 72;
const SHARED_RUN = 130;
const DETOUR_THRESHOLD = 80;

function segment(a, b) {
  return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
}

function intersects(a, b, gap = 0) {
  return a[0] <= b[2] + gap && b[0] <= a[2] + gap && a[1] <= b[3] + gap && b[1] <= a[3] + gap;
}

function turnCost(a, b, direction) {
  const facing = OUT[direction];
  if (!facing) return 0;
  const axis = a[0] === b[0] ? 1 : 0;
  return 8 * (1 - Math.sign(b[axis] - a[axis]) * facing[axis]);
}

// For a blocked corridor search only the tracks alongside nearby rooms.
// Each state is a corner plus the axis of the next straight run.
function detour(start, end, obstacles, segmentCost) {
  const span = segment(start, end);
  const nearby = obstacles.filter(box => intersects(span, box, 48));
  const tracks = [0, 1].map(i => new Set([start[i], end[i], ...nearby.flatMap(b => [b[i] - 3, b[i + 2] + 3])]));
  const queue = [0, 1].map(axis => ({axis, path: [start], cost: 0, estimate: 0}));
  const costs = new Map(queue.map(({axis}) => [start + "/" + axis, 0]));
  while (queue.length) {
    let best = 0;
    for (let i = 1; i < queue.length; i++) if (queue[i].estimate < queue[best].estimate) best = i;
    const {axis, path, cost} = queue[best];
    queue[best] = queue[queue.length - 1];
    queue.pop();
    const point = path.at(-1);
    if (distance(point, end) === 0) return path;
    if (cost > costs.get(point + "/" + axis)) continue;
    for (const value of tracks[axis]) {
      if (value === point[axis]) continue;
      const next = [...point];
      next[axis] = value;
      const id = next + "/" + (1 - axis);
      const previous = costs.get(id) ?? Infinity;
      if (cost + Math.abs(point[axis] - value) + BEND >= previous) continue;
      const total = cost + segmentCost(point, next) + BEND;
      if (total >= previous) continue;
      costs.set(id, total);
      queue.push({axis: 1 - axis, path: [...path, next], cost: total, estimate: total + distance(next, end)});
    }
  }
}

function route(link, boxes, lines) {
  const {start, end, from, to, edge} = link;
  const span = segment(start, end);
  const obstacles = boxes.filter(box => box !== from && box !== to);
  function segmentCost(a, b) {
    const line = segment(a, b);
    let cost = distance(a, b);
    for (const box of obstacles) {
      if (intersects(line, box)) return Infinity;
      if (intersects(line, box, 1.5)) cost += 12;
    }
    // A right-angle crossing remains legible. Shared runs and T-junctions
    // can look like a transfer to a different pipe.
    const axis = a[0] === b[0] ? 1 : 0;
    for (const other of lines) {
      if (!intersects(line, other, 1)) continue;
      if (other[axis] !== other[axis + 2]) cost += SHARED_RUN;
      else if (between(other[axis], line[axis] + 2, line[axis + 2] - 2)
          && between(line[1 - axis], other[1 - axis] + 2, other[3 - axis] - 2)) cost += CROSSING;
      else cost += JUNCTION;
    }
    return cost;
  }
  let best, score = Infinity;
  function tryPath(points) {
    const last = points.length - 1;
    let cost = (last - 1) * BEND + turnCost(start, points[1], edge.direction)
      + turnCost(end, points[last - 1], edge.arrival_direction);
    for (let i = 1; i <= last; i++) {
      cost += segmentCost(points[i - 1], points[i]);
      if (cost >= score) return;
    }
    best = points;
    score = cost;
  }

  if (start[0] === end[0] || start[1] === end[1]) {
    tryPath([start, end]);
  } else {
    tryPath([start, [start[0], end[1]], end]);
    tryPath([start, [end[0], start[1]], end]);
  }
  // Prefer the middle of the gap between the room walls for a dogleg.
  for (let axis = 0; axis < 2; axis++) {
    if (start[1 - axis] === end[1 - axis]) continue;
    const [low, high] = from[axis] < to[axis] ? [from, to] : [to, from];
    const lanes = new Set();
    if (low[axis + 2] < high[axis]) lanes.add((low[axis + 2] + high[axis]) / 2);
    lanes.add((start[axis] + end[axis]) / 2);
    if (!best || score > link.length + 26) {
      lanes.add(span[axis] - 4);
      lanes.add(span[axis + 2] + 4);
      for (const box of obstacles) {
        if (!intersects(span, box, 4)) continue;
        lanes.add(box[axis] - 3);
        lanes.add(box[axis + 2] + 3);
      }
    }
    for (const lane of lanes) {
      if (lane === start[axis] || lane === end[axis]) continue;
      const a = [...start], b = [...end];
      a[axis] = b[axis] = lane;
      tryPath([start, a, b, end]);
    }
  }
  if (!best || score >= link.length + DETOUR_THRESHOLD) {
    const alternative = detour(start, end, obstacles, segmentCost);
    if (alternative) tryPath(alternative);
  }
  return best;
}

function roundCorners(points, boxes, link) {
  const result = [points[0]];
  for (let i = 1; i < points.length - 1; i++) {
    const a = points[i - 1], b = points[i], c = points[i + 1];
    const radius = Math.min(2.5, distance(a, b) / 3, distance(b, c) / 3);
    const offset = point => b.map((v, axis) => v + radius * Math.sign(point[axis] - v));
    const first = offset(a), last = offset(c);
    const area = segment(first, last);
    if (boxes.some(box => box !== link.from && box !== link.to && intersects(area, box))) {
      result.push(b);
      continue;
    }
    for (const t of [0, .25, .5, .75, 1]) {
      result.push(b.map((v, axis) => (1 - t) ** 2 * first[axis] + 2 * t * (1 - t) * v + t ** 2 * last[axis]));
    }
  }
  result.push(points.at(-1));
  return result;
}

export function linkKey(source, target, start, end) {
  return `${source}:${start[0]},${start[1]}->${target}:${end[0]},${end[1]}`;
}

// The keys always identify the visible mouths. Only the gap between the
// native pipe ends is routed and rounded, never the tile paths themselves.
export function flatLinks(rooms, connections, project, trace = () => null) {
  const byRoom = new Map(Object.values(rooms).map(r => [r.id, [r.y, r.x, r.y + r.height, r.x + r.width]]));
  const links = [];
  const seen = new Set();
  for (const [source, edges] of Object.entries(connections)) {
    if (!byRoom.has(source)) continue;
    for (const edge of edges) {
      const target = edge.target;
      if (!edge.exit || !edge.arrival || source === target || !byRoom.has(target)) continue;
      const start = project(source, edge.exit), end = project(target, edge.arrival);
      const reverseKey = linkKey(target, source, end, start);
      if (seen.has(reverseKey)) continue;
      const forwardKey = linkKey(source, target, start, end);
      if (seen.has(forwardKey)) continue;
      const hasExactReverse = Boolean(connections[target]?.some(e =>
        e.target === source && e.exit && e.arrival &&
        project(target, e.exit)[0] === end[0] && project(target, e.exit)[1] === end[1] &&
        project(source, e.arrival)[0] === start[0] && project(source, e.arrival)[1] === start[1]));
      if (hasExactReverse && (source > target || (source === target && (start[0] > end[0] || (start[0] === end[0] && start[1] > end[1]))))) {
        continue;
      }
      seen.add(forwardKey);
      const fromPipe = trace(source, target, start) ?? [start];
      const toPipe = trace(target, source, end) ?? [end];
      const a = fromPipe.at(-1), b = toPipe.at(-1);
      links.push({source, target, start: a, end: b, fromPipe, toPipe, forwardKey, reverseKey, hasExactReverse,
        edge, from: byRoom.get(source), to: byRoom.get(target), length: distance(a, b)});
    }
  }
  const boxes = [...byRoom.values()];
  const paths = new Map(), lines = [];
  links.sort((a, b) => a.length - b.length || a.source.localeCompare(b.source) || a.target.localeCompare(b.target)
    || a.start[0] - b.start[0] || a.start[1] - b.start[1] || a.end[0] - b.end[0] || a.end[1] - b.end[1]);
  for (const link of links) {
    const points = route(link, boxes, lines);
    if (!points) continue;
    for (let i = 1; i < points.length; i++) lines.push(segment(points[i - 1], points[i]));
    const path = [...link.fromPipe.slice(0, -1), ...roundCorners(points, boxes, link),
      ...link.toPipe.slice(0, -1).reverse()];
    paths.set(link.forwardKey, path);
    if (link.hasExactReverse) paths.set(link.reverseKey, [...path].reverse());
  }
  return paths;
}

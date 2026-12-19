import {strict as assert} from "node:assert";
import {test} from "node:test";
import {flatLinks} from "../web/src/flat-links.js";

const room = (id, x, y, width = 10, height = 10) => ({id, x, y, width, height});
const project = (_, p) => p;
const link = (target, exit, arrival) => ({target, exit, arrival, direction: 0, arrival_direction: 2});

test("aligned exits are straight and missing endpoints are never invented", () => {
  const rooms = {A: room("A", 0, 0), B: room("B", 40, 0), C: room("C", 50, 20)};
  const start = [4.5, 8.5], end = [4.5, 41.5];
  const paths = flatLinks(rooms, {A: [link("B", start, end), link("C", start, null)]}, project);
  assert.deepEqual(paths.get("A/B"), [start, end]);
  assert.equal(paths.has("A/C"), false);
});

test("opposing mouths use the corridor and reverse along exactly the same rounded path", () => {
  const rooms = {A: room("A", 0, 0), B: room("B", 40, 30)};
  const a = [4.5, 8.5], b = [36.5, 41.5];
  const links = {B: [link("A", b, a)], A: [link("B", a, b)]};
  const paths = flatLinks(rooms, links, project);
  const path = paths.get("A/B");
  assert.deepEqual(paths.get("B/A"), [...path].reverse());
  assert.deepEqual(path[0], a);
  assert.deepEqual(path.at(-1), b);
  assert.equal(path[1][0], a[0]);
  assert.equal(path.at(-2)[0], b[0]);
  assert.ok(path.some(([y, x]) => x === 25 && y > a[0] && y < b[0]));
  assert.ok(path.some(([y, x], i) => i && y !== path[i - 1][0] && x !== path[i - 1][1]));
});

test("a one-way link can escape a blocked corridor without cutting across the surrounding rooms", () => {
  const walls = [room("N", 0, 14, 22, 10), room("S", 0, -14, 22, 10), room("W", 26, -12, 10, 34)];
  const rooms = {Z: room("Z", 0, 0), A: room("A", 50, 0)};
  for (const wall of walls) rooms[wall.id] = wall;
  const a = [5, 9], b = [5, 51];
  const path = flatLinks(rooms, {Z: [link("A", a, b)], A: []}, project).get("Z/A");
  assert.deepEqual(path[0], a);
  assert.deepEqual(path.at(-1), b);
  for (let i = 1; i < path.length; i++) {
    const [y, x] = path[i - 1], [v, u] = path[i];
    for (const wall of walls) {
      assert.ok(Math.max(x, u) < wall.x || Math.min(x, u) > wall.x + wall.width ||
        Math.max(y, v) < wall.y || Math.min(y, v) > wall.y + wall.height, wall.id);
    }
  }
});

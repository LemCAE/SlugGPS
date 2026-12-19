import test from "node:test";
import assert from "node:assert/strict";

globalThis.matchMedia = () => ({matches: false});
const {resolveCreatureSymbol} = await import("../web/src/creatures.js");

test("world spawns and live names resolve to the same symbols", () => {
  for (const [name, key] of [["templar", "ScavengerTemplar"], ["disciple", "ScavengerDisciple"],
    ["Basilisk", "BasiliskLizard"], ["RotBehemoth", "RotLoach"], ["PinkLizard", "Pink"],
    ["skywhale", "SkyWhale"], ["spitterspider", "SpitterSpider"]]) {
    assert.equal(resolveCreatureSymbol({symbols: {[key]: "sprite"}}, name), "sprite", name);
  }
  assert.equal(resolveCreatureSymbol({symbols: {}}, "unknown"), null);
});

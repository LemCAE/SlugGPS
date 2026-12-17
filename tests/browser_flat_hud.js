async (page) => {
  page.setDefaultTimeout(8500);
  const origin = "http://127.0.0.1:18771";
  const evidence = "runtime/evidence";
  const errors = [], passed = [];
  const assert = (value, message) => { if (!value) throw new Error(message); };
  page.on("pageerror", error => errors.push(error.message));
  page.on("response", response => {
    if (response.status() >= 400) errors.push(`${response.status()} ${response.url()}`);
  });
  const settings = async open => {
    const panel = page.locator("#layer-panel");
    if (await panel.evaluate(element => element.open) !== open) await panel.locator(":scope > summary").click();
  };
  const search = async room => {
    if (!await page.locator("#search").isVisible()) await page.locator("#open-browse").click();
    await page.locator("#search").fill(room);
    await page.locator("#results button").filter({hasText: room}).first().click();
    await page.locator(`#map[data-focused-room="${room}"]`).waitFor();
    await page.keyboard.press("Escape");
  };
  const imageState = () => page.locator("#map img.leaflet-image-layer").evaluateAll(images => images.map(image =>
    [image.src, getComputedStyle(image).opacity, getComputedStyle(image.parentElement).zIndex]));
  const routeNote = page.locator("#route-note");

  const stage = await page.request.post(origin + "/__test/stage/industrial-route");
  assert(stage.ok(), "Unable to start industrial route fixture");
  await page.setViewportSize({width: 1280, height: 800});
  await page.goto(origin + "/__test/preferences");
  await page.evaluate(() => {
    localStorage.clear();
    localStorage.setItem("sluggps.room-follow", JSON.stringify("pan"));
  });
  await page.goto(origin);
  await page.waitForFunction(() => document.querySelector("#campaign").value === "downpour-white"
    && document.querySelector("#map-message").hidden && document.querySelectorAll("#map img.leaflet-image-layer").length === 3);
  const overview = await imageState();
  await search("HI_C04");
  await page.locator('.room-vector[data-room="HI_C04"] .vector-edge').waitFor();
  assert(await page.locator(".room-vector .vector-background").count() === 0, "Zoom added a colored background");
  assert(JSON.stringify(overview) === JSON.stringify(await imageState()), "Zoom changed the basemap opacity or stacking");
  await settings(true);
  await page.locator("#spoilers").check();
  await page.locator("#map img.leaflet-image-layer").first().waitFor({state: "hidden"});
  await page.locator('.room-vector[data-room="HI_C04"] .vector-edge').waitFor();
  assert(!await page.locator(".room-vector rect").count(), "Exploration filtering added an opaque room background");
  await page.locator("#spoilers").uncheck();
  await settings(false);
  passed.push("Stable layered basemap across zoom levels");

  await page.locator("#layer").selectOption("flat");
  await page.locator('#map[data-map-layout="flat"] .leaflet-terrain-flat-pane img').waitFor();
  assert(await page.locator("#map img.leaflet-image-layer").count() === 1, "Flat mode retained depth imagery");
  await page.locator("#quick-shelter").click();
  await routeNote.filter({hasText: "前往 HI_S02"}).waitFor({state:"attached"});
  const endpoints = [["HI_C04", "52:40"], ["HI_A21", "20:27"], ["HI_A21", "22:10"], ["HI_S02", "23:19"]];
  const errorInPixels = [];
  for (const [index, [room, id]] of endpoints.entries()) {
    await search(room);
    await page.waitForFunction(() => !document.querySelector("#map").classList.contains("leaflet-zoom-anim"));
    const marker = page.locator(`[data-room="${room}"][data-kind="exit"][data-id="${id}"]`);
    const anchor = room === "HI_S02" ? page.locator(`.room-vector[data-room="${room}"]`) : marker;
    await anchor.waitFor();
    if (room === "HI_S02") assert(!await marker.count(), "The shelter's inside exit still shows a marker");
    if (room === "HI_A21" && index === 2) {
      assert((await marker.getAttribute("title")).startsWith("庇护所入口 · HI_S02"), "Flat layout missed the shelter entrance");
    }
    errorInPixels.push(await anchor.evaluate((element, {index, id}) => {
      const paths = [...document.querySelectorAll(".route-link")];
      if (paths.length !== 2) throw new Error(`Expected two route links, got ${paths.length}`);
      const path = paths[Math.floor(index / 2)];
      const point = path.getPointAtLength(index % 2 ? path.getTotalLength() : 0).matrixTransform(path.getScreenCTM());
      const box = element.getBoundingClientRect();
      const [tileX, tileY] = id.split(":").map(Number);
      const [, , width, height] = element.getAttribute("viewBox")?.split(" ").map(Number) ?? [];
      const x = width ? (tileX + .5) / width : .5;
      const y = height ? 1 - (tileY + .5) / height : .5;
      return Math.hypot(point.x - box.x - box.width * x, point.y - box.y - box.height * y);
    }, {index, id}));
  }
  assert(errorInPixels.every(distance => distance <= 2), `Route endpoint offset ${errorInPixels}`);
  const sharedCurves = await page.evaluate(() => {
    const shape = path => Array.from({length: 9}, (_, index) => {
      const point = path.getPointAtLength(path.getTotalLength() * index / 8);
      return [point.x, point.y];
    });
    const basemap = [...document.querySelectorAll(".connection-link")].map(shape);
    const same = (a, b) => a.every(([x, y], index) => Math.hypot(x - b[index][0], y - b[index][1]) <= 1);
    return [...document.querySelectorAll(".route-link")].every(path => {
      const route = shape(path);
      return basemap.some(line => same(route, line) || same(route, [...line].reverse()));
    });
  });
  assert(sharedCurves, "Dashed connections and highlighted navigation diverge");
  await settings(true);
  const traces = page.locator("#show-room-traces");
  assert(!await traces.isChecked(), "Room pipe traces should be hidden by default");
  await traces.check();
  assert(await page.locator(".route-link").count() === 2, "Room pipe traces changed the active route");
  await traces.uncheck();
  await page.locator("#show-connections").uncheck();
  assert(!await page.locator(".connection-link").count() && await page.locator(".route-link").count() === 2,
    "Turning off reference connections changed the active route");
  await page.locator("#show-connections").check();
  await settings(false);
  await search("HI_A21");
  for (let step = 0; step < 3; step += 1) {
    await page.locator("#zoom-out").click();
    await page.waitForFunction(() => !document.querySelector("#map").classList.contains("leaflet-zoom-anim"));
  }
  await page.screenshot({path: evidence + "/flat-industrial-route.png", animations: "disabled"});
  passed.push("Flat Industrial Complex route endpoints align with four exit tiles, including the shelter entrance");

  await page.locator("#open-live").click();
  await page.locator('[data-dock="live"]').click();
  await page.locator("#hud-live summary").getByText("HI_C04").waitFor();
  assert(await page.locator("#sidebar #panel-live").count() === 0, "Position panel duplicated");
  await page.locator("#hud-live summary").click();
  await page.locator("#hud-live #coords").waitFor();
  await page.keyboard.press("Escape");
  await settings(true);
  await page.locator("#dock-browse").check();
  await settings(false);
  await page.locator("#hud-browse summary").click();
  await page.locator("#hud-browse #campaign").waitFor();
  await page.locator('#hud-browse [data-dock="browse"]').click();
  assert(await page.locator("#sidebar #panel-browse").count() === 1, "Browse panel did not restore");
  await page.locator("#view-tools > summary").click();
  await page.locator("#toggle-sidebar").click();
  assert(!await page.locator("#hud-navigate").isVisible(), "Closing the sidebar enabled the navigation HUD");
  await settings(true);
  await page.locator("#dock-navigate").check();
  await settings(false);
  await page.locator("#hud-navigate > summary").getByText("庇护所").waitFor();
  await page.locator("#hud-navigate > summary").click();
  await routeNote.filter({hasText: "前往 HI_S02"}).waitFor({state:"attached"});
  await page.keyboard.press("Escape");
  await page.screenshot({path: evidence + "/flat-map-hud.png", animations: "disabled"});
  await page.reload();
  await page.waitForFunction(() => document.body.dataset.sidebar === "hidden" && document.querySelector("#layer").value === "flat");
  await page.locator("#view-tools > summary").click();
  await page.locator("#toggle-sidebar").click();
  passed.push("Individual and global HUD collapse, same live data, preferences restored");

  if (!await page.locator("#campaign").isVisible()) await page.locator("#open-browse").click();
  await page.locator("#campaign").selectOption("white");
  await page.locator('#region option[value="SU"]').waitFor({state: "attached"});
  await page.locator("#region").selectOption("SU");
  await page.waitForFunction(() => document.querySelector("#region-code").textContent === "SU"
    && document.querySelector("#map-message").hidden && document.querySelector("#map img.leaflet-image-layer"));
  await search("SU_A12");
  const dead = page.locator('[data-room="SU_A12"][data-kind="dead"]').first();
  const exit = page.locator('[data-room="SU_A12"][data-kind="exit"]').first();
  await dead.waitFor();
  await exit.waitFor();
  await settings(true);
  await page.locator("#show-dead").uncheck();
  await dead.waitFor({state: "hidden"});
  await exit.waitFor();
  await page.locator("#show-exits").uncheck();
  await exit.waitFor({state: "hidden"});
  await page.locator("#show-dead").check();
  await dead.waitFor();
  assert(!await exit.count(), "Exit toggle affected a different pipe category");
  await page.locator("#show-exits").check();
  await settings(false);
  await page.setViewportSize({width: 390, height: 844});
  await page.keyboard.press("Escape");
  await page.locator("#hud-live summary").waitFor();
  assert(await page.evaluate(() => document.body.scrollWidth <= document.documentElement.clientWidth), "Portrait overflow");
  await page.screenshot({path: evidence + "/flat-map-hud-phone.png", animations: "disabled"});
  passed.push("Pipe categories switch independently and HUD fits phone portrait");

  assert(!errors.length, JSON.stringify(errors));
  return {passed, routeEndpointErrorCssPixels: errorInPixels};
}

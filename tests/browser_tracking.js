async (page) => {
  const origin = "http://127.0.0.1:18783";
  const assert = (condition, message) => { if (!condition) throw Error(message); };
  page.setDefaultTimeout(9000);
  await page.goto("about:blank");
  const errors = [], sockets = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("websocket", socket => sockets.push(socket.url()));
  const stage = async name => assert((await page.request.post(`${origin}/__test/stage/${name}`)).ok(), `Fixture stage ${name}`);
  const text = (id, value) => page.locator(`#${id}`).filter({hasText: value}).waitFor();
  const settings = async open => {
    const panel = page.locator("#layer-panel");
    if (await panel.evaluate(element => element.open) !== open) await panel.locator(":scope > summary").click();
  };
  const centered = () => page.evaluate(async () => {
    const distances = [];
    for (let frame = 0; frame < 12; frame += 1) {
      await new Promise(requestAnimationFrame);
      const map = document.querySelector("#map").getBoundingClientRect();
      const marker = document.querySelector(".slug-marker:not(.remote)")?.getBoundingClientRect();
      if (!marker) throw Error("The tracked marker disappeared");
      distances.push(Math.hypot(marker.left + marker.width / 2 - map.left - map.width / 2,
        marker.top + marker.height / 2 - map.top - map.height / 2));
    }
    return Math.max(...distances);
  });

  await stage("detail");
  await page.setViewportSize({width: 1280, height: 800});
  await page.goto(origin + "/__test/preferences");
  await page.evaluate(() => localStorage.clear());
  await page.goto(origin);
  await text("room", "SU_A20");
  await page.locator(".slug-marker").waitFor();
  await page.locator("#focus-room").click();
  const walking = await centered();
  assert(walking <= 2, `Moving follow left center by ${walking} px`);
  const trail = page.locator(".player-trail");
  await trail.waitFor();
  const trailPath = await trail.elementHandle();

  await stage("shortcut-moving");
  await text("precision", "管道格定位");
  await page.locator(".slug-marker.in-pipe").waitFor();
  const tile = await page.locator("#coords").textContent();
  await page.waitForFunction(previous => document.querySelector("#coords").textContent !== previous, tile);
  const pipe = await centered();
  assert(pipe <= 2, `Pipe follow left center by ${pipe} px`);
  await stage("shortcut-waiting");
  await text("precision", "最后确认位置");
  await text("room", "SU_A20");
  assert(await centered() <= 2, "The held shortcut marker moved or disappeared");
  assert(await trailPath.evaluate(path => path.isConnected), "Travel trail disappeared while waiting inside the pipe");
  await stage("shortcut-emerged");
  await text("precision", "精确定位");
  await text("room", "SU_A35");
  const emerged = await centered();
  assert(emerged <= 2, `Follow lost center after emergence by ${emerged} px`);
  assert(await trailPath.evaluate(path => path.isConnected), "Travel trail disappeared while entering the destination room");

  await settings(true);
  await page.locator("#refresh-rate").selectOption("2");
  await page.waitForFunction(() => localStorage.getItem("sluggps.refresh-rate") === '"2"');
  assert(sockets.some(url => new URL(url).searchParams.get("hz") === "2"), "Refresh preference did not change the WebSocket rate");
  await settings(false);

  const terrainRequests = /\/layers\/(?:\d+\.png|flat\.svg)\?/;
  const legacyTerrain = async route => {
    const url = new URL(route.request().url());
    url.searchParams.delete("palette");
    const response = await route.fetch({url: url.href});
    const headers = response.headers();
    delete headers["x-sluggps-wall-palette"];
    await route.fulfill({response, headers});
  };
  await page.route(terrainRequests, legacyTerrain);
  const layer = page.locator(".leaflet-terrain-0-pane img");
  const sampleWall = async (image, point) => {
    const bitmap = await createImageBitmap(await (await fetch(image.src)).blob());
    const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
    const context = canvas.getContext("2d", {willReadFrequently: true});
    context.drawImage(bitmap, 0, 0);
    if (point) return [...context.getImageData(...point, 1, 1).data];
    const data = context.getImageData(0, 0, canvas.width, canvas.height).data;
    for (let i = 0; i < data.length; i += 4) {
      if (data[i] === 83 && data[i + 1] === 112 && data[i + 2] === 107 && data[i + 3] === 255)
        return [(i / 4) % canvas.width, Math.floor(i / 4 / canvas.width)];
    }
    throw Error("Could not find a light wall pixel on the installed map");
  };
  const point = await layer.evaluate(sampleWall, null);
  const lightLayer = await layer.getAttribute("src");
  await settings(true);
  await page.locator("#wall-palette").selectOption("dark-walls");
  await page.waitForFunction(previous => {
    const image = document.querySelector(".leaflet-terrain-0-pane img");
    return image && image.src !== previous;
  }, lightLayer);
  assert((await layer.evaluate(sampleWall, point)).join() === "38,67,63,255", "Legacy server left the installed wall light");
  await page.locator("#spoilers").check();
  assert(await page.locator("#wall-palette").isDisabled(), "Palette appeared available while exploration filtering hid the terrain");
  await page.locator("#spoilers").uncheck();
  await settings(false);

  await page.locator("#layer").selectOption("flat");
  const terrain = page.locator(".leaflet-terrain-flat-pane img");
  await terrain.waitFor();
  const imageBody = () => terrain.evaluate(async image => (await fetch(image.src)).text());
  assert((await imageBody()).includes('fill="#233833" d='), "Legacy server left the flat wall light");
  await page.unroute(terrainRequests, legacyTerrain);

  await page.locator("#toggle-sidebar").click();
  await page.locator("#sidebar").waitFor({state:"hidden"});
  assert(!await page.locator("#map-hud").isVisible(), "Closing the sidebar enabled HUD panels");
  await settings(true);
  for (const panel of ["live", "browse", "navigate"]) await page.locator(`#dock-${panel}`).check();
  await settings(false);
  await page.setViewportSize({width: 390, height: 844});
  const panelTops = await page.locator("#map-hud summary").evaluateAll(items => items.map(item => item.getBoundingClientRect().top));
  const title = await page.locator(".place").boundingBox();
  assert(new Set(panelTops).size === 1 && panelTops[0] < title.y, "HUD panels do not fit in one top row");
  await page.screenshot({path: "runtime/evidence/tracking-top-hud.png", animations: "disabled"});
  await page.reload();
  await page.locator("#map-hud").waitFor();
  assert(await page.locator("#refresh-rate").inputValue() === "2", "Refresh preference was lost");
  assert(await page.locator("#wall-palette").inputValue() === "dark-walls", "Terrain palette preference was lost");
  assert(!errors.length, JSON.stringify(errors));
  return {centerErrorPixels: {walking, pipe, emerged}, rate: 2, hud: "top row", palette: "dark walls"};
}

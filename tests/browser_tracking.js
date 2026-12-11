async (page) => {
  const origin = "http://127.0.0.1:18783";
  const assert = (condition, message) => { if (!condition) throw Error(message); };
  page.setDefaultTimeout(9000);
  await page.goto("about:blank");
  const errors = [], sockets = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("websocket", socket => sockets.push(socket.url()));
  const stage = async name => assert((await page.request.post(`${origin}/__test/stage/${name}`)).ok(), `Fixture stage ${name}`);
  const text = (id, value) => page.locator(`#${id}`).filter({hasText: value}).waitFor({state:"attached"});
  const settings = async open => {
    const panel = page.locator("#layer-panel");
    if (await panel.evaluate(element => element.open) !== open) await panel.locator(":scope > summary").click();
  };
  const record = duration => page.evaluate(duration => {
    window.cameraTrace = new Promise((resolve, reject) => {
      const trace = [];
      const start = performance.now();
      const frame = now => {
        const map = document.querySelector("#map").getBoundingClientRect();
        const marker = document.querySelector(".slug-marker:not(.remote)")?.getBoundingClientRect();
        const image = document.querySelector(".leaflet-terrain-0-pane img")?.getBoundingClientRect();
        if (!marker || !image) return reject(Error("Tracking lost the marker or the basemap"));
        trace.push({camera: [image.left, image.top], player: [marker.left, marker.top],
          offset: [marker.left + marker.width / 2 - map.left - map.width / 2,
            marker.top + marker.height / 2 - map.top - map.height / 2], width: map.width});
        if (now - start < duration) requestAnimationFrame(frame);
        else resolve(trace);
      };
      requestAnimationFrame(frame);
    });
  }, duration);
  const samples = () => page.evaluate(() => window.cameraTrace);
  const distance = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  const cameraShift = trace => Math.max(...trace.map(frame => distance(trace[0].camera, frame.camera)));
  const settled = () => page.waitForFunction(() => !document.querySelector("#map").classList.contains("leaflet-pan-anim"));

  await stage("follow-idle");
  await page.setViewportSize({width: 1280, height: 800});
  await page.goto(origin + "/__test/preferences");
  await page.evaluate(() => {
    localStorage.clear();
    localStorage.setItem("sluggps.room-follow", JSON.stringify("pan"));
  });
  await page.goto(origin);
  await text("room", "SU_A20");
  await page.locator(".slug-marker").waitFor();
  await page.locator(".leaflet-terrain-0-pane img").waitFor();
  await page.locator("#focus-room").click();
  await page.locator("#locate").click();
  await record(100);
  assert((await samples()).every(frame => distance(frame.offset, [0, 0]) <= 2), "Locate did not recenter the map");
  await record(650);
  await stage("follow-small");
  const walking = await samples();
  const walkingShift = cameraShift(walking);
  assert(walking.some(frame => distance(walking[0].player, frame.player) >= 10), "The small fixture did not move the marker");
  assert(walkingShift <= 1, `Small movement shook the map by ${walkingShift} px`);
  await record(900);
  await stage("follow-edge");
  const boundary = await samples();
  const panDistance = cameraShift(boundary);
  const panSteps = boundary.slice(1).map((frame, index) => distance(boundary[index].camera, frame.camera));
  assert(panDistance >= 40 && panSteps.filter(step => step > 1).length >= 5 && Math.max(...panSteps) < panDistance * .65,
    `Edge following did not ease the ${panDistance}px pan over multiple frames`);
  assert(Math.abs(boundary.at(-1).offset[0]) <= boundary.at(-1).width * .22 + 2, "Following left the player near the edge");
  const trail = page.locator(".player-trail");
  await trail.waitFor({state: "attached"});
  const trailPath = await trail.elementHandle();

  await stage("shortcut-moving");
  await text("precision", "管道格定位");
  await page.locator(".slug-marker.in-pipe").waitFor();
  const tile = await page.locator("#coords").textContent();
  await page.waitForFunction(previous => document.querySelector("#coords").textContent !== previous, tile);
  await stage("shortcut-waiting");
  await text("precision", "最后确认位置");
  await text("room", "SU_A20");
  await settled();
  await record(480);
  await stage("shortcut-no-flag");
  const waiting = await samples();
  assert(cameraShift(waiting) <= 1 && waiting.every(frame => distance(waiting[0].player, frame.player) <= 1),
    "The marker or map moved when the pending room stopped reporting a pipe flag");
  await text("room", "SU_A20");
  await text("precision", "最后确认位置");
  assert(await trailPath.evaluate(path => path.isConnected), "Travel trail disappeared while waiting inside the pipe");
  await settings(true);
  await page.locator("#room-follow").selectOption("fit");
  await settings(false);
  await stage("shortcut-arrival");
  await text("room", "SU_A35");
  await text("precision", "管道格定位");
  assert(await page.locator("#map").getAttribute("data-focused-room") === "SU_A20", "Entering the destination pipe refit the camera too soon");
  await stage("shortcut-emerged");
  await text("precision", "精确定位");
  await text("room", "SU_A35");
  await page.locator('#map[data-focused-room="SU_A35"]').waitFor();
  await page.locator(".slug-marker:not(.room-only)").waitFor();
  assert(await trailPath.evaluate(path => path.isConnected), "Travel trail disappeared while entering the destination room");

  await stage("hibernate");
  await text("game-status", "雨眠存档");
  await text("precision", "最后确认位置");
  await text("room", "SU_A35");
  await page.locator(".slug-marker.room-only").waitFor();
  assert(await trailPath.evaluate(path => path.isConnected), "Hibernation cleared the trail");
  await page.reload();
  await text("room", "SU_A35");
  await text("precision", "最后确认位置");
  await page.locator(".slug-marker.room-only").waitFor();
  await stage("save-menu");
  await text("game-status", "主菜单");
  await text("precision", "最后确认位置");
  await text("room", "SU_A35");
  await page.locator(".slug-marker.room-only").waitFor();
  await stage("shortcut-emerged");
  await text("precision", "精确定位");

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

  await page.locator("#open-live").click();
  await page.locator("#view-tools > summary").click();
  await page.locator("#toggle-sidebar").click();
  await page.locator("#sidebar").waitFor({state:"hidden"});
  assert(!await page.locator("#map-hud").isVisible(), "Closing the sidebar enabled HUD panels");
  await settings(true);
  for (const panel of ["live", "browse", "navigate"]) await page.locator(`#dock-${panel}`).check();
  await settings(false);
  for (const [width, height] of [[1280, 800], [844, 390], [390, 844], [320, 720]]) {
    await page.setViewportSize({width, height});
    const rectangles = await page.locator("#map-hud > details > summary, .place, .map-controls").evaluateAll(items => items.map(item => {
      const {left, right, top, bottom} = item.getBoundingClientRect();
      return {left, right, top, bottom};
    }));
    const overlap = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
    assert(rectangles.every((rect, index) => rect.left >= 0 && rect.right <= width &&
      rect.top >= 0 && rect.bottom <= height && rect.right > rect.left &&
      rectangles.slice(index + 1).every(other => !overlap(rect, other))),
      `HUD items overlap or overflow at ${width}×${height}`);
  }
  await page.setViewportSize({width: 390, height: 844});
  await page.screenshot({path: "runtime/evidence/tracking-top-hud.png", animations: "disabled"});
  await page.reload();
  await page.locator("#map-hud").waitFor();
  assert(await page.locator("#refresh-rate").inputValue() === "2", "Refresh preference was lost");
  assert(await page.locator("#wall-palette").inputValue() === "dark-walls", "Terrain palette preference was lost");
  assert(!errors.length, JSON.stringify(errors));
  return {cameraDisplacementPixels: {walking: walkingShift, atEdge: panDistance, waiting: cameraShift(waiting)},
    cameraFrames: panSteps.filter(step => step > 1).length, rate: 2, hud: "no overlap", palette: "dark walls"};
}

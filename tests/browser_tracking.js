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
  await stage("shortcut-emerged");
  await text("precision", "精确定位");
  await text("room", "SU_A35");
  const emerged = await centered();
  assert(emerged <= 2, `Follow lost center after emergence by ${emerged} px`);

  await settings(true);
  await page.locator("#refresh-rate").selectOption("2");
  await page.waitForFunction(() => localStorage.getItem("sluggps.refresh-rate") === '"2"');
  assert(sockets.some(url => new URL(url).searchParams.get("hz") === "2"), "Refresh preference did not change the WebSocket rate");
  await settings(false);

  await page.locator("#layer").selectOption("flat");
  const terrain = page.locator(".leaflet-terrain-flat-pane img");
  await terrain.waitFor();
  const imageBody = () => terrain.evaluate(async image => (await fetch(image.src)).text());
  assert((await imageBody()).includes('<path fill="#53706b"'), "Default flat terrain is missing the light wall color");
  const light = await terrain.getAttribute("src");
  await settings(true);
  await page.locator("#wall-palette").selectOption("dark-walls");
  await page.waitForFunction(previous => {
    const image = document.querySelector(".leaflet-terrain-flat-pane img");
    return image && image.src !== previous;
  }, light);
  assert((await imageBody()).includes('<path fill="#233833"'), "The dark wall palette did not change the actual flat terrain");
  await settings(false);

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

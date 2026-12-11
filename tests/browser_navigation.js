async (page) => {
  const origin = "http://127.0.0.1:18803";
  const assert = (condition, message) => { if (!condition) throw Error(message); };
  const stage = async name => assert((await page.request.post(`${origin}/__test/stage/${name}`)).ok(), `Stage ${name}`);
  const state = async () => (await page.request.get(`${origin}/api/state`)).json();
  const route = page.locator("#route-note");
  const hint = page.locator("#route-edge");
  const errors = [];
  page.setDefaultTimeout(10000);
  page.on("pageerror", error => errors.push(error.message));

  await stage("industrial-route");
  await page.setViewportSize({width:1280, height:800});
  await page.goto(origin);
  await page.locator('#map[data-focused-room="HI_C04"]').waitFor();
  const room = page.locator('.room-vector[data-room="HI_C04"]');
  await room.waitFor();
  const map = await page.locator("#map").boundingBox();
  const bounds = await room.boundingBox();
  assert(bounds.x >= map.x && bounds.y >= map.y && bounds.x + bounds.width <= map.x + map.width &&
    bounds.y + bounds.height <= map.y + map.height, "Default following clipped the room");
  await page.setViewportSize({width:390, height:844});
  await page.waitForFunction(() => {
    const map = document.querySelector("#map").getBoundingClientRect();
    const room = document.querySelector('.room-vector[data-room="HI_C04"]')?.getBoundingClientRect();
    return room && room.left >= map.left && room.right <= map.right && room.top >= map.top && room.bottom <= map.bottom;
  });
  await page.setViewportSize({width:1280, height:800});

  await page.locator("#quick-shelter").click();
  await route.filter({hasText:"前往 HI_S02"}).waitFor({state:"attached"});
  await hint.waitFor({state:"hidden"});
  await page.locator("#follow").click();
  for (let step = 0; step < 4 && !await hint.isVisible(); step += 1) {
    const width = await page.locator(".leaflet-image-layer").first().evaluate(image => image.getBoundingClientRect().width);
    await page.locator("#zoom-in").click();
    await page.waitForFunction(previous => document.querySelector(".leaflet-image-layer").getBoundingClientRect().width > previous + 1, width);
    await page.waitForFunction(() => !document.querySelector("#map").classList.contains("leaflet-zoom-anim"));
  }
  if (!await hint.isVisible()) {
    const viewport = await page.locator("#map").boundingBox();
    for (let step = 0; step < 2 && !await hint.isVisible(); step += 1) {
      const y = viewport.y + viewport.height * .62;
      await page.mouse.move(viewport.x + 140, y);
      await page.mouse.down();
      await page.mouse.move(viewport.x + viewport.width - 150, y, {steps:10});
      await page.mouse.up();
    }
  }
  await hint.waitFor();
  assert((await hint.textContent()).includes("管口 HI_A21"), "The hint named the wrong pipe");
  const hintBox = await hint.boundingBox();
  const controls = await page.locator(".map-controls").boundingBox();
  assert(hintBox.x + hintBox.width <= controls.x, "The edge hint overlaps the map tools");
  await page.screenshot({path:"runtime/evidence/navigation-offscreen-exit.png", animations:"disabled"});
  await hint.click();
  await hint.waitFor({state:"hidden"});
  const portal = await page.locator(".route-next-exit").boundingBox();
  assert(portal && portal.x > map.x && portal.x < map.x + map.width, "Opening the edge hint did not show the exit");

  await page.locator("#follow").click();
  await stage("hibernate");
  await route.filter({hasText:"雨眠中"}).waitFor({state:"attached"});
  const sleeping = await state();
  await page.locator("#open-navigate").click();
  await page.locator("#clear-route").click();
  await page.keyboard.press("Escape");
  await page.locator("#quick-shelter").click();
  await route.filter({hasText:"前往 HI_S02"}).waitFor({state:"attached"});
  await page.reload();
  await route.filter({hasText:"雨眠中"}).waitFor({state:"attached"});
  await stage("industrial-wake");
  await route.filter({hasText:"前往 HI_S02", hasNotText:"雨眠中"}).waitFor({state:"attached"});
  const awake = await state();
  assert(sleeping.telemetry.session_id !== awake.telemetry.session_id, "Wake test needs a new game session");
  assert((await page.locator("#clear-route").getAttribute("hidden")) === null, "Destination was cleared when the new cycle began");
  assert(!errors.length, JSON.stringify(errors));
  return {roomFit:true, offscreenExit:"HI_A21", hibernationRoute:"HI_S02", nextCycle:true};
}

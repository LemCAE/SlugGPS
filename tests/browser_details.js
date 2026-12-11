async (page) => {
  const origin = "http://127.0.0.1:18770";
  const folder = "runtime/evidence";
  const context = page.context();
  const errors = [], outside = [], passed = [];
  const assert = (value, message) => { if (!value) throw new Error(message); };
  page.on("pageerror", error => errors.push(error.message));
  page.on("console", event => { if (event.type() === "error") errors.push(event.text()); });
  page.on("request", request => {
    if (!request.url().startsWith(origin) && !request.url().startsWith("blob:")) outside.push(request.url());
  });
  page.on("response", response => { if (response.status() >= 400) errors.push(response.status() + " " + response.url()); });
  const stage = async (name) => {
    const response = await context.request.post(origin + "/__test/stage/" + name);
    assert(response.ok(), "Synthetic UDP phase unavailable: " + name);
  };
  const text = async (id, expected) => {
    try {
      await page.waitForFunction(([id, expected]) =>
        document.getElementById(id)?.textContent.includes(expected), [id, expected], {polling: 50, timeout: 7500});
    } catch (error) {
      throw new Error(`#${id} should contain ${expected}, got ${await page.locator("#" + id).textContent()}`, {cause: error});
    }
  };
  const level = async value => {
    try {
      await page.locator(`#map[data-detail-level="${value}"]`).waitFor({timeout: 8000});
    } catch (error) {
      const current = await page.locator("#map").getAttribute("data-detail-level");
      throw new Error(`Expected ${value}, got ${current} after ${passed.join(" / ")}`, {cause: error});
    }
  };
  const geometry = room => page.locator(`.room-vector[data-room="${room}"]`);
  const node = (room, kind, id) => page.locator(`.map-symbol[data-room="${room}"][data-kind="${kind}"]` +
    (id == null ? "" : `[data-id="${id}"]`)).first();
  const showLayerPanel = async open => {
    const panel = page.locator("#layer-panel");
    if (await panel.evaluate(element => element.open) !== open) await panel.locator(":scope > summary").click();
  };
  const searchRoom = async name => {
    if (!await page.locator("#search").isVisible()) await page.locator("#open-browse").click();
    await page.locator("#search").fill(name);
    await page.locator("#results button").filter({hasText: name}).first().click();
    await geometry(name).waitFor();
    await page.keyboard.press("Escape");
  };
  const atlasWidth = () => page.locator(".leaflet-image-layer").first().evaluate(image => image.width);
  const prep = async () => {
    await page.setViewportSize({width: 1280, height: 800});
    await page.bringToFront();
    await page.goto(origin + "/__test/preferences");
    await page.evaluate(() => {
      localStorage.clear();
      localStorage.setItem("sluggps.room-follow", JSON.stringify("pan"));
    });
    await page.goto(origin);
    await page.waitForFunction(() =>
      [...document.querySelectorAll(".leaflet-image-layer")].filter(image => image.naturalWidth).length === 3);
  };

  await stage("detail");
  await prep();
  await text("room", "SU_A20");
  await level("overview");
  assert(await page.locator(".room-vector").count() === 0, "Overview drew detailed geometry");
  await page.waitForFunction(() => document.querySelector("[data-symbol='gate'] img").naturalWidth > 0);
  await page.screenshot({path: folder + "/phase2-su-overview.png", animations:"disabled"});
  const sizes = [await atlasWidth()];
  for (let i = 0; i < 12; i++) {
    const position = await page.locator(".slug-marker").first().boundingBox();
    await page.mouse.move(position.x + 6, position.y + 6);
    await page.mouse.wheel(0, -110);
    await page.waitForFunction(previous => document.querySelector(".leaflet-image-layer")?.width > previous,
      sizes.at(-1), {polling: 50, timeout: 3000});
    sizes.push(await atlasWidth());
    if (await page.locator("#map").getAttribute("data-detail-level") === "detail") break;
  }
  await level("detail");
  await geometry("SU_A20").waitFor();
  assert(sizes.at(-1) > sizes[0] * 4 && new Set(sizes).size >= 4, "Continuous wheel zoom did not traverse map scales: " + sizes);
  assert(await geometry("SU_A20").locator(".vector-edge").getAttribute("d").then(d => d.length > 100), "Missing native detail paths");
  const pointer = await page.locator(".slug-marker").first().boundingBox();
  assert(!await page.locator("#map").getAttribute("data-focused-room"), "Wheel unexpectedly set explicit room focus");
  await page.mouse.dblclick(pointer.x + 6, pointer.y + 6);
  await page.locator('#map[data-focused-room="SU_A20"]').waitFor();
  await page.locator("#focus-room").click();
  await geometry("SU_A20").waitFor();
  await node("SU_A20", "normal", "41:20").waitFor();
  const crop = await node("SU_A20", "normal", "41:20").locator("img").evaluate(image => image.naturalWidth);
  assert(crop > 5 && crop < 30, "Expected cropped native shortcut symbol");
  await text("detail-indicator", "房间细节");
  passed.push("区域总览到房间的连续滚轮缩放、当前房间聚焦和原生矢量地形");

  await showLayerPanel(true);
  await page.locator("#show-creatures").uncheck();
  await node("SU_A20", "spawn", "6").waitFor({state: "hidden"});
  await showLayerPanel(false);
  await page.screenshot({path: folder + "/phase2-su-room.png", animations:"disabled"});
  await node("SU_A20", "normal", "41:20").click();
  await page.locator(".leaflet-popup").getByText("目标 SU_A20 · 地形格 (49, 14)").waitFor();
  await page.locator(".leaflet-popup").getByRole("button", {name:"查看另一端"}).click();
  await page.locator(".endpoint-highlight").waitFor();
  await node("SU_A20", "exit", "3:2").click();
  await page.locator(".leaflet-popup").getByRole("button", {name:"前往 SU_A35"}).click();
  await page.locator('#map[data-focused-room="SU_A35"]').waitFor();
  await page.locator(".endpoint-highlight").waitFor();
  await geometry("SU_A35").waitFor();
  passed.push("普通管道两端、跨房间目标和另一端高亮");

  await searchRoom("SU_A20");
  await showLayerPanel(true);
  await page.locator("#show-creatures").check();
  await page.locator("#creature-group").selectOption("aquatic");
  await node("SU_A20", "spawn", "6").waitFor({state: "hidden"});
  await page.locator("#creature-group").selectOption("all");
  await showLayerPanel(false);
  await node("SU_A20", "spawn", "6").click();
  await page.locator(".spawn-lineage summary").first().click();
  assert((await page.locator(".spawn-popup").textContent()).includes("粉蜥蜴"), "White lineage missing");
  await page.screenshot({path: folder + "/phase2-su-spawns.png", animations:"disabled"});
  await page.locator("#open-browse").click();
  await page.locator("#campaign").selectOption("yellow");
  await searchRoom("SU_A20");
  await node("SU_A20", "spawn", "6").click();
  await page.locator(".spawn-popup").filter({hasText:"Small Centipede × 2"}).waitFor();
  passed.push("剧情切换、Lineage、静态生成计数及类别筛选");

  await page.locator("#open-browse").click();
  await page.locator("#campaign").selectOption("white");
  await searchRoom("GATE_SU_HI");
  await node("GATE_SU_HI", "gate_crossing", "45:9").click();
  await page.locator(".leaflet-popup").getByRole("button", {name:"前往 GATE_SU_HI · HI"}).click();
  await text("region-code", "HI");
  await page.locator(".endpoint-highlight").waitFor();
  await page.locator("#fit").click();
  await level("overview");
  await page.locator('.symbol-poi[title="庇护所入口 · HI_S03"]').waitFor();
  assert(!await page.locator('.symbol-poi[title="HI_S03"]').count(), "Overview marked the inside of the shelter");
  await searchRoom("HI_B04");
  const shelter = node("HI_B04", "exit", "8:5");
  assert((await shelter.getAttribute("title")).startsWith("庇护所入口 · HI_S03"), "Shelter icon did not replace the pipe entrance");
  assert(await shelter.locator("img").getAttribute("src") === await page.locator('[data-symbol="shelter"] img').getAttribute("src"),
    "The pipe entrance showed a different icon from the shelter legend");
  assert(!await page.locator('.symbol-poi[title="庇护所入口 · HI_S03"]').count(), "Detailed entrance retained a duplicate overview icon");
  await shelter.click();
  await page.locator(".leaflet-popup").getByRole("button", {name:"前往 HI_S03"}).waitFor();
  await page.screenshot({path: folder + "/phase2-hi-room.png", animations:"disabled"});
  await page.locator(".leaflet-popup").getByRole("button", {name:"前往 HI_S03"}).click();
  await geometry("HI_S03").waitFor();
  assert(!await node("HI_S03", "exit").count(), "The save marker remained inside HI_S03");
  await showLayerPanel(true);
  await page.locator("#poi").uncheck();
  await node("HI_S03", "exit").waitFor();
  await page.locator("#poi").check();
  await node("HI_S03", "exit").waitFor({state: "hidden"});
  await showLayerPanel(false);
  passed.push("跨区域业力门、工业区房间校验和庇护所入口");

  await page.locator("#locate").click();
  await text("region-code", "SU");
  await page.locator("#focus-room").click();
  await geometry("SU_A20").waitFor();
  const zoomed = await atlasWidth();
  await stage("detail-neighbor");
  await text("room", "SU_A35");
  assert(await atlasWidth() === zoomed, "Follow pan changed selected map zoom");
  await showLayerPanel(true);
  await page.locator("#room-follow").selectOption("fit");
  await page.locator("#detail-level").selectOption("overview");
  await level("overview");
  await geometry("SU_A35").waitFor({state:"hidden"});
  await page.locator("#detail-level").selectOption("auto");
  await showLayerPanel(false);
  await stage("detail");
  await text("room", "SU_A20");
  await page.locator('#map[data-focused-room="SU_A20"]').waitFor();
  await geometry("SU_A20").waitFor();
  passed.push("缩放下的 LOD、手动覆盖、换房保持缩放或适配");

  const bounds = await page.locator("#map").boundingBox();
  await page.locator("#open-live").click();
  await page.locator("#view-tools > summary").click();
  await page.locator("#toggle-sidebar").click();
  await page.locator("#sidebar").waitFor({state:"hidden"});
  assert((await page.locator("#map").boundingBox()).width === bounds.width, "Drawer resized the map");
  await page.locator("#view-tools > summary").click();
  await page.locator("#immersive").click();
  await page.locator(".topbar").waitFor({state:"hidden"});
  await page.keyboard.press("Escape");
  await page.locator(".topbar").waitFor();
  await showLayerPanel(true);
  await page.locator("#show-connections").uncheck();
  await page.locator("#show-geometry").uncheck();
  await geometry("SU_A20").waitFor({state:"hidden"});
  await showLayerPanel(false);
  await page.reload();
  await level("detail");
  await showLayerPanel(true);
  assert(!await page.locator("#show-connections").isChecked() && !await page.locator("#show-geometry").isChecked(),
    "Layer preferences were lost after reload");
  await page.locator("#show-geometry").check();
  await page.locator("#show-connections").check();
  await showLayerPanel(false);
  await geometry("SU_A20").waitFor();
  const mapBox = await geometry("SU_A20").boundingBox();
  const cdp = await context.newCDPSession(page);
  await cdp.send("Emulation.setTouchEmulationEnabled", {enabled: true, maxTouchPoints: 5});
  const touch = (type, points) => cdp.send("Input.dispatchTouchEvent", {
    type, touchPoints: points.map((x, id) => ({x, y: mapBox.y + mapBox.height * .39, id, radiusX: 2, radiusY: 2})),
  });
  const x = Math.round(mapBox.x + mapBox.width * .5);
  const widthBeforePinch = await atlasWidth();
  await touch("touchStart", [x - 43, x + 43]);
  await touch("touchMove", [x - 62, x + 62]);
  await touch("touchMove", [x - 83, x + 83]);
  await touch("touchEnd", []);
  await page.waitForFunction(width => document.querySelector(".leaflet-image-layer").width > width, widthBeforePinch);
  assert(await page.evaluate(() => navigator.maxTouchPoints > 0), "Touch emulation inactive");
  passed.push("侧栏、纯地图、视图偏好持久化和横屏双指缩放");
  await stage("initial");
  assert(errors.length === 0, "Browser errors: " + errors.join(", "));
  assert(outside.length === 0, "External requests: " + outside.join(", "));
  return {passed, zoomWidthsPx: sizes, tablet: await page.evaluate(() => [innerWidth, innerHeight]),
    spriteCropWidth: crop, errors, outside};
}

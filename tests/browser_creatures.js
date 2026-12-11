async (page) => {
  const origin = "http://127.0.0.1:18770";
  const evidence = "runtime/evidence";
  const context = page.context();
  const errors = [], outside = [], passed = [];
  const assert = (value, message) => { if (!value) throw new Error(message); };
  page.on("pageerror", error => errors.push(error.message));
  page.on("console", event => { if (event.type() === "error") errors.push(event.text()); });
  page.on("request", request => {
    if (!request.url().startsWith(origin) && !request.url().startsWith("blob:")) outside.push(request.url());
  });
  page.on("response", response => {
    if (response.status() >= 400) errors.push(`${response.status()} ${response.url()}`);
  });

  const stage = async (name) => {
    const response = await context.request.post(`${origin}/__test/stage/${name}`);
    assert(response.ok(), `Fixture stage failed: ${name}`);
  };
  const text = async (id, expected, timeout = 9000) => {
    try {
      await page.waitForFunction(([id, expected]) =>
        document.getElementById(id)?.textContent.includes(expected), [id, expected], {polling: 50, timeout});
    } catch (error) {
      throw new Error(`#${id} expected ${expected}, got ${await page.locator("#" + id).textContent()}`, {cause: error});
    }
  };
  const settings = async (open) => {
    const panel = page.locator("#layer-panel");
    if (await panel.evaluate(el => el.open) !== open) await panel.locator(":scope > summary").click();
  };
  const creature = (id) => page.locator(`.live-creature-marker[data-creature-id="${id}"]`);

  await page.setViewportSize({width: 1280, height: 800});
  await stage("creatures-legacy");
  await page.goto(origin + "/__test/preferences");
  await page.evaluate(() => {
    localStorage.clear();
    localStorage.setItem("sluggps.room-follow", JSON.stringify("pan"));
  });
  await page.goto(origin);
  await text("room", "SU_A20");
  await page.locator(".slug-marker").waitFor();

  // 1. Default OFF & legacy compatibility
  assert(await page.locator(".live-creature-marker").count() === 0, "Live creatures should default to OFF");
  await text("room-creatures-summary", "已关闭");
  await settings(true);
  assert(!await page.locator("#live-creatures").isChecked(), "Live creatures checkbox should default unchecked");
  await page.locator("#live-creatures").check();
  await text("live-creatures-note", "未发送实时生物数据");
  await text("room-creatures-summary", "不可用");
  await settings(false);
  passed.push("默认关闭与旧版无生物遥测兼容");

  // 2. Region overview badges & room stats panel
  await settings(true);
  await page.locator("#detail-level").selectOption("overview");
  await settings(false);
  await stage("creatures-su");
  await page.locator(".live-room-badge").first().waitFor();
  await text("room-creatures-summary", "SU_A20 生物");
  await page.locator("#open-live").click();
  await page.locator("#room-creatures-toggle").click();
  await page.locator("#room-creatures-list li").first().waitFor();
  await page.screenshot({path: evidence + "/phase3-region-creature-stats.png", animations: "disabled"});
  await page.keyboard.press("Escape");
  passed.push("区域总览生物聚合徽章与当前房间统计面板");

  // 3. Room detail live creatures + marker reuse + continuous motion + trails + velocity arrows
  await settings(true);
  await page.locator("#detail-level").selectOption("auto");
  await settings(false);
  await page.locator("#focus-room").click();
  await page.locator('#map[data-detail-level="detail"]').waitFor();
  await creature("sim-creature-pink-1").waitFor();
  await creature("sim-creature-blue-abs").waitFor();
  await creature("sim-creature-unknown-1").waitFor();
  const flock = creature("swarm:SU_A20|Fly|1|1");
  await flock.locator(".live-swarm-count").filter({hasText:"×4"}).waitFor();
  assert(await page.locator('[data-creature-id^="sim-creature-fly-"]').count() === 0, "Detail view drew individual batflies");
  assert(await creature("sim-creature-unknown-1").locator(".live-creature-fallback").count() === 1,
    "Unknown species should render fallback badge");

  const pinkHandle = await creature("sim-creature-pink-1").elementHandle();
  const initialPos = await creature("sim-creature-pink-1").evaluate(el => el.style.transform);
  await page.waitForFunction(
    ([id, prev]) => document.querySelector(`.live-creature-marker[data-creature-id="${id}"]`)?.style.transform !== prev,
    ["sim-creature-pink-1", initialPos],
  );
  assert(await pinkHandle.evaluate(el => el.isConnected), "Creature marker was recreated instead of reused");

  await settings(true);
  await page.locator("#live-show-trails").check();
  await page.locator("#live-show-names").check();
  await settings(false);
  await page.locator(".live-creature-trail").first().waitFor();
  await page.locator(".live-vel-arrow").first().waitFor();
  await page.screenshot({path: evidence + "/phase3-room-live-creatures.png", animations: "disabled"});
  passed.push("单房间实时生物移动、标记复用、轨迹与速度方向箭头");

  // 4. Realized vs abstract comparison & static vs live layer independence
  assert(await creature("sim-creature-pink-1").locator(".live-creature-face.is-realized").count() === 1,
    "Realized lizard missing realized style");
  assert(await creature("sim-creature-blue-abs").locator(".live-creature-face.is-abstract").count() === 1,
    "Abstract lizard missing abstract style");
  await page.screenshot({path: evidence + "/phase3-realized-vs-abstract.png", animations: "disabled"});

  const staticSpawn = page.locator('.map-symbol[data-room="SU_A20"][data-kind="spawn"]').first();
  await staticSpawn.waitFor();
  await page.screenshot({path: evidence + "/phase3-static-vs-live.png", animations: "disabled"});
  await settings(true);
  await page.locator("#show-creatures").uncheck();
  await staticSpawn.waitFor({state: "hidden"});
  await creature("sim-creature-pink-1").waitFor();
  await page.locator("#show-creatures").check();
  await staticSpawn.waitFor();
  await page.locator("#live-creatures").uncheck();
  await creature("sim-creature-pink-1").waitFor({state: "hidden"});
  await staticSpawn.waitFor();
  await page.locator("#live-creatures").check();
  await creature("sim-creature-pink-1").waitFor();
  await settings(false);
  passed.push("实体化与抽象样式区分，静态生成与实时生物图层完全独立");

  // 5. Abstract <-> Realized transition, death, removal, shortcut pipe
  await stage("creatures-su-abstract");
  await page.waitForFunction(() =>
    document.querySelector('.live-creature-marker[data-creature-id="sim-creature-pink-1"]')?.dataset.realized === "false");
  assert(await creature("sim-creature-pink-1").locator(".live-creature-face.is-abstract").count() === 1,
    "Transition to abstract failed");

  await stage("creatures-su-dead");
  await page.waitForFunction(() =>
    document.querySelector('.live-creature-marker[data-creature-id="sim-creature-pink-1"] .live-dead-mark') !== null);
  await creature("sim-creature-unknown-1").waitFor({state: "hidden"});

  await stage("creatures-su-pipe");
  await page.waitForFunction(() =>
    document.querySelector('.live-creature-marker[data-creature-id="sim-creature-pink-1"] .live-creature-face.is-shortcut') !== null);
  passed.push("抽象/实体化切换、死亡标记、实体消失清理与管道状态");

  // 6. Filtering (current room, species group, dead toggle) & flat layout
  await stage("creatures-su");
  await creature("sim-creature-pink-1").waitFor();
  await settings(true);
  await page.locator("#creature-group").selectOption("lizard");
  await flock.waitFor({state: "hidden"});
  await creature("sim-creature-pink-1").waitFor();
  await page.locator("#creature-group").selectOption("all");
  await flock.waitFor();

  await page.locator("#live-only-current-room").check();
  await creature("sim-creature-pink-1").waitFor();
  await page.locator("#live-only-current-room").uncheck();
  await settings(false);

  await page.locator("#layer").selectOption("flat");
  await page.locator('#map[data-map-layout="flat"] .leaflet-terrain-flat-pane img').waitFor();
  await creature("sim-creature-pink-1").waitFor();
  await page.locator("#layer").selectOption("all");
  await page.locator(".leaflet-terrain-0-pane img").waitFor();
  passed.push("分类过滤、仅当前房间过滤与平铺地图兼容");

  // 7. Tablet touch emulation & creature details popup
  const cdp = await context.newCDPSession(page);
  await cdp.send("Emulation.setTouchEmulationEnabled", {enabled: true, maxTouchPoints: 5});
  await creature("sim-creature-pink-1").click();
  const popup = page.locator(".live-creature-popup");
  await popup.waitFor();
  const popupText = await popup.textContent();
  assert(popupText.includes("PinkLizard") && popupText.includes("sim-creature-pink-1")
    && popupText.includes("SU_A20") && popupText.includes("精确物理位置"),
    `Unexpected creature popup: ${popupText}`);
  await page.locator(".leaflet-popup-close-button").click();
  passed.push("平板触控点击查看实时生物详情");

  // 8. Region switch, disconnect, and reconnect
  await stage("creatures-hi");
  await text("region-code", "HI");
  await text("room", "HI_B04");
  await creature("sim-creature-pink-1").waitFor();
  assert(await page.locator('.live-creature-marker[data-room="SU_A20"]').count() === 0,
    "Old SU creature markers remained after switching to HI");

  await stage("stop");
  await text("connection", "遥测未连接");
  assert(await page.locator(".live-creature-marker").count() === 0, "Creatures remained after disconnect");

  await stage("creatures-su");
  await text("connection", "实时");
  await text("region-code", "SU");
  await page.locator("#focus-room").click();
  await creature("sim-creature-pink-1").waitFor();
  await page.locator(".slug-marker").waitFor();
  passed.push("跨区切换清理、断线隐藏与重连恢复");

  // Restore default checkbox off & check persistence on reload
  await page.reload();
  await page.locator(".slug-marker").waitFor();
  assert(await page.locator("#live-creatures").isChecked(), "Live creatures preference lost after reload");

  assert(!errors.length, "Browser errors: " + errors.join("; "));
  assert(!outside.length, "External requests: " + outside.join("; "));
  return {passed, markerCount: await page.locator(".live-creature-marker").count()};
}

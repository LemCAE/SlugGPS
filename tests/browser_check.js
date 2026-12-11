async (page) => {
  const origin = "http://127.0.0.1:18770";
  const evidence = "runtime/evidence";
  const errors = [];
  const unexpectedRequests = [];
  const receivedFrames = [];
  const passed = [];
  const context = page.context();
  await context.addInitScript(() => {
    const BrowserSocket = window.WebSocket;
    window.WebSocket = class extends BrowserSocket {
      constructor(...args) {
        super(...args);
        window.__checkSocket = this;
      }
    };
  });
  const monitor = (target) => {
    target.on("pageerror", error => errors.push(error.message));
    target.on("console", event => { if (event.type() === "error") errors.push(event.text()); });
    target.on("request", request => {
      if (!request.url().startsWith(origin) && !request.url().startsWith("blob:"))
        unexpectedRequests.push(request.url());
    });
    target.on("requestfailed", request => {
      if (request.failure()?.errorText !== "net::ERR_ABORTED")
        errors.push(request.url() + " " + request.failure()?.errorText);
    });
    target.on("response", response => { if (response.status() >= 400) errors.push(response.status() + " " + response.url()); });
    target.on("websocket", ws => ws.on("framereceived", () => receivedFrames.push(Date.now())));
  };
  const stage = async (value) => {
    const response = await context.request.post(origin + "/__test/stage/" + value);
    if (!response.ok()) throw new Error("Fixture phase failed: " + value);
  };
  const text = async (target, id, value, timeout = 9000) => {
    try {
      await target.waitForFunction(([id, value]) => document.getElementById(id).textContent.includes(value),
        [id, value], {timeout, polling: 50});
    } catch (error) {
      throw new Error(`#${id} expected ${value}, got ${await target.locator("#" + id).textContent()}`, {cause: error});
    }
  };
  const images = (target) => target.waitForFunction(() =>
    [...document.querySelectorAll("img.leaflet-image-layer")].filter(image => image.naturalWidth > 0).length === 3);
  const marker = (target) => target.locator(".slug-marker").first();
  const geometry = async (target) => target.evaluate(() => ({
    viewport: [innerWidth, innerHeight],
    map: [document.querySelector("#map").clientWidth, document.querySelector("#map").clientHeight],
    overflow: document.documentElement.scrollWidth > innerWidth,
  }));
  const assert = (statement, message) => { if (!statement) throw new Error(message); };

  monitor(page);
  await stage("initial");
  await page.setViewportSize({width: 1920, height: 1080});
  await page.goto(origin + "/__test/preferences");
  await page.evaluate(() => {
    localStorage.clear();
    localStorage.setItem("sluggps.room-follow", JSON.stringify("pan"));
  });
  await page.goto(origin);
  await text(page, "room", "SU_A22");
  await text(page, "source", "模拟模式");
  await text(page, "precision", "精确定位");
  await images(page);
  await marker(page).waitFor();
  let before = await marker(page).evaluate(node => node.style.transform);
  await page.waitForFunction((previous) => document.querySelector(".slug-marker")?.style.transform !== previous, before);
  passed.push("实际地图、本地资源、模拟状态与实时标记");

  await page.locator("#open-browse").click();
  await page.locator("#search").fill("SU_A23");
  await page.locator("#results button").filter({hasText: "SU_A23"}).first().waitFor();
  await page.locator("#search").clear();
  await page.keyboard.press("Escape");
  await page.locator("#quick-shelter").click();
  await text(page, "route-note", "SU_S01");
  assert(await page.locator(".leaflet-overlay-pane canvas").count() > 0, "Map vectors missing");
  await page.screenshot({path: evidence + "/desktop-1920x1080.png"});
  passed.push("房间搜索与最近庇护所路线");

  const tablet = await context.newPage();
  monitor(tablet);
  try {
    await tablet.setViewportSize({width: 1280, height: 800});
    await tablet.bringToFront();
    const cdp = await context.newCDPSession(tablet);
    await cdp.send("Emulation.setTouchEmulationEnabled", {enabled: true, maxTouchPoints: 5});
    await tablet.goto(origin);
    await text(tablet, "room", "SU_A22");
    await images(tablet);
    assert(await tablet.evaluate(() => navigator.maxTouchPoints > 0), "Tablet touch emulation missing");
    const wide = await geometry(tablet);
    assert(wide.map[0] >= 900 && wide.map[1] >= 650 && !wide.overflow, "Landscape layout");
    await tablet.screenshot({path: evidence + "/tablet-1280x800.png"});

    const initialWidth = await tablet.locator(".leaflet-image-layer").first().evaluate(image => image.width);
    const touch = (type, points) => cdp.send("Input.dispatchTouchEvent", {
      type, touchPoints: points.map((x, id) => ({x, y: 400, id, radiusX: 2, radiusY: 2})),
    });
    await touch("touchStart", [700, 800]);
    await touch("touchMove", [676, 824]);
    await touch("touchMove", [640, 860]);
    await touch("touchMove", [608, 892]);
    await touch("touchEnd", []);
    await tablet.waitForFunction(width => document.querySelector(".leaflet-image-layer").width > width, initialWidth);
    await tablet.locator("#fit").click();
    const pacing = await tablet.evaluate(() => new Promise(resolve => {
      const times = [];
      const next = (now) => {
        times.push(now);
        if (now - times[0] < 1000) requestAnimationFrame(next);
        else resolve({frames: times.length - 1, elapsedMs: Math.round(now - times[0]), browser: navigator.userAgent});
      };
      requestAnimationFrame(next);
    }));
    await tablet.locator("#layer").selectOption("1");
    await tablet.waitForFunction(() => document.querySelectorAll("img.leaflet-image-layer").length === 1);
    await tablet.locator("#layer").selectOption("all");
    await tablet.locator("#layer-panel > summary").click();
    await tablet.locator("#spoilers").check();
    await tablet.waitForFunction(() => document.querySelectorAll("img.leaflet-image-layer").length === 0);
    await tablet.locator("#spoilers").uncheck();
    await tablet.locator("#layer-panel > summary").click();
    await images(tablet);
    await tablet.locator("#view-tools > summary").click();
    await tablet.locator("#theme").click();
    assert(await tablet.locator("html").getAttribute("data-theme") === "light", "Light palette switch");
    await tablet.locator("#theme").click();
    await tablet.keyboard.press("Escape");
    passed.push("横屏触控与双指缩放、图层、探索筛选、主题");
    await page.bringToFront();

    await stage("room");
    await text(page, "room", "SU_A23");
    await text(tablet, "room", "SU_A23");
    await text(page, "route-note", "2 次换房");
    const map = await page.locator("#map").boundingBox();
    await page.mouse.move(map.x + map.width / 2, map.y + map.height / 2);
    await page.mouse.down();
    await page.mouse.move(map.x + map.width / 2 + 125, map.y + map.height / 2 + 17, {steps: 6});
    await page.mouse.up();
    assert(await page.locator("#follow").getAttribute("aria-pressed") === "false", "Dragging should suspend follow");
    await stage("region");
    await text(page, "room", "HI_B04");
    assert(await page.locator("#region-code").textContent() === "SU", "Manual view should remain after region change");
    await page.locator("#locate").click();
    await text(page, "region-code", "HI");
    await text(tablet, "region-code", "HI");
    await images(page);
    await marker(page).waitFor();
    passed.push("双客户端换房、重算路线、拖动与跨区跟随");

    await stage("pause");
    await text(page, "game-status", "已暂停");
    before = await marker(page).evaluate(node => node.style.transform);
    await page.waitForTimeout(380);
    assert(await marker(page).evaluate(node => node.style.transform) === before, "Paused marker moved");
    await stage("shortcut");
    await text(page, "precision", "最后确认位置");
    await text(page, "game-status", "通过管道");
    await stage("unknown-room");
    await text(page, "precision", "地图不支持");
    await text(page, "room", "HI_UNKNOWN");
    await stage("unknown-region");
    await text(page, "map-message", "暂无地图资源");
    await text(page, "room", "XX_UNKNOWN");
    passed.push("暂停、管道、未知房间与未知区域");

    await stage("stop");
    await text(page, "connection", "数据过期");
    await text(page, "connection", "遥测未连接");
    await page.evaluate(() => window.__checkSocket.close(1000));
    await text(page, "connection", "网页已断线");
    await stage("initial");
    await text(page, "connection", "实时");
    await text(page, "room", "SU_A22");
    await images(page);
    passed.push("过期、断线与自动重连");

    const small = [];
    for (const [width, height] of [[800, 1280], [390, 844]]) {
      await tablet.setViewportSize({width, height});
      await tablet.waitForFunction((width) => innerWidth === width, width);
      const size = await geometry(tablet);
      assert(size.map[1] >= 410 && !size.overflow, "Portrait map clipped");
      small.push(size);
    }
    await tablet.screenshot({path: evidence + "/phone-390x844.png"});
    passed.push("平板及手机竖屏视口");
    assert(errors.length === 0, "Browser errors: " + errors.join(", "));
    assert(unexpectedRequests.length === 0, "Unexpected requests: " + unexpectedRequests.join(", "));
    return {passed, receivedFrames: receivedFrames.length, layouts: [wide, ...small], pacing, errors, unexpectedRequests};
  } finally {
    await tablet.close();
  }
}

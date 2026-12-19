"""Browser regression for the map shell. Start tests.browser_fixture first."""

import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def stage(page, origin, name):
    assert page.request.post(f"{origin}/__test/stage/{name}").ok


def inside(page, selector):
    box = page.locator(selector).bounding_box()
    size = page.viewport_size
    assert box and box["x"] >= 0 and box["y"] >= 0, (selector, box)
    assert box["x"] + box["width"] <= size["width"] + 1, (selector, box)
    assert box["y"] + box["height"] <= size["height"] + 1, (selector, box)
    return box


def start(browser, origin, width, height, *, touch=False, name="region"):
    page = browser.new_page(viewport={"width": width, "height": height}, has_touch=touch,
                            reduced_motion="reduce")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda request: errors.append(request.url)
            if not request.url.startswith((origin, "blob:", "data:")) else None)
    stage(page, origin, name)
    page.goto(origin)
    expect(page.locator("#source")).to_have_text("模拟模式")
    expect(page.locator("#connection")).to_have_attribute("data-state", "live")
    expect(page.locator(".slug-marker").first).to_be_visible()
    expect(page.locator("#map-message")).to_be_hidden()
    return page, errors


def viewports(browser, origin, output):
    for name, width, height in (("tablet", 1024, 768), ("phone", 390, 844), ("desktop", 1440, 900)):
        touch = name != "desktop"
        page, errors = start(browser, origin, width, height, touch=touch)
        expect(page.locator("#sidebar")).to_be_hidden()
        expect(page.locator("#top-room")).to_have_text("HI_B04")
        map_box = inside(page, "#map")
        assert map_box["width"] >= width - 1
        print(f"{name}: {map_box['width']:.0f}×{map_box['height']:.0f} CSS px map canvas")
        getattr(page.locator("#quick-shelter"), "tap" if touch else "click")()
        expect(page.locator("#guide-next")).to_have_text("→ HI_S03")
        expect(page.locator("#guide-confidence")).to_have_text("地图估计")
        expect(page.locator(".route-link").first).to_have_attribute("stroke-dasharray", "5 6")
        inside(page, "#guide")
        inside(page, "#map")
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        page.screenshot(path=output / f"after-{name}.png")

        page.locator("#open-navigate").click()
        expect(page.locator("#panel-navigate")).to_be_visible()
        page.locator("#route-steps-panel > summary").click()
        expect(page.locator("#route-steps")).to_contain_text("HI_S03")
        if name == "phone":
            page.screenshot(path=output / "after-phone-route-drawer.png")
        page.keyboard.press("Escape")
        expect(page.locator("#open-navigate")).to_be_focused()
        expect(page.locator("#sidebar")).to_be_hidden()
        if name == "tablet":
            page.locator("#immersive").tap()
            expect(page.locator(".topbar")).to_be_hidden()
            page.keyboard.press("Escape")
            expect(page.locator("#immersive")).to_be_focused()
            page.locator("#layer-panel > summary").tap()
            page.locator("#dock-live").check()
            page.keyboard.press("Escape")
            expect(page.locator("#hud-live summary")).to_be_visible()
            page.locator("#open-live").tap()
            expect(page.locator("#hud-live #coords")).to_be_visible()
            page.locator("#hud-live [data-dock=live]").tap()
            expect(page.locator("#sidebar #coords")).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.locator("#open-live")).to_be_focused()
        assert not errors, errors
        page.close()


def tablet_route(browser, origin, output):
    page, errors = start(browser, origin, 1024, 768, touch=True, name="follow-idle")
    expect(page.locator("#top-room")).to_have_text("SU_A20")
    page.locator("#open-browse").tap()
    expect(page.locator("#search")).to_be_focused()
    page.locator("#search").fill("SU_A35")
    page.locator("#results button").filter(has_text="SU_A35").first.tap()
    expect(page.locator("#map")).to_have_attribute("data-focused-room", "SU_A35")
    page.locator("#plan-room").tap()
    expect(page.locator("#guide-next")).to_have_text("→ SU_A35")
    expect(page.locator("#follow")).to_have_attribute("aria-pressed", "true")
    page.locator("#follow").tap()
    for _ in range(6):
        if page.locator("#route-edge").is_visible():
            break
        width = page.locator(".leaflet-image-layer").first.evaluate("img => img.getBoundingClientRect().width")
        page.locator("#zoom-in").tap()
        page.wait_for_function("w => document.querySelector('.leaflet-image-layer').getBoundingClientRect().width > w + 1", arg=width, timeout=3000)
        page.wait_for_function("!document.querySelector('#map').classList.contains('leaflet-zoom-anim')")
    if not page.locator("#route-edge").is_visible():
        page.locator("#map").focus()
        for _ in range(10):
            page.keyboard.press("ArrowRight")
    expect(page.locator("#route-edge")).to_be_visible()
    arrow = inside(page, "#route-edge")
    controls = inside(page, ".map-controls")
    assert arrow["x"] + arrow["width"] <= controls["x"]
    page.screenshot(path=output / "after-tablet-offscreen.png")
    page.locator("#route-edge").tap()
    expect(page.locator("#route-edge")).to_be_hidden()
    expect(page.locator("#follow")).to_have_attribute("aria-pressed", "false")
    page.locator("#locate").tap()
    expect(page.locator("#follow")).to_have_attribute("aria-pressed", "true")

    expect(page.locator("#guide-next")).to_have_text("→ SU_A35")
    assert page.evaluate("JSON.parse(sessionStorage.getItem('sluggps.destination')).id") == "SU_A35"
    stage(page, origin, "hibernate")
    expect(page.locator("#top-motion")).to_have_text("雨眠")
    expect(page.locator("#guide-meta")).to_contain_text("按最后位置")
    page.reload()
    expect(page.locator("#guide-next")).to_have_text("→ SU_A35")
    stage(page, origin, "follow-idle")
    expect(page.locator("#top-motion")).to_be_hidden()
    expect(page.locator("#guide-next")).to_have_text("→ SU_A35")
    page.locator("#open-browse").tap()
    page.locator("#region").select_option("HI")
    page.locator("#search").fill("HI_S03")
    page.locator("#results button").filter(has_text="HI_S03").first.tap()
    page.locator("#plan-room").tap()
    expect(page.locator("#guide-meta")).to_contain_text("终点 HI_S03")
    page.locator("#guide-exit").tap()
    expect(page.locator("#region-code")).to_have_text("SU")
    expect(page.locator("#guide-meta")).to_contain_text("上行待确认")
    expect(page.locator("#map-message")).to_be_hidden()
    page.screenshot(path=output / "after-tablet-uncertain.png")
    page.locator("#open-navigate").tap()
    expect(page.locator("#route-note")).to_contain_text("GATE_SU_HI")
    stage(page, origin, "stop")
    expect(page.locator("#guide-confidence")).to_have_text("位置已过期", timeout=5000)
    expect(page.locator("#route-edge")).to_be_hidden()
    stage(page, origin, "follow-idle")
    expect(page.locator("#guide-confidence")).to_have_text("地图估计")
    page.locator("#clear-route").tap()
    expect(page.locator("#guide")).to_be_hidden()
    page.keyboard.press("Escape")
    assert not errors, errors
    page.close()


def route_interactions(browser, origin):
    page, errors = start(browser, origin, 390, 844, touch=True)
    page.keyboard.press("/")
    expect(page.locator("#search")).to_be_focused()
    page.locator("#search").fill("HI_S03")
    result = page.locator("#results button").first
    expect(result).to_contain_text("HI_S03")
    page.keyboard.press("ArrowDown")
    expect(result).to_be_focused()
    page.keyboard.press("ArrowUp")
    expect(page.locator("#search")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#plan-room")).to_be_focused()
    page.locator("#plan-room").tap()
    expect(page.locator("#guide-next")).to_have_text("→ HI_S03")
    page.locator("#guide-details").tap()
    page.locator("#route-steps button").last.tap()
    expect(page.locator("#map")).to_have_attribute("data-focused-room", "HI_S03")
    expect(page.locator("#follow")).to_have_attribute("aria-pressed", "false")
    expect(page.locator("#guide-next")).to_have_text("→ HI_S03")
    page.locator("#guide-details").tap()
    header = inside(page, ".drawer-head")
    cdp = page.context.new_cdp_session(page)
    for action, dy in (("touchStart", 20), ("touchMove", 90), ("touchEnd", None)):
        points = [] if dy is None else [{"x": 100, "y": header["y"] + dy}]
        cdp.send("Input.dispatchTouchEvent", {"type": action, "touchPoints": points})
    expect(page.locator("#sidebar")).to_be_hidden()
    assert not errors, errors
    page.close()


def phone_tools(browser, origin):
    page, errors = start(browser, origin, 390, 844, touch=True, name="creatures-su")
    page.locator("#layer-panel > summary").tap()
    inside(page, ".layer-panel-card")
    page.locator("#live-creatures").check()
    page.locator("#trail").check()
    page.locator("#show-creatures").uncheck()
    page.keyboard.press("Escape")
    expect(page.locator("#layer-panel > summary")).to_be_focused()
    expect(page.locator("#legend-live-creatures")).to_be_attached()
    page.locator("#open-live").tap()
    expect(page.locator("#room-creatures-summary")).to_contain_text("实体")
    page.keyboard.press("Escape")
    page.locator("#layer").select_option("flat")
    page.wait_for_function("document.querySelector('.leaflet-image-layer')?.naturalWidth > 0")
    expect(page.locator("#layer")).to_have_value("flat")
    page.locator("#locate").tap()
    expect(page.locator("#follow")).to_have_attribute("aria-pressed", "true")
    cdp = page.context.new_cdp_session(page)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": 245, "y": 401}]})
    for x in (230, 205, 178, 148):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": 410}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    expect(page.locator("#follow")).to_have_attribute("aria-pressed", "false")
    stage(page, origin, "stop")
    expect(page.locator("#connection")).to_have_attribute("data-state", "stale", timeout=4000)
    expect(page.locator("#connection")).to_have_attribute("data-state", "disconnected", timeout=8000)
    stage(page, origin, "follow-idle")
    expect(page.locator("#connection")).to_have_attribute("data-state", "live")
    assert not errors, errors
    page.close()


def refresh_versions(browser, origin):
    page, errors = start(browser, origin, 1024, 768, touch=True)
    page.evaluate("window.hotCheck = true")
    # Simulate revision changes without touching working tree timestamps.
    revision = {"style": "test1", "script": "initial", "watch": True, "instance": "first"}
    page.route("**/api/versions", lambda route: route.fulfill(json=revision))
    page.reload()
    expect(page.locator("#map-message")).to_be_hidden()
    page.evaluate("window.hotCheck = true")
    page.wait_for_timeout(2200)
    revision["style"] = "test2"
    page.wait_for_selector('link[href*="rev=test2"]', state="attached", timeout=7000)
    assert page.evaluate("window.hotCheck")
    revision["script"] = "updated"
    page.wait_for_function("!window.hotCheck", timeout=7000)
    expect(page.locator("#connection")).to_have_attribute("data-state", "live")
    assert not errors, errors
    page.close()


def map_filters(browser, origin):
    page, errors = start(browser, origin, 1280, 800, name="initial")
    page.locator("#open-browse").click()
    page.locator("#search").fill("SU_A12")
    page.locator("#results button").filter(has_text="SU_A12").first.click()
    page.keyboard.press("Escape")
    page.locator("#layer-panel > summary").click()
    page.locator("#detail-level").select_option("detail")
    page.locator("#live-creatures").check()
    page.locator("#static-mode").select_option("blue")
    fruit = page.locator('.symbol-food[title^="蓝果"]')
    expect(fruit.first).to_be_attached(timeout=10000)
    expect(page.locator(".symbol-spawn, .symbol-den")).to_have_count(0)
    expect(page.locator("#live-creatures")).to_be_checked()
    page.locator("#static-mode").select_option("none")
    expect(fruit).to_have_count(0)
    page.keyboard.press("Escape")
    page.locator("#open-browse").click()
    page.locator("#region").select_option("CC")
    page.keyboard.press("Escape")
    page.locator("#fit").click()
    echo = page.locator(".symbol-echo .symbol-face")
    expect(echo).to_be_visible(timeout=10000)
    page.wait_for_timeout(500)
    before = echo.bounding_box()["width"]
    for _ in range(3):
        page.locator("#zoom-in").click()
        page.wait_for_timeout(350)
    assert echo.bounding_box()["width"] > before
    page.locator("#layer-panel > summary").click()
    page.locator("#show-hide-reveals").check()
    expect(echo).to_have_count(0)
    assert not errors, errors
    page.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", default="http://127.0.0.1:18770")
    parser.add_argument("--output", type=Path, default=Path("runtime/evidence/ui"))
    parser.add_argument("--chromium")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium, args=["--no-sandbox"])
        map_filters(browser, args.origin)
        viewports(browser, args.origin, args.output)
        route_interactions(browser, args.origin)
        tablet_route(browser, args.origin, args.output)
        phone_tools(browser, args.origin)
        refresh_versions(browser, args.origin)
        browser.close()
    print("Desktop, tablet and touch phone map-shell regression passed.")


if __name__ == "__main__":
    main()

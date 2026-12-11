"""Verify flat projection alignment and capture comparable atlas views."""

import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser_ui import start


def capture(browser, origin, folder, before):
    for region, stage, shelter in (("HI", "region", "HI_S03"), ("SU", "initial", "SU_S01")):
        page, errors = start(browser, origin, 1024, 768, name=stage)
        page.locator("#layer").select_option("flat")
        expect(page.locator("#map")).to_have_attribute("data-map-layout", "flat")
        expect(page.locator("#map-message")).to_be_hidden()
        page.locator("#quick-shelter").click()
        expect(page.locator("#guide-next")).to_have_text(f"→ {shelter}")
        page.locator("#fit").click()
        expect(page.locator(".route-link").first).to_be_visible()
        page.screenshot(path=folder / f"{region.lower()}-{'before' if before else 'after'}.png")
        if not before and region == "HI":
            page.locator("#locate").click()
            expect(page.locator("#follow")).to_have_attribute("aria-pressed", "true")
            page.locator("#focus-room").click()
            expect(page.locator("#map")).to_have_attribute("data-focused-room", "HI_B04")
            if page.locator("#follow").get_attribute("aria-pressed") == "true":
                page.locator("#follow").click()
            for _ in range(3):
                if page.locator("#route-edge").is_visible():
                    break
                page.mouse.move(845, 370)
                page.mouse.down()
                page.mouse.move(140, 370, steps=12)
                page.mouse.up()
            expect(page.locator("#route-edge")).to_be_visible()
            page.locator("#route-edge").click()
            expect(page.locator("#route-edge")).to_be_hidden()
            ring = page.locator(".route-next-exit")
            expect(ring).to_be_visible()
            ring.evaluate("""ring => {
                const line = document.querySelector('.route-link');
                const p = line.getPointAtLength(0).matrixTransform(line.getScreenCTM());
                const r = ring.getBoundingClientRect();
                if (Math.hypot(p.x - r.x - r.width/2, p.y - r.y - r.height/2) > 1.5)
                    throw Error('Misaligned projected mouth');
            }""")
            marker = page.locator('.map-symbol[data-room="HI_B04"][data-id="8:5"]')
            expect(marker).to_be_visible()
            marker.click()
            expect(page.get_by_role("button", name="前往 HI_S03")).to_be_visible()
            page.locator("#locate").click()
            expect(page.locator(".slug-marker").first).to_be_visible()
        assert not errors, errors
        page.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", default="http://127.0.0.1:18770")
    parser.add_argument("--output", type=Path, default=Path("runtime/evidence/flat-shelters"))
    parser.add_argument("--chromium")
    parser.add_argument("--before", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium, args=["--no-sandbox"])
        capture(browser, args.origin, args.output, args.before)
        browser.close()


if __name__ == "__main__":
    main()

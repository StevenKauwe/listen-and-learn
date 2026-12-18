"""Check the optional duet from the actual toy shelf. No device audio recorded.

Run tools/build.sh first. Playwright uses Chromium unless CHROME is set to a
local Chromium binary. Set DRUM_SHOTS to save portrait and landscape evidence.
"""

import functools
import http.server
import os
import re
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

SHOTS = Path(os.environ["DRUM_SHOTS"]) if os.environ.get("DRUM_SHOTS") else None


def screenshot(page, name):
    if SHOTS:
        page.screenshot(path=SHOTS / f"{name}.png", animations="disabled")


def show_sheet(page):
    gear = page.get_by_role("button", name="Grown-ups: hold for settings")
    gear.hover()
    page.mouse.down()
    expect(page.get_by_role("dialog")).to_be_visible(timeout=3500)
    page.mouse.up()


def choose_duet(page, enable):
    show_sheet(page)
    choice = page.get_by_role("switch", name="Play with a grown-up")
    expect(choice).to_have_attribute("aria-checked", str(not enable).lower())
    choice.click()
    expect(choice).to_have_attribute("aria-checked", str(enable).lower())
    if enable:
        screenshot(page, "Drum-together-setting")
    page.get_by_role("button", name="Done", exact=True).click()


def point(locator, i, dx=0):
    box = locator.bounding_box()
    assert box and box["height"] > 80 and box["width"] > 110, box
    return {"x": box["x"] + box["width"] / 2 + dx, "y": box["y"] + box["height"] / 2, "id": i}


def play(browser, base):
    page = browser.new_page(
        viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block"
    )
    page.route("https://fonts.googleapis.com/css2?*", lambda route: route.abort())
    page.add_init_script(r"""
        const start = OscillatorNode.prototype.start;
        window.drumStarts = [];
        OscillatorNode.prototype.start = function (at) {
            drumStarts.push([at, this.frequency.value]);
            return start.call(this, at);
        };
        if (localStorage.getItem('listen-learn-settings') === null)
            localStorage.setItem('listen-learn-settings', 'v=2\nage=5\nstreak=1\n');
    """)
    page.goto(base, wait_until="domcontentloaded")
    body = page.locator("body")
    tile = page.get_by_role("button", name="Drum along", exact=True)
    tile.tap()
    expect(body).to_have_attribute("data-route", "drum")
    expect(body).to_have_attribute("data-phase", "ready")
    expect(page.get_by_role("button", name="Start drum along")).to_be_visible()
    expect(page.locator("#streak")).to_have_count(1)
    page.get_by_role("button", name="Start drum along").tap()
    expect(body).to_have_attribute("data-phase", "drumming")

    choose_duet(page, True)
    expect(body).to_have_attribute("data-phase", "free")
    expect(page.get_by_role("button", name="Start drum along")).to_have_count(0)
    expect(page.locator("#streak")).to_have_count(0)
    quiet_starts = page.evaluate("window.drumStarts.length")
    page.wait_for_timeout(800)
    assert page.evaluate("window.drumStarts.length") == quiet_starts
    page.reload(wait_until="domcontentloaded")  # persisted opt-in
    parent = page.get_by_role("button", name="Grown-up drum", exact=True)
    child = page.get_by_role("button", name="Your drum", exact=True)
    expect(child).to_be_visible()
    assert page.evaluate("window.drumStarts.length") == 0
    screenshot(page, "Drum-together-portrait")
    for width, height in [(320, 568), (568, 320), (844, 390)]:
        page.set_viewport_size({"width": width, "height": height})
        for pad in (parent, child):
            p = point(pad, 0)
            assert 0 < p["x"] < width and 0 < p["y"] < height
    screenshot(page, "Drum-together-landscape")

    # Trusted two-finger events against the two real pads, not synthetic clicks.
    cdp = page.context.new_cdp_session(page)

    def touch(kind, points):
        cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

    touch("touchStart", [point(parent, 0), point(child, 1)])
    expect(parent).to_have_class(re.compile(r"\bdown\b"), timeout=1500)
    expect(child).to_have_class(re.compile(r"\bdown\b"), timeout=1500)
    touch("touchEnd", [])
    starts = page.evaluate("window.drumStarts")
    assert len(starts) == 4, starts  # 2 oscillator starts per drum hit
    assert all(any(abs(hz - x) < 1 for _, hz in starts) for x in (1071.5, 1606.0)), starts

    # A palm on one pad sounds only that drum, once. It doesn't mask the
    # other pad, which was able to sound even in the same input frame.
    page.wait_for_timeout(100)
    touch("touchStart", [point(child, 0, -7), point(child, 1, 7)])
    touch("touchEnd", [])
    assert page.evaluate("window.drumStarts.length") == 6
    # Longer than two solo beat intervals: no autonomous beats, hit count, or score.
    page.wait_for_timeout(1300)
    assert page.evaluate("window.drumStarts.length") == 6
    assert body.get_attribute("data-hits") is None
    assert body.get_attribute("data-streak") is None
    expect(body).to_have_attribute("data-phase", "free")

    choose_duet(page, False)
    expect(body).to_have_attribute("data-phase", "ready")
    expect(page.locator("#streak")).to_have_count(1)
    assert "streak=1" in page.evaluate("localStorage.getItem('listen-learn-settings')")
    page.get_by_role("button", name="Start drum along").tap()
    expect(body).to_have_attribute("data-phase", "drumming")
    page.wait_for_function("window.drumStarts.length >= 10", timeout=2500)
    print("PASS adult toggle and reload, true two-pad touch, per-pad bounce, no beat/score, original bear restored")
    page.close()


if __name__ == "__main__":
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory="dist")
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get("CHROME"))
                play(browser, f"http://127.0.0.1:{server.server_port}/")
                browser.close()
        finally:
            server.shutdown()

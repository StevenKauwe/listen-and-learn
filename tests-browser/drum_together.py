"""Check the optional duet from the actual toy shelf. No device audio recorded.

Run tools/build.sh first. Playwright uses Chromium unless CHROME is set to a
local Chromium binary. Set DRUM_SHOTS to save portrait and landscape evidence.
"""

import functools
import http.server
import json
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


def assert_preferences(browser, base):
    """A stale settings writer cannot switch off the already chosen duet."""
    options = dict(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")

    def open_drum(context, seed=None):
        p = context.new_page()
        if seed is not None:
            p.add_init_script(seed)
        p.goto(base + "#drum", wait_until="domcontentloaded")
        expect(p.locator("body")).to_have_attribute("data-route", "drum")
        return p

    def sheet(p):
        p.get_by_role("button", name="Grown-ups: hold for settings").press("Enter")
        expect(p.get_by_role("dialog")).to_be_visible()

    def set_mode(p, on):
        sheet(p)
        switch = p.get_by_role("switch", name="Play with a grown-up")
        expect(switch).to_have_attribute("aria-checked", str(not on).lower())
        switch.tap()
        p.get_by_role("button", name="Done", exact=True).tap()

    with browser.new_context(**options) as c:
        stale = open_drum(c)
        set_mode(open_drum(c), True)
        sheet(stale)
        slider = stale.locator("#s-volume")
        slider.press("Home")
        for _ in range(7):
            slider.press("ArrowRight")
        expect(slider).to_have_value("35")
        stale.get_by_role("button", name="Done", exact=True).tap()
        latest = open_drum(c)
        expect(latest.get_by_role("button", name="Grown-up drum", exact=True)).to_be_visible()
        expect(latest.get_by_role("button", name="Your drum", exact=True)).to_be_visible()
        sheet(latest)
        expect(latest.locator("#s-volume")).to_have_value("35")

    # Import the exact field from the prior inline-only format, without
    # installing a prior release or touching the production origin in CI.
    key = "listen-learn-settings"
    old = "v=2\nvolume=0.35\ndrum_together=1\n"
    with browser.new_context(**options) as c:
        encoded_seed = f"localStorage.setItem({json.dumps(key)}, {json.dumps(old)});"
        p = open_drum(c, encoded_seed)
        expect(p.get_by_role("button", name="Grown-up drum", exact=True)).to_be_visible()
        set_mode(p, False)
        p.evaluate("([k,v]) => localStorage.setItem(k,v)", [key, old])
        latest = open_drum(c)
        expect(latest.get_by_role("button", name="Start drum along")).to_be_visible()

        set_mode(latest, True)
        sheet(latest)
        latest.get_by_role("button", name="Reset settings", exact=True).tap()
        latest.get_by_role("button", name="Tap again to reset", exact=True).tap()
        expect(latest.locator("#s-volume")).to_have_value("80")
        latest.evaluate("([k,v]) => localStorage.setItem(k,v)", [key, old])
        reset = open_drum(c)
        expect(reset.get_by_role("button", name="Start drum along")).to_be_visible()


if __name__ == "__main__":
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory="dist")
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get("CHROME"))
                url = f"http://127.0.0.1:{server.server_port}/"
                play(browser, url)
                assert_preferences(browser, url)
                print("PASS stale settings writes, legacy duet opt-in, explicit solo, and reset")
                browser.close()
        finally:
            server.shutdown()

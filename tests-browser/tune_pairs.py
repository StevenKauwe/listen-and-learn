"""Play Tune match from the toy shelf and check the scheduled Web Audio notes.

Build first; run with Playwright Chromium (or set CHROME). Set TUNE_SHOTS to
save actual portrait and landscape screenshots for review. No device input is
recorded: the probe observes the app's synthesized oscillator starts.
"""

import functools
import http.server
import math
import os
import re
import threading
from collections import defaultdict
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

SHOT_DIR = Path(os.environ["TUNE_SHOTS"]) if os.environ.get("TUNE_SHOTS") else None


def phase(page, name):
    expect(page.locator("body")).to_have_attribute("data-phase", name, timeout=9000)


def shot(page, name):
    if SHOT_DIR is not None:
        page.screenshot(path=SHOT_DIR / f"{name}.png", animations="disabled")


def tune(page):
    starts = defaultdict(list)
    for at, freq in page.evaluate("window.noteStarts"):
        starts[at].append(freq)
    events = sorted(starts.items())
    assert len(events) == 8, events
    onsets = [round(at - events[0][0], 2) for at, _ in events]
    assert onsets == [0, 0.36, 0.72, 1.08, 1.72, 2.08, 2.44, 2.80], onsets
    # Real synthesis schedules multiple partials; the lowest is the note.
    return [round(69 + 12 * math.log2(min(hz) / 440)) for _, hz in events]


def check(browser, base):
    page = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True)
    page.route("https://fonts.googleapis.com/css2?*", lambda route: route.abort())
    page.add_init_script("""
        const start = OscillatorNode.prototype.start;
        window.noteStarts = [];
        OscillatorNode.prototype.start = function(at) {
            noteStarts.push([at, this.frequency.value]);
            return start.call(this, at);
        };
    """)
    page.goto(base, wait_until="domcontentloaded")
    tile = page.get_by_role("button", name="Same tune or different?", exact=True)
    expect(tile).to_have_count(1)
    for width, height in [(320, 568), (568, 320), (390, 844)]:
        page.set_viewport_size({"width": width, "height": height})
        buttons = page.get_by_role("main").get_by_role("button").all() + [tile]
        assert len(buttons) == 11
        for button in buttons:
            box = button.bounding_box()
            assert box and box["width"] >= 44 and box["height"] >= 44, box
            assert box["x"] + box["width"] <= width and box["y"] + box["height"] <= height
    shot(page, "Tune-match-home")
    tile.tap()
    expect(page.locator("body")).to_have_attribute("data-route", "tunes")
    phase(page, "ready")

    # Use the same existing settings control as a grown-up.
    gear = page.get_by_role("button", name="Grown-ups: hold for settings")
    gear.hover()
    page.mouse.down()
    expect(page.get_by_role("dialog")).to_be_visible(timeout=3500)
    page.mouse.up()
    page.get_by_role("button", name=re.compile("More settings")).click()
    panel = page.locator(".gm.open").filter(has_text="Same tune or different?")
    always = panel.get_by_role("button", name="∞ Always")
    always.click()
    expect(always).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Done", exact=True).click()
    phase(page, "ready")

    choices = page.locator("#stage").get_by_role("button")
    assert choices.count() == 2
    expect(choices.nth(0)).to_have_accessible_name("Same tune")
    expect(choices.nth(1)).to_have_accessible_name("Different tune")
    page.evaluate("window.noteStarts = []")
    choices.nth(1).tap()
    phase(page, "question")
    expect(page.locator("#msg")).to_have_text("Listen to both…")
    expect(page.locator("body")).to_have_attribute("data-audio", "running")
    choices.nth(0).tap()  # no answering before both phrases have played
    expect(page.locator("body")).to_have_attribute("data-guesses", "0")
    phase(page, "awaiting")
    expect(page.locator("#msg")).to_have_text("Same or different?")
    heard = tune(page)
    a, b = heard[:4], heard[4:]
    assert a[0] == a[-1] == b[0] == b[-1]
    assert sorted(a) == sorted(b)
    assert abs(a[1] - a[2]) == 12
    expected = int(a != b)
    expect(choices.nth(expected)).to_have_class(re.compile(r"\bglow\b"))
    shot(page, "Tune-match-guided")
    page.set_viewport_size({"width": 844, "height": 390})
    shot(page, "Tune-match-landscape")

    page.evaluate("window.noteStarts = []")
    page.get_by_role("button", name="Hear the sound again").tap()
    phase(page, "question")
    phase(page, "awaiting")
    assert tune(page) == heard
    choices.nth(1 - expected).tap()
    # Wait for the existing forgiving-answer gate to settle it as exploration.
    expect(choices.nth(1 - expected)).to_have_class(re.compile(r"\bpoke\b"))
    expect(page.locator("body")).to_have_attribute("data-guesses", "0")
    expect(page.locator("body")).to_have_attribute("data-wrong", "0")
    choices.nth(expected).tap()
    expect(page.locator("body")).to_have_attribute("data-right", "1")
    print("PASS Tune match shelf, both phrases and replay, touch lock, and always-show")
    page.close()


if __name__ == "__main__":
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory="dist")
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get("CHROME"))
                check(browser, f"http://127.0.0.1:{server.server_port}/")
                browser.close()
        finally:
            server.shutdown()

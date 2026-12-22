"""The "Hold" hint shows on top of every game, and never takes a child's tap.

Build first; run with Playwright Chromium (or set CHROME). A DOM check can't
see what is painted over the hint, so this counts the pixels in its colour.
"""

import base64
import functools
import http.server
import os
import threading

from playwright.sync_api import sync_playwright

GAMES = "notes birdfish twins stairs echo tempo loud who drum play tunes".split()
SIZES = [(390, 844), (844, 390)]
HOUSE, GEAR = '[data-hold="home"]', '[data-hold="gear"]'

# Where the hint is drawn: a pseudo-element has no box of its own to ask for.
BOX = """knob => {
    const hint = getComputedStyle(knob, "::after"), at = knob.getBoundingClientRect();
    const px = name => parseFloat(hint[name]), move = new DOMMatrix(hint.transform);
    return {
        x: at.x + px("left") + move.e,
        y: at.y + px("top") + move.f,
        width: px("width") + px("paddingLeft") + px("paddingRight"),
        height: px("height") + px("paddingTop") + px("paddingBottom"),
    };
}"""
SHARE = """async ([png, selector]) => {
    const colour = getComputedStyle(document.querySelector(selector), "::after").backgroundColor;
    const want = colour.match(/[0-9.]+/g).map(Number);
    const image = await createImageBitmap(await (await fetch("data:image/png;base64," + png)).blob());
    const canvas = new OffscreenCanvas(image.width, image.height), draw = canvas.getContext("2d");
    draw.drawImage(image, 0, 0);
    const { data } = draw.getImageData(0, 0, image.width, image.height);
    let same = 0;
    for (let i = 0; i < data.length; i += 4)
        same += [0, 1, 2].every(c => Math.abs(data[i + c] - want[c]) <= 6);
    return same / (data.length / 4);
}"""
# Points across the hint that would press the button instead of the picture.
STOLEN = """({ x, y, width, height }) => [0.2, 0.5, 0.8].flatMap(fx => [0.2, 0.5, 0.8].map(fy =>
    document.elementFromPoint(x + width * fx, y + height * fy))).filter(el => el?.closest(".knob")).length"""


def hint(page, selector):
    """Show the hint for as long as the check needs; return its box."""
    knob = page.locator(selector)
    knob.evaluate("knob => knob.classList.add('nudge')")
    page.wait_for_function(
        "s => document.querySelector(s).getAnimations({ subtree: true }).every(a => a.playState === 'finished')",
        arg=selector,
    )
    return knob.evaluate(BOX)


def share(page, selector, box):
    png = base64.b64encode(page.screenshot(clip=box)).decode()
    return page.evaluate(SHARE, [png, selector])


def on_top(page, selector, where):
    box = hint(page, selector)
    seen = share(page, selector, box)
    # The word and the round ends take the rest.
    assert seen > 0.5, f"{where} {selector}: only {seen:.0%} of the hint shows"
    assert page.evaluate(STOLEN, box) == 0, f"{where} {selector}: the hint takes taps"
    page.locator(selector).evaluate("knob => knob.classList.remove('nudge')")


def open_page(browser, url, size, scheme="light"):
    page = browser.new_page(
        viewport={"width": size[0], "height": size[1]}, has_touch=True, color_scheme=scheme
    )
    page.route("https://fonts.googleapis.com/**", lambda r: r.abort())
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_function("!!document.body.dataset.route")
    return page


def every_game(browser, base, size):
    for game in GAMES:
        page = open_page(browser, f"{base}#{game}", size)
        page.wait_for_selector("#stage [data-t]")
        for selector in (HOUSE, GEAR):
            on_top(page, selector, f"{game} {size}")
        if game != "play":
            # A game in progress is layered differently from one waiting to start.
            page.locator("#stage [data-t]").last.click(force=True)
            page.wait_for_function("document.body.dataset.phase !== 'ready'")
            for selector in (HOUSE, GEAR):
                on_top(page, selector, f"{game} {size} started")
        page.close()
    page = open_page(browser, base, size)
    on_top(page, GEAR, f"home {size}")
    page.close()
    print("PASS the hint is on top on every screen", size)


def real_taps(browser, base, scheme):
    page = open_page(browser, base + "#birdfish", SIZES[0], scheme)
    page.wait_for_function("document.body.dataset.phase === 'ready'")
    for selector in (HOUSE, GEAR):
        page.locator(selector).tap()
        page.wait_for_selector(selector + ".nudge")
        page.wait_for_selector(selector + ":not(.nudge)")
        on_top(page, selector, f"birdfish {scheme}")

    # Without the top bar's layer the picture covers the hint, and this test
    # must notice.
    box = hint(page, HOUSE)
    bare = page.add_style_tag(content=".top { z-index: auto !important; }")
    covered = share(page, HOUSE, box)
    assert covered < 0.5, f"a covered hint still counts as {covered:.0%} visible"
    bare.evaluate("style => style.remove()")

    page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] * 0.8)
    page.wait_for_function("document.body.dataset.phase !== 'ready'")
    assert page.get_attribute("body", "data-errors") == "0"
    page.close()
    print("PASS a tap on the hint reaches the picture:", scheme)


if __name__ == "__main__":
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory="dist")
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/"
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get("CHROME"))
                for size in SIZES:
                    every_game(browser, url, size)
                for scheme in ("light", "dark"):
                    real_taps(browser, url, scheme)
                browser.close()
        finally:
            server.shutdown()

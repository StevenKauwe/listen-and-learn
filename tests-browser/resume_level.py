"""A game carries on at the rung it was left on, until a grown-up starts over.

Build first; run with Playwright Chromium (or set CHROME).
"""

import functools
import http.server
import os
import threading

from playwright.sync_api import expect, sync_playwright

# Age 3's Bird or Fish by ear: two rungs, and no shown answers to count down.
SEED = """
    if (!localStorage.getItem("listen-learn-settings")) {
        localStorage.setItem("listen-learn-settings", "v=2\\nage=3\\nt.birdfish=0,1,0,0,0,0,0\\n");
    }
"""


def body(page, name, value):
    expect(page.locator("body")).to_have_attribute(f"data-{name}", value, timeout=15000)


def check(browser, base):
    page = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True)
    page.route("https://fonts.googleapis.com/css2?*", lambda r: r.abort())
    page.add_init_script(SEED)
    page.goto(base + "#birdfish", wait_until="domcontentloaded")
    body(page, "phase", "ready")
    body(page, "step", "0")

    choices = page.locator("#stage").get_by_role("button")
    choices.first.tap()  # starts the first question
    for right in range(1, 4):
        body(page, "phase", "awaiting")
        choices.nth(int(page.get_attribute("body", "data-answer"))).tap()
        body(page, "right", str(right))
    body(page, "step", "1")
    print("PASS three right answers step one rung harder")

    page.reload(wait_until="domcontentloaded")
    body(page, "phase", "ready")
    body(page, "step", "1")
    print("PASS the next visit starts on that rung")

    page.get_by_role("button", name="Grown-ups: hold for settings").press("Enter")
    sheet = page.get_by_role("dialog", name="Grown-up settings")
    sheet.get_by_role("button", name="3", exact=True).tap()
    sheet.get_by_role("button", name="Done", exact=True).tap()
    body(page, "step", "0")
    page.reload(wait_until="domcontentloaded")
    body(page, "phase", "ready")
    body(page, "step", "0")
    body(page, "errors", "0")
    print("PASS choosing the age starts over, and stays that way")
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

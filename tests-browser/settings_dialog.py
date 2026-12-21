"""Use the grown-ups' settings from a keyboard: focus enters the sheet, stays in
it, survives every change, and goes back to the gear.

Build first; run with Playwright Chromium (or set CHROME).
"""

import functools
import http.server
import os
import re
import threading

from playwright.sync_api import expect, sync_playwright

GEAR = "Grown-ups: hold for settings"
# Focus may pass through the browser's own controls (body), never the page behind.
FOCUS_BEHIND = "document.activeElement !== document.body && !document.activeElement.closest('#sheet')"


def check(browser, base, route):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.route("https://fonts.googleapis.com/css2?*", lambda r: r.abort())
    page.goto(base + route, wait_until="domcontentloaded")
    gear = page.get_by_role("button", name=GEAR)
    sheet = page.get_by_role("dialog", name="Grown-up settings")

    def open_sheet():
        gear.focus()
        page.keyboard.press("Enter")
        expect(sheet).to_be_visible()

    def press(control, key="Enter"):
        control.focus()
        page.keyboard.press(key)
        expect(control).to_be_focused()

    open_sheet()
    expect(sheet.get_by_role("heading", name="Grown-ups")).to_be_focused()
    for key in ["Tab"] * 15 + ["Shift+Tab"] * 15:
        page.keyboard.press(key)
        assert not page.evaluate(FOCUS_BEHIND), f"{key} left the sheet"

    age = sheet.get_by_role("button", name="4", exact=True)
    press(age)
    expect(age).to_have_attribute("aria-pressed", "true")
    chime = sheet.get_by_role("switch", name="Reward chime")
    press(chime, "Space")

    # A half-confirmed reset is cancelled by any other choice.
    reset = sheet.locator("#reset")
    reset.click()
    expect(reset).to_have_text("Tap again to reset")
    chime.click()
    expect(reset).to_have_text("Reset settings")
    reset.click()
    expect(reset).to_have_text("Tap again to reset")
    expect(age).to_have_attribute("aria-pressed", "true")
    chime.click()

    more = sheet.get_by_role("button", name=re.compile("More settings"))
    more.focus()
    page.keyboard.press("Enter")
    back = sheet.get_by_role("button", name="‹ Back")
    expect(back).to_be_focused()
    game = sheet.get_by_role("button", name=re.compile("^Bird or Fish"))
    if game.get_attribute("aria-expanded") == "false":
        press(game)
    press(sheet.get_by_role("button", name="∞ Always"))
    sheet.get_by_role("button", name="Back to the age 4 setting").focus()
    page.keyboard.press("Enter")
    expect(game).to_be_focused()  # the pressed button is gone; stay on its game
    back.focus()
    page.keyboard.press("Enter")
    expect(more).to_be_focused()

    page.keyboard.press("Escape")
    expect(sheet).to_be_hidden()
    expect(gear).to_be_focused()
    open_sheet()
    expect(age).to_have_attribute("aria-pressed", "true")
    # However the sheet closes, a key pressed before the browser sends its late
    # `close` event must count, and that event must not undo it.
    for how in ["sheet.close()", "sheet.querySelector('[data-act=close]').click()", "sheet.click()"]:
        reopened = page.evaluate("""async how => {
            const sheet = document.getElementById("sheet");
            const closed = new Promise(done => sheet.addEventListener("close", done, { once: true }));
            new Function("sheet", how)(sheet);
            const shut = !sheet.open;
            document.querySelector('[data-hold="gear"]').focus();
            document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
            const now = sheet.open;
            await closed;
            return [shut, now, sheet.open];
        }""", how)
        assert reopened == [True, True, True], (how, reopened)
        expect(sheet.get_by_role("heading", name="Grown-ups")).to_be_focused()
    sheet.get_by_role("button", name="Done").click()
    expect(sheet).to_be_hidden()
    expect(gear).to_be_focused()
    open_sheet()
    page.mouse.click(195, 20)  # the scrim above the sheet
    expect(sheet).to_be_hidden()
    if route:
        expect(page.locator("body")).to_have_attribute("data-phase", "ready")
    expect(page.locator("body")).to_have_attribute("data-errors", "0")
    page.close()
    print("PASS settings keep keyboard focus:", route or "home")


if __name__ == "__main__":
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory="dist")
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get("CHROME"))
                for route in ["", "#birdfish"]:
                    check(browser, f"http://127.0.0.1:{server.server_port}/", route)
                browser.close()
        finally:
            server.shutdown()

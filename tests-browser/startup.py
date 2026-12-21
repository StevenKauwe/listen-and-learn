"""The Pages build fetches WASM once, while its JS loader is still in flight.
A start that fails says why, and trying again works once the cause is gone.
"""

import asyncio
import functools
import http.server
import os
import threading

from playwright.async_api import async_playwright

PREFIX = "/listen-and-learn"
LOST = "The games didn’t load"
TOO_OLD = "This browser can’t run the games"
# A WASM header with a version no browser knows, like a feature it lacks.
UNKNOWN_WASM = b"\0asm\x7f\0\0\0"


class PagesHandler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        return super().translate_path(path.removeprefix(PREFIX))


async def first_note(page):
    await page.locator("#stage .row").first.tap()
    await page.wait_for_function("window.noteStarts > 0")
    assert await page.locator("body").get_attribute("data-route") == "play"


async def check(browser, url, fault=None, message=None):
    # Measure the document's requests, not the existing worker's install cache.
    context = await browser.new_context(
        viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block"
    )
    held, requested = asyncio.Event(), asyncio.Event()
    name = fault
    wasm_requests = 0
    try:
        page = await context.new_page()
        await page.add_init_script("""
            const start = OscillatorNode.prototype.start;
            window.noteStarts = 0;
            window.unhandled = 0;
            addEventListener("unhandledrejection", () => window.unhandled++);
            OscillatorNode.prototype.start = function (...args) {
                window.noteStarts++;
                return start.apply(this, args);
            };
        """)
        await page.route("https://fonts.googleapis.com/**", lambda r: r.abort())

        async def load_js(route):
            await held.wait()
            if fault == "loader missing":
                await route.fulfill(status=404, content_type="text/html", body="Not found")
            else:
                await route.continue_()

        async def load_wasm(route):
            nonlocal wasm_requests
            wasm_requests += 1
            if fault == "connection lost":
                await route.abort()
            elif fault == "WASM missing":
                await route.fulfill(status=404, content_type="text/html", body="Not found")
            elif fault == "WASM not supported":
                await route.fulfill(content_type="application/wasm", body=UNKNOWN_WASM)
            else:
                await route.continue_()
            requested.set()

        await page.route("**/listen_web.*.js", load_js)
        await page.route("**/listen_web_bg.*.wasm", load_wasm)
        response = await page.goto(url + "#play", wait_until="commit")
        assert response.ok
        await asyncio.wait_for(requested.wait(), timeout=8)
        assert await page.locator("#boot").is_visible(), "JS should still be blocked"
        held.set()

        if fault:
            await page.get_by_role("alert").filter(has_text=message).wait_for()
        else:
            await first_note(page)
        assert wasm_requests == 1, f"expected one WASM request, got {wasm_requests}"
        assert await page.evaluate("window.unhandled") == 0
        if fault:
            fault = None
            await page.get_by_role("button", name="Try again").tap()
            await first_note(page)
            assert wasm_requests == 2, f"expected a second WASM request, got {wasm_requests}"
        print("PASS", f"{name}: {message}, then try again" if name else "early WASM and first note")
    finally:
        held.set()
        await context.close()


async def main():
    handler = functools.partial(PagesHandler, directory="dist")
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(executable_path=os.environ.get("CHROME"))
                try:
                    url = f"http://127.0.0.1:{server.server_port}{PREFIX}/"
                    await check(browser, url)
                    await check(browser, url, "connection lost", LOST)
                    await check(browser, url, "WASM missing", LOST)
                    await check(browser, url, "loader missing", LOST)
                    await check(browser, url, "WASM not supported", TOO_OLD)
                finally:
                    await browser.close()
        finally:
            server.shutdown()


if __name__ == "__main__":
    asyncio.run(main())

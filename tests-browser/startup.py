"""The Pages build fetches WASM once, while its JS loader is still in flight."""

import asyncio
import functools
import http.server
import os
import threading

from playwright.async_api import async_playwright

PREFIX = "/listen-and-learn"


class PagesHandler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        return super().translate_path(path.removeprefix(PREFIX))


async def check(browser, url, fail_wasm):
    # Measure the document's requests, not the existing worker's install cache.
    context = await browser.new_context(
        viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block"
    )
    held, requested = asyncio.Event(), asyncio.Event()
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
            await route.continue_()

        async def load_wasm(route):
            nonlocal wasm_requests
            wasm_requests += 1
            if fail_wasm:
                await route.abort()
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

        if fail_wasm:
            await page.get_by_text("This page needs a newer browser.").wait_for()
        else:
            await page.locator("#stage .row").first.tap()
            await page.wait_for_function("window.noteStarts > 0")
            assert await page.locator("body").get_attribute("data-route") == "play"
        assert wasm_requests == 1, f"expected one WASM request, got {wasm_requests}"
        assert await page.evaluate("window.unhandled") == 0
        print("PASS", "early WASM failure" if fail_wasm else "early WASM and first note")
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
                    await check(browser, url, fail_wasm=False)
                    await check(browser, url, fail_wasm=True)
                finally:
                    await browser.close()
        finally:
            server.shutdown()


if __name__ == "__main__":
    asyncio.run(main())

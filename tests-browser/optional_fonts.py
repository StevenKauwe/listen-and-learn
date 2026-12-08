"""The xylophone can play without waiting for third-party font CSS.

Build with tools/build.sh; run with Playwright Chromium (or set CHROME).
Exercise both browser entry points without contacting the actual font CDN.
"""

import asyncio
import functools
import http.server
import os
import threading

from playwright.async_api import async_playwright

FONT_URL = "https://fonts.googleapis.com/css2?*"
PROBE_CSS = ":root { --received-font-stylesheet: applied; }"


async def check(browser, url, mode):
    context = await browser.new_context(
        viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block"
    )
    page = await context.new_page()
    # Count Web Audio play requests, not screenshots or simulated game state.
    await page.add_init_script("""
        const original = OscillatorNode.prototype.start;
        window.noteStarts = 0;
        OscillatorNode.prototype.start = function (...args) {
            window.noteStarts++;
            return original.apply(this, args);
        };
    """)
    requested, release = asyncio.Event(), asyncio.Event()
    requests = 0

    async def font(route):
        nonlocal requests
        requests += 1
        requested.set()
        if mode == "pending":
            await release.wait()
        if mode == "failure":
            await route.abort()
        else:
            await route.fulfill(content_type="text/css", body=PROBE_CSS)

    await page.route(FONT_URL, font)
    try:
        await page.goto(url + "#play", wait_until="commit")
        await asyncio.wait_for(requested.wait(), timeout=10)
        await page.wait_for_function("document.body.dataset.phase === 'free'", timeout=8000)
        # Do not wait for the page's load event: the stylesheet is still in flight.
        bar = page.locator("#stage .row").first
        await bar.tap(timeout=8000)
        await page.wait_for_function(
            "window.noteStarts > 0 && document.body.dataset.guesses === '1'"
        )
        applied = "() => getComputedStyle(document.documentElement).getPropertyValue('--received-font-stylesheet').trim() === 'applied'"
        if mode == "pending":
            assert not await page.evaluate(applied), "font response should still be held"
            release.set()
        if mode != "failure":
            await page.wait_for_function(applied)
        else:
            assert not await page.evaluate(applied)
        assert requests == 1, f"expected a single font stylesheet request, saw {requests}"
        print("PASS", url, mode, flush=True)
    finally:
        release.set()
        await context.close()


async def main():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory="dist")
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(executable_path=os.environ.get("CHROME"))
                try:
                    for entry in ["/", "/artifact/"]:
                        for mode in ["pending", "immediate", "failure"]:
                            await check(browser, f"http://127.0.0.1:{server.server_port}{entry}", mode)
                finally:
                    await browser.close()
        finally:
            server.shutdown()


if __name__ == "__main__":
    asyncio.run(main())

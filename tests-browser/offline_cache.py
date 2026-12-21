"""Run the shipped Pages app with an installed worker and a loopback outage."""

import argparse
import asyncio
import functools
import hashlib
import http.server
import os
from pathlib import Path
import socket
import threading

from playwright.async_api import async_playwright

PREFIX = "/listen-and-learn"
WORKER = f"{PREFIX}/sw.js"
CACHE = "listen-learn-v1"
SETTINGS = "listen-learn-settings"


class PagesHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == WORKER and self.server.replace_worker.is_set():
            # Different script bytes force a real browser worker update.
            revision = (Path(self.directory) / "sw.js").read_bytes() + b"\n// fixture revision 2\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript")
            self.send_header("Content-Length", str(len(revision)))
            self.end_headers()
            self.wfile.write(revision)
            return
        if self.path == self.server.wasm and self.server.wasm_outage.is_set():
            self.server.wasm_failures += 1
            self.send_error(503, "Fixture origin temporarily unavailable")
            return
        super().do_GET()

    def translate_path(self, path):
        return super().translate_path(path.removeprefix(PREFIX))

    def end_headers(self):
        # Only CacheStorage, not Chromium's HTTP cache, can save this load.
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


async def cached_wasm(page, wasm):
    return await page.evaluate(
        """async ([cache, wasm]) => {
            const response = await (await caches.open(cache)).match(wasm);
            if (!response) return null;
            const digest = new Uint8Array(await crypto.subtle.digest(
                'SHA-256', await response.arrayBuffer()
            ));
            return {
                status: response.status,
                sha: Array.from(digest, b => b.toString(16).padStart(2, '0')).join(''),
            };
        }""",
        [CACHE, wasm],
    )


async def boot(page, url):
    response = await page.goto(url + "#play", wait_until="commit")
    assert response.ok
    await page.wait_for_function(
        """document.body?.dataset.route === 'play' ||
           !!document.getElementById('boot')?.textContent.includes('needs a newer browser')""",
        timeout=10000,
    )
    return await page.locator("body").get_attribute("data-route") == "play"


async def strike(page):
    before = await page.evaluate("window.noteStarts")
    await page.locator("#stage .row").first.tap()
    await page.wait_for_function("n => window.noteStarts > n", arg=before)


async def open_settings(page):
    box = await page.locator('[data-hold="gear"]').bounding_box()
    assert box
    await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    await page.mouse.down()
    try:
        await page.locator("#sheet").wait_for(state="visible", timeout=5000)
    finally:
        await page.mouse.up()


async def check_worker_replacement(page, server):
    key = "/unrelated-app/offline-content.txt"
    body = "another app's saved bytes"
    await page.evaluate(
        """async ([key, body]) => {
            await (await caches.open("unrelated-app-v2")).put(key, new Response(body));
            window.workerBeforeUpgrade = navigator.serviceWorker.controller;
        }""",
        [key, body],
    )
    server.replace_worker.set()
    await page.evaluate("async () => { await (await navigator.serviceWorker.ready).update(); }")
    await page.wait_for_function(
        """navigator.serviceWorker.controller?.state === 'activated' &&
           navigator.serviceWorker.controller !== window.workerBeforeUpgrade""",
        timeout=10000,
    )
    preserved = await page.evaluate(
        """async key => {
            const response = await caches.match(key, {cacheName: "unrelated-app-v2"});
            return response ? await response.text() : null;
        }""",
        key,
    )
    assert preserved == body, f"worker replacement discarded unrelated bytes: {preserved!r}"
    print("Real worker replacement preserved the unrelated same-origin cache", flush=True)


async def check(browser, root, server, stop_origin):
    url = f"http://127.0.0.1:{server.server_port}{PREFIX}/"
    context = await browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
    await context.route("https://fonts.googleapis.com/**", lambda r: r.abort())
    await context.add_init_script("""
        const start = OscillatorNode.prototype.start;
        window.noteStarts = 0;
        OscillatorNode.prototype.start = function (...args) {
            window.noteStarts++;
            return start.apply(this, args);
        };
    """)
    try:
        healthy = await context.new_page()
        assert await boot(healthy, url)
        await strike(healthy)
        await healthy.wait_for_function("navigator.serviceWorker.controller?.state === 'activated'")
        await check_worker_replacement(healthy, server)
        await open_settings(healthy)
        await healthy.get_by_role("button", name="4", exact=True).tap()
        await healthy.get_by_role("button", name="Done", exact=True).tap()
        saved = await healthy.evaluate("key => localStorage.getItem(key)", SETTINGS)
        assert saved and "age=4\n" in saved
        expected = {"status": 200, "sha": hashlib.sha256((root / Path(server.wasm).name).read_bytes()).hexdigest()}
        seeded = await cached_wasm(healthy, server.wasm)
        assert seeded == expected, seeded
        print(f"Seeded 200; SHA-256 {seeded['sha']}; xylophone played", flush=True)
        await healthy.close()

        server.wasm_outage.set()
        during = await context.new_page()
        played_during = await boot(during, url)
        if played_during:
            await strike(during)
        assert server.wasm_failures == 1, f"expected one real WASM 503, saw {server.wasm_failures}"
        after = await cached_wasm(during, server.wasm)
        print(f"Uncached origin 503; CacheStorage now {after}; xylophone playable={played_during}", flush=True)
        await during.close()

        stop_origin()
        offline = await context.new_page()
        played_offline = await boot(offline, url)
        if played_offline:
            await strike(offline)
            await open_settings(offline)
            assert await offline.locator(".chip.age[aria-pressed='true']").inner_text() == "4"
        assert await offline.evaluate("key => localStorage.getItem(key)", SETTINGS) == saved
        print(f"Shut down origin; new offline window xylophone playable={played_offline}", flush=True)
        assert played_during and after == expected and played_offline
    finally:
        await context.close()


async def run(root):
    handler = functools.partial(PagesHandler, directory=root)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        [wasm] = root.glob("listen_web_bg.*.wasm")
        server.wasm = f"{PREFIX}/{wasm.name}"
        server.wasm_outage = threading.Event()
        server.replace_worker = threading.Event()
        server.wasm_failures = 0
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_port

        def stop_origin():
            server.shutdown()
            server.server_close()
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    raise AssertionError("fixture origin is still reachable")
            except ConnectionRefusedError:
                pass

        try:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(executable_path=os.environ.get("CHROME"))
                try:
                    await check(browser, root, server, stop_origin)
                finally:
                    await browser.close()
        finally:
            stop_origin()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    asyncio.run(run(parser.parse_args().dist.resolve()))

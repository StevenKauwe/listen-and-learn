"""A visitor crosses a release: an older page must keep its own code.

Build first; run with Playwright Chromium (or set CHROME). The "next" release
is this build under another version, which is all a browser cache can see.
"""

import http.server
import os
import shutil
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

PREFIX = "/listen-and-learn"
NEXT = "feedfacecafe"
CACHED_CODE = """async () => {
    const cache = await caches.open("listen-learn-v1");
    const names = (await cache.keys()).map(r => new URL(r.url).pathname.split("/").pop());
    return names.filter(n => n.startsWith("listen_web")).sort();
}"""


def code(root):
    return sorted(p.name for p in root.glob("listen_web*"))


def next_release(old, new):
    shutil.copytree(old, new)
    version = code(old)[0].split(".")[1]
    for path in [new / "index.html", new / "sw.js", *new.glob("listen_web.*.js")]:
        path.write_text(path.read_text().replace(version, NEXT))
    for path in list(new.glob("listen_web*")):
        path.rename(path.with_name(path.name.replace(version, NEXT)))


class ReleaseHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.server.stage == "down":
            return self.send_error(503, "Fixture origin unavailable")
        super().do_GET()

    def send_error(self, code, *args, **kwargs):
        self.server.errors.append((code, self.path.split("/")[-1]))
        super().send_error(code, *args, **kwargs)

    def translate_path(self, path):
        name = path.removeprefix(PREFIX)
        # "crossing": the page and worker are the older copies a browser may
        # still hold; everything else comes from the new release.
        old = self.server.stage == "old" or (
            self.server.stage == "crossing" and name in ("/", "/sw.js")
        )
        self.directory = str(self.server.old if old else self.server.new)
        return super().translate_path(name)

    def end_headers(self):
        # Only the service worker's cache, not Chromium's, can help here.
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def boot(context, url):
    page = context.new_page()
    page.goto(url + "#play", wait_until="commit")
    page.wait_for_function("document.body?.dataset.route === 'play'", timeout=10000)
    return page


def check(browser, server):
    url = f"http://127.0.0.1:{server.server_port}{PREFIX}/"
    context = browser.new_context(viewport={"width": 390, "height": 844})
    context.route("https://fonts.googleapis.com/**", lambda r: r.abort())

    page = boot(context, url)
    page.wait_for_function("navigator.serviceWorker.controller?.state === 'activated'")
    assert page.evaluate(CACHED_CODE) == code(server.old)
    page.close()

    server.stage = "crossing"
    server.errors.clear()
    page = boot(context, url)
    missing = {name for status, name in server.errors if status == 404}
    assert set(code(server.old)) <= missing, f"expected the older code to be gone: {missing}"
    page.close()
    print("PASS an older page still starts with its own code after a release")

    server.stage = "new"
    page = boot(context, url)
    page.evaluate("async () => { await (await navigator.serviceWorker.ready).update(); }")
    page.wait_for_function(
        f"async want => JSON.stringify(await ({CACHED_CODE})()) === JSON.stringify(want)",
        arg=code(server.new),
        timeout=10000,
    )
    page.close()
    print("PASS the new release replaces the older code in the offline cache")

    server.stage = "down"
    boot(context, url).close()
    print("PASS the new release starts offline")
    context.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), ReleaseHandler) as server:
            server.old, server.new = Path("dist").resolve(), Path(tmp) / "next"
            next_release(server.old, server.new)
            server.stage, server.errors = "old", []
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(executable_path=os.environ.get("CHROME"))
                    check(browser, server)
                    browser.close()
            finally:
                server.shutdown()

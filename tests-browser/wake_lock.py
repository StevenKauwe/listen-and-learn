"""The app releases screen wake locks that finish after navigation or sleep.

Chromium drives the real built app and its navigation/lifecycle handlers.
The OS request adapter only controls when each promise settles, so CI
does not depend on a display, battery policy, or an OS permission.
"""

import functools
import http.server
import os
import threading

from playwright.sync_api import expect, sync_playwright


ADAPTER = """
const rows = [];
Object.defineProperty(navigator, "wakeLock", {value: {
    request(type) {
        if (type !== "screen") throw Error("unexpected wake lock type");
        const row = {released: 0};
        rows.push(row);
        return new Promise((resolve, reject) => {
            row.grant = () => {
                resolve({
                    release() {
                        row.released++;
                        return Promise.resolve();
                    }
                });
            };
            row.refuse = () => reject(new DOMException("Not available", "NotAllowedError"));
        });
    }
}});
window.wakeTest = {
    grant(i) { rows[i].grant(); },
    refuse(i) { rows[i].refuse(); },
    requested() { return rows.length; },
    released() { return rows.map(row => row.released); },
    changeVisibility(hidden) {
        Object.defineProperty(document, "hidden", {configurable: true, value: hidden});
        document.dispatchEvent(new Event("visibilitychange"));
    }
};
"""


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def route(page, name):
    expect(page.locator("body")).to_have_attribute("data-route", name)


def play(page):
    page.get_by_role("button", name="Play", exact=True).tap()
    route(page, "play")


def home(page):
    page.get_by_role("button", name="Hold to go home").press("Enter")
    route(page, "home")


def count(page, n):
    page.wait_for_function("n => wakeTest.requested() >= n", arg=n)
    actual = page.evaluate("wakeTest.requested()")
    assert actual == n, f"expected {n} request(s), got {actual}"


def released(page, counts):
    try:
        page.wait_for_function(
            "expected => JSON.stringify(wakeTest.released()) === JSON.stringify(expected)",
            arg=counts,
            timeout=1500,
        )
    except Exception as error:
        actual = page.evaluate("wakeTest.released()")
        raise AssertionError(f"expected release counts {counts}, got {actual}") from error


def leave_while_pending(page, url):
    page.goto(url)
    route(page, "home")
    for i in range(3):
        play(page)
        count(page, i + 1)
        home(page)
        page.evaluate("i => wakeTest.grant(i)", i)
        released(page, [1] * (i + 1))
    print("PASS repeated Home and re-entry release every late grant")


def out_of_order(page, url):
    page.goto(url)
    play(page)
    count(page, 1)
    home(page)
    play(page)
    count(page, 2)
    # New play session receives its grant first; the late grant must not
    # displace it. While playing, only the older lock is released.
    page.evaluate("wakeTest.grant(1); wakeTest.grant(0)")
    released(page, [1, 0])
    home(page)
    released(page, [1, 1])
    print("PASS out-of-order grants cannot orphan the current or stale lock")


def next_game_while_pending(page, url):
    page.goto(url)
    play(page)
    count(page, 1)
    # A same-document direct link changes games without returning to the shelf.
    page.evaluate('location.hash = "drum"')
    route(page, "drum")
    count(page, 1)
    page.evaluate("wakeTest.grant(0)")
    home(page)
    released(page, [1])
    print("PASS game-to-game navigation retains one in-flight request")


def suspend_and_show(page, url):
    page.goto(url + "#play")
    route(page, "play")
    count(page, 1)
    # Give the real app lifecycle handler a deterministic ordering. The
    # browser itself may auto-release when a real tab becomes hidden.
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide'))")
    page.evaluate("wakeTest.grant(0)")
    released(page, [1])
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow'))")
    count(page, 2)
    page.evaluate("wakeTest.grant(1)")
    home(page)
    released(page, [1, 1])
    print("PASS pending on sleep releases, visible game reacquires")


def visibility_change(page, url):
    page.goto(url + "#play")
    route(page, "play")
    count(page, 1)
    page.evaluate("wakeTest.changeVisibility(true)")
    page.evaluate("wakeTest.grant(0)")
    released(page, [1])
    page.evaluate("wakeTest.changeVisibility(false)")
    count(page, 2)
    page.evaluate("wakeTest.grant(1)")
    home(page)
    released(page, [1, 1])
    print("PASS visibility changes release a late grant and reacquire on return")


UNSUPPORTED = """
Object.defineProperty(navigator, "wakeLock", {value: undefined});
const start = OscillatorNode.prototype.start;
window.noteStarts = 0;
OscillatorNode.prototype.start = function (...args) {
    window.noteStarts++;
    return start.apply(this, args);
};
"""


def unsupported(page, url):
    page.goto(url)
    for _ in range(2):
        play(page)
        before = page.evaluate("window.noteStarts")
        page.locator("#stage .row").first.tap()
        page.wait_for_function("n => window.noteStarts > n", arg=before)
        home(page)
    expect(page.locator("body")).to_have_attribute("data-errors", "0")
    print("PASS unsupported API leaves navigation and the first xylophone note working")


def refused(page, url):
    page.goto(url + "#play")
    route(page, "play")
    count(page, 1)
    page.evaluate("wakeTest.refuse(0)")
    # Drive another wake decision without leaving the document. A failed
    # optional browser permission is not an error or permanent pending state.
    page.evaluate('location.hash = "drum"')
    route(page, "drum")
    count(page, 2)
    page.evaluate("wakeTest.grant(1)")
    home(page)
    released(page, [0, 1])
    expect(page.locator("body")).to_have_attribute("data-errors", "0")
    print("PASS refusal is quiet and a later game can request again")


def main():
    dist = os.environ.get("LISTEN_DIST", "dist")
    handler = functools.partial(Handler, directory=dist)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get("CHROME"))
                url = f"http://127.0.0.1:{server.server_port}/"
                cases = (leave_while_pending, out_of_order, next_game_while_pending,
                         suspend_and_show, visibility_change, refused, unsupported)
                failures = []
                for case in cases:
                    with browser.new_context(viewport={"width": 390, "height": 844},
                                             has_touch=True, service_workers="block") as context:
                        context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
                        context.add_init_script(UNSUPPORTED if case is unsupported else ADAPTER)
                        page = context.new_page()
                        page.set_default_timeout(4000)
                        errors = []
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        try:
                            case(page, url)
                            assert not errors, errors
                        except Exception as error:
                            print(f"FAIL {case.__name__}: {error}")
                            failures.append(case.__name__)
                browser.close()
                assert not failures, failures
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()

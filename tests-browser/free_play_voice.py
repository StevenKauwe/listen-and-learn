"""Verify audible-source routing and sung pitch at the real Free Play entry point."""
import functools
import http.server
import os
import threading

from playwright.sync_api import expect, sync_playwright

# Observe real scheduled Web Audio nodes rather than substituting mock audio.
# At each pitch, measure normalized periodicity before delayed vibrato.
CAPTURE = """() => {
  window.starts = [];
  const osc = OscillatorNode.prototype.start;
  OscillatorNode.prototype.start = function (...args) {
    window.starts.push({kind: 'bell'});
    return osc.apply(this, args);
  };
  const voice = AudioBufferSourceNode.prototype.start;
  AudioBufferSourceNode.prototype.start = function (...args) {
    const b = this.buffer;
    if (b && b.duration > 0.2) {
      const x = b.getChannelData(0);
      const sr = b.sampleRate;
      const from = Math.floor(0.135 * sr);
      const to = Math.floor(0.23 * sr);
      const scores = Array.from({length: 13}, (_, i) => {
        const lag = Math.round(sr / (440 * 2 ** ((60 + i - 69) / 12)));
        let xx = 0, yy = 0, xy = 0;
        for (let j = from; j < to; j++) {
          xx += x[j] ** 2;
          yy += x[j + lag] ** 2;
          xy += x[j] * x[j + lag];
        }
        return xy / Math.sqrt(xx * yy);
      });
      window.starts.push({
        kind: 'voice',
        midi: 60 + scores.indexOf(Math.max(...scores)),
        strength: Math.max(...scores),
        running: this.context.state === 'running',
      });
    }
    return voice.apply(this, args);
  };
}"""

def play_page(context, url):
    p = context.new_page()
    p.goto(url + "#play", wait_until="domcontentloaded")
    p.wait_for_function("document.body.dataset.route === 'play'")
    return p


def open_settings(p):
    p.locator('[data-hold="gear"]').press("Enter")
    p.locator("#sheet").wait_for(state="visible")


def assert_preferences(browser, url):
    # These profiles are local to the loopback test, not the caller's
    # browser. Only persistence is at issue, not which app version is cached.
    options = dict(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
    with browser.new_context(**options) as c:
        stale = play_page(c, url)
        choosing = play_page(c, url)
        choosing.get_by_role("button", name="Voice", exact=True).tap()
        open_settings(stale)
        slider = stale.locator("#s-volume")
        slider.press("Home")
        for _ in range(7):
            slider.press("ArrowRight")
        expect(slider).to_have_value("35")
        stale.get_by_role("button", name="Done", exact=True).tap()

        fresh = play_page(c, url)
        expect(fresh.get_by_role("button", name="Voice", exact=True)).to_have_attribute("aria-pressed", "true")
        open_settings(fresh)
        expect(fresh.locator("#s-volume")).to_have_value("35")

    with browser.new_context(**options) as c:
        # This is the serialized preference from the inline-only release.
        legacy = c.new_page()
        legacy.add_init_script(
            'localStorage.setItem("listen-learn-settings", "v=2\\nvolume=0.35\\nplay_voice=1\\n");'
        )
        legacy.goto(url + "#play", wait_until="domcontentloaded")
        expect(legacy.get_by_role("button", name="Voice", exact=True)).to_have_attribute("aria-pressed", "true")
        expect(play_page(c, url).get_by_role("button", name="Voice", exact=True)).to_have_attribute(
            "aria-pressed", "true"
        )
        legacy.get_by_role("button", name="Bells", exact=True).tap()
        fresh = play_page(c, url)
        expect(fresh.get_by_role("button", name="Bells", exact=True)).to_have_attribute("aria-pressed", "true")
        open_settings(fresh)
        expect(fresh.locator("#s-volume")).to_have_value("35")
        fresh.get_by_role("button", name="Done", exact=True).tap()

        fresh.get_by_role("button", name="Voice", exact=True).tap()
        open_settings(fresh)
        fresh.get_by_role("button", name="Reset settings", exact=True).tap()
        fresh.get_by_role("button", name="Tap again to reset", exact=True).tap()
        after_reset = play_page(c, url)
        expect(after_reset.get_by_role("button", name="Bells", exact=True)).to_have_attribute("aria-pressed", "true")
        open_settings(after_reset)
        expect(after_reset.locator("#s-volume")).to_have_value("80")


with http.server.ThreadingHTTPServer(
    ("127.0.0.1", 0),
    functools.partial(http.server.SimpleHTTPRequestHandler, directory="dist"),
) as server, sync_playwright() as p:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = os.environ.get("LIVE_URL") or f"http://127.0.0.1:{server.server_port}/"
    engine = os.environ.get("BROWSER", "chromium")
    binary = os.environ.get("CHROME")
    browser = getattr(p, engine).launch(executable_path=binary, headless=True)
    page = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True)
    page.add_init_script(f"({CAPTURE})()")
    page.goto(url + "#play")
    group = page.get_by_role("group", name="Free play sound")
    bells = group.get_by_role("button", name="Bells")
    voice = group.get_by_role("button", name="Voice")
    first = page.locator("#stage [data-t='0'] .bar")
    second = page.locator("#stage [data-t='1'] .bar")
    high = page.locator("#stage [data-t='7'] .bar")
    for width, height in [(320, 568), (390, 844), (844, 390)]:
        page.set_viewport_size({"width": width, "height": height})
        assert group.bounding_box()["width"] <= width - 156
        assert page.locator("#stage").bounding_box()["height"] > 200
    page.set_viewport_size({"width": 390, "height": 844})
    assert bells.get_attribute("aria-pressed") == "true"
    first.click()
    page.wait_for_function("starts.some(n => n.kind === 'bell')")
    page.wait_for_function("document.body.dataset.audio === 'running'")
    first.click()  # Exclude the audio-context priming oscillator.
    assert {n["kind"] for n in page.evaluate("starts")} == {"bell"}
    page.evaluate("starts.length = 0")
    voice.tap()
    assert voice.get_attribute("aria-pressed") == "true"
    assert bells.get_attribute("aria-pressed") == "false"
    assert page.evaluate("starts.length") == 0
    first.tap()
    high.click()
    # The notes play at touch without a separate Play gesture and without
    # doubling the timbre with the old bell or the correct-answer chime.
    notes = page.evaluate("starts")
    assert [n["kind"] for n in notes] == ["voice", "voice"], notes
    assert [n["midi"] for n in notes] == [60, 72], notes
    assert all(n["strength"] > 0.90 and n["running"] for n in notes), notes

    # Mouse slide (no release between two bars).
    page.evaluate("starts.length = 0")
    a, b = first.bounding_box(), second.bounding_box()
    page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
    page.mouse.down()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    page.mouse.up()
    assert [n["midi"] for n in page.evaluate("starts")] == [60, 62]

    if engine == "chromium":
        # CDP dispatches actual touch events for two fingers on different bars.
        page.evaluate("starts.length = 0")
        client = page.context.new_cdp_session(page)
        client.send(
            "Input.dispatchTouchEvent",
            {
                "type": "touchStart",
                "touchPoints": [
                    {"x": r["x"] + r["width"] / 2, "y": r["y"] + r["height"] / 2, "id": i}
                    for i, r in enumerate([a, b])
                ],
            },
        )
        client.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        assert sorted(n["midi"] for n in page.evaluate("starts")) == [60, 62]

    page.reload()
    assert voice.get_attribute("aria-pressed") == "true"
    first.tap()  # Cold reload: the first tap itself must schedule the singer.
    page.wait_for_function("starts.some(n => n.kind === 'voice' && n.midi === 60)")
    page.evaluate("starts.length = 0")
    bells.focus()
    page.keyboard.press("Enter")
    assert bells.get_attribute("aria-pressed") == "true"
    first.click()
    assert {n["kind"] for n in page.evaluate("starts")} == {"bell"}
    page.goto(url + "#notes")
    page.wait_for_function("document.body.dataset.route === 'notes'")
    assert group.count() == 0
    assert page.get_attribute("body", "data-errors") in (None, "0")
    print(f"PASS {engine}: Bell/Voice, C4/C5, slide, persistence, keyboard, route isolation")

    if not os.environ.get("LIVE_URL"):
        assert_preferences(browser, url)
        print(f"PASS {engine}: stale settings saves, inline migration, explicit Bells, and reset")

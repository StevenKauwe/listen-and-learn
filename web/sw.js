// Offline support: network first, cached copy when the origin is unavailable. No app logic.
const C = "listen-learn-v1";
// The build adds this release's version to the code file names.
const FILES = ["./", "index.html", "listen_web.js", "listen_web_bg.wasm", "manifest.webmanifest", "icons/icon-192.png"];
// "reload" skips the browser's HTTP cache, so an older page is never saved
// next to this release's code.
const fresh = () => FILES.map((f) => new Request(f, { cache: "reload" }));
self.addEventListener("install", (e) => e.waitUntil(caches.open(C).then((c) => c.addAll(fresh())).then(() => self.skipWaiting())));
// CacheStorage is shared by every app on this origin, not scoped to this
// worker. Retire only our own older code files, from our own cache.
async function retire() {
  const keep = FILES.map((f) => new URL(f, self.registration.scope).href);
  const cache = await caches.open(C);
  const old = (await cache.keys()).filter((r) => /\/listen_web[^/]*$/.test(r.url) && !keep.includes(r.url));
  await Promise.all(old.map((r) => cache.delete(r)));
}
self.addEventListener("activate", (e) => e.waitUntil(retire().then(() => self.clients.claim())));
// Cache complete successful responses. Keep the existing opaque font
// caching: browsers don't expose a status for those cross-origin requests.
const usable = (r) => r && (r.status === 200 || r.type === "opaque");

async function cachedOr(request, fallback) {
  try {
    const cache = await caches.open(C);
    const cached = await cache.match(request, { ignoreSearch: true });
    if (usable(cached)) return cached;
  } catch {
    // A storage failure shouldn't replace the original network result.
  }
  return fallback;
}

self.addEventListener("fetch", (e) => {
  if (e.request.method !== "GET") return;
  const network = fetch(e.request);
  // Keep writes alive until finished without holding up the response.
  e.waitUntil(network.then((r) => {
    if (!usable(r)) return;
    const copy = r.clone();
    return caches.open(C).then((c) => c.put(e.request, copy));
  }).catch(() => {}));
  // 4xx too: a page from just before a release asks for code that is gone
  // from the server but still cached here.
  e.respondWith(network.then(
    (r) => r.status >= 400 ? cachedOr(e.request, r) : r,
    () => cachedOr(e.request, Response.error()),
  ));
});

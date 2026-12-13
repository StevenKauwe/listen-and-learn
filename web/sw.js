// Offline support: network first, cached copy when the origin is unavailable. No app logic.
const C = "listen-learn-v1";
const FILES = ["./", "index.html", "listen_web.js", "listen_web_bg.wasm", "manifest.webmanifest", "icons/icon-192.png"];
self.addEventListener("install", (e) => e.waitUntil(caches.open(C).then((c) => c.addAll(FILES)).then(() => self.skipWaiting())));
// CacheStorage is shared by every app on this origin, not scoped to this
// worker. This release keeps the same cache name, so there's nothing to retire.
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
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
  e.respondWith(network.then(
    (r) => r.status >= 500 ? cachedOr(e.request, r) : r,
    () => cachedOr(e.request, Response.error()),
  ));
});

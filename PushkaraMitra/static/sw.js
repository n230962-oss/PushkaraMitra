// Bump CACHE whenever shipped files change so users never get stale code.
const CACHE = "pushkara-mitra-v1";
const CORE = ["/", "/static/style.css", "/static/app.js", "/static/maps.js", "/static/i18n.js", "/static/voice.js", "/static/vendor/leaflet/leaflet.js", "/static/vendor/leaflet/leaflet.css", "/static/manifest.json", "/static/icons/icon-192.png"];
const CDN = ["https://unpkg.com/leaflet@1.9.4/dist/leaflet.css", "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"];

self.addEventListener("install", e => {
  // allSettled: one unreachable file (e.g. CDN) must not block installation.
  e.waitUntil(caches.open(CACHE).then(c => Promise.allSettled(CORE.concat(CDN).map(u => c.add(u)))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const u = new URL(req.url);
  // Never cache live data, private photos or the worker itself.
  if (u.origin === location.origin && (u.pathname.startsWith("/api/") || u.pathname.startsWith("/uploads/") || u.pathname === "/sw.js")) return;

  if (u.origin === location.origin) {
    // Network first (always fresh when online), cached copy when offline.
    e.respondWith(
      fetch(req).then(r => {
        if (r.ok) { const copy = r.clone(); caches.open(CACHE).then(c => c.put(req, copy)); }
        return r;
      }).catch(() => caches.match(req).then(c => c || (req.mode === "navigate" ? caches.match("/") : Response.error())))
    );
  } else if (u.hostname === "unpkg.com" || u.hostname === "fonts.googleapis.com" || u.hostname === "fonts.gstatic.com") {
    // Libraries/fonts: cache first.
    e.respondWith(caches.match(req).then(c => c || fetch(req).then(r => {
      if (r.ok || r.type === "opaque") { const copy = r.clone(); caches.open(CACHE).then(x => x.put(req, copy)); }
      return r;
    })));
  }
});

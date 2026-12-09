// /dev/raid service worker: caches the app shell only, so the app opens at once (and offline shows the last shell).
// The API, the terminal socket and uploads always go to the network.
const CACHE = "devraid-shell-v3";
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const req = e.request, u = new URL(req.url);
  if (req.method !== "GET" || u.origin !== location.origin || u.pathname.includes("/api/")) return;
  const hashed = /-[A-Za-z0-9_-]{8}\.(js|css)$/.test(u.pathname);
  if (hashed) {                                    // content-hashed files never change: cache first
    e.respondWith(caches.match(req).then(hit => hit || fetch(req).then(r => {
      if (r.ok && r.type === "basic") { const c = r.clone(); caches.open(CACHE).then(x => x.put(req, c)); }
      return r;
    })));
    return;
  }
  e.respondWith(fetch(req).then(r => {             // the page itself: network first, so a new build shows at once
    if (r.ok && r.type === "basic") { const c = r.clone(); caches.open(CACHE).then(x => x.put(req, c)); }
    return r;
  }).catch(() => caches.match(req)));
});

// /dev/raid service worker: caches the app shell only, so the app opens at once (and offline shows the last shell).
// The API, the terminal socket and uploads always go to the network.
const CACHE = "devraid-shell-v5";
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const req = e.request, u = new URL(req.url);
  if (req.method !== "GET" || u.origin !== location.origin || u.pathname.includes("/api/")) return;
  const hashed = /-[A-Za-z0-9_-]{8}\.(js|css|woff2)$/.test(u.pathname);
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

// Web Push: the server sends EMPTY pushes (no payload encryption in a stdlib server), so on a push this worker asks
// /api/notifications what waits and shows it, with Approve / Deny buttons that answer straight from the notification.
const api = path => new URL("api/" + path, self.registration.scope).href;
self.addEventListener("push", e => {
  e.waitUntil((async () => {
    let items = [];
    try { items = (await (await fetch(api("notifications"), { credentials: "include" })).json()).items || []; } catch { /* offline */ }
    const open = new Set((await self.registration.getNotifications()).map(n => n.tag));
    const fresh = items.filter(n => !open.has(n.id));
    if (!fresh.length) return self.registration.showNotification("dev raid", { body: "Something waits for you", tag: "devraid" });
    for (const n of fresh.slice(-3)) {
      await self.registration.showNotification(n.title, { body: n.body, tag: n.id, data: { id: n.id },
        actions: (n.actions || []).map(a => ({ action: a, title: a === "approve" ? "Approve" : "Deny" })) });
    }
  })());
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  const id = e.notification.data?.id;
  if (id && (e.action === "approve" || e.action === "deny")) {
    e.waitUntil(fetch(api("notify-answer"), { method: "POST", credentials: "include",
      headers: { "Content-Type": "application/json", "X-Raid": "1" }, body: JSON.stringify({ id, ok: e.action === "approve" }) })
      .catch(() => {}));
    return;
  }
  e.waitUntil(self.clients.matchAll({ type: "window" }).then(cs => cs.length ? cs[0].focus() : self.clients.openWindow(self.registration.scope)));
});

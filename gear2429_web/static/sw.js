// Keeps the site's shell and the last answers on the phone, so a bin's contents can still be looked up with no signal in a pit.
// Changes (taking parts, scanning bins) need the network: they are refused offline rather than queued, so two phones never disagree.
const SHELL = "gear2429-shell-v1";
const DATA = "gear2429-data-v1";
const FILES = ["/", "/static/app.js", "/static/app.css", "/static/jsQR.js", "/static/manifest.json"];

self.addEventListener("install", (e) => e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES)).then(() => self.skipWaiting())));
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  // the Help page's video and PDFs go straight to the network: an iPhone plays video with Range requests, which a service worker
  // answering from its cache breaks (and an 8 MB video does not belong in the offline cache)
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/guide/")) return;
  const bucket = url.pathname.startsWith("/api/") ? DATA : SHELL;
  e.respondWith(
    fetch(e.request).then((r) => {
      if (r.ok) { const copy = r.clone(); caches.open(bucket).then((c) => c.put(e.request, copy)); }
      return r;
    }).catch(() => caches.match(e.request).then((r) => r || new Response('{"detail":"offline"}', { status: 503, headers: { "Content-Type": "application/json" } })))
  );
});

// Keeps the site's shell and the last API answers on the phone, so a scouter can open the form and record matches with no signal.
// Submissions themselves are queued by app.js (IndexedDB) and sent when the network is back, or handed over by QR.
const SHELL = "scout2429-shell-v2";
const DATA = "scout2429-data-v1";
const FILES = ["/", "/static/app.js", "/static/app.css", "/static/manifest.json", "/static/qrcode.js", "/static/jsQR.js",
               "/static/blockhead-64.png", "/static/blockhead-96.png", "/static/blockhead-192.png"];

self.addEventListener("install", (e) => e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES)).then(() => self.skipWaiting())));
// drop older shell caches (never the data cache)
self.addEventListener("activate", (e) => e.waitUntil(
  caches.keys().then((ks) => Promise.all(ks.filter((k) => k.startsWith("scout2429-shell-") && k !== SHELL).map((k) => caches.delete(k))))
    .then(() => self.clients.claim())));

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  // network first (fresh data when there is signal), the cache when there is not
  const bucket = url.pathname.startsWith("/api/") ? DATA : SHELL;
  // the page asks for app.js?v=<hash>; on a phone's first visit only the plain /static/app.js (cached at install) exists, so a static
  // file falls back to any cached copy whatever its ?v= (API answers must match exactly: their query is part of the question)
  const fallback = { ignoreSearch: url.pathname.startsWith("/static/") };
  e.respondWith(
    fetch(e.request).then((r) => {
      if (r.ok) { const copy = r.clone(); caches.open(bucket).then((c) => c.put(e.request, copy)); }
      return r;
    }).catch(() => caches.match(e.request, fallback).then((r) => r || new Response('{"detail":"offline"}', { status: 503, headers: { "Content-Type": "application/json" } })))
  );
});

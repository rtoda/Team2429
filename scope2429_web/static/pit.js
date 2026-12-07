"use strict";
// The pit display: plays the newest (by log time) processed Important match full-screen on a loop, with sound.  Each video is downloaded once and kept in the browser's
// Cache Storage, so looping, reloading and rebooting use no bandwidth and it keeps playing when the internet drops.  Every minute it asks the
// server for the last 10 matches (a few hundred bytes); a newer one starts after the current loop.  Tap or move the mouse for the buttons.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const POLL_MS = 60000, BAR_MS = 12000, PICK_HOLD_MS = 180000, CACHE = "pit-videos-v1";
const video = $("v");
let newestId = null;                                                          // the newest-by-log-time match at the last refresh
let items = [], current = null, shownV = 0, blobUrl = "", pending = null, pickedAt = 0, lastTime = 0, offline = false, busy = false;
const saved = new Set();                                                      // cache keys known to be stored

const keyOf = (m) => `/api/logs/${m.id}/video?local=1&v=${m.v}`;
const setStatus = (t) => { $("status").textContent = t || ""; };

async function cacheStore() { try { return "caches" in window ? await caches.open(CACHE) : null; } catch (e) { return null; } }

// make sure the video is stored; says where to play it from
async function ensure(m) {
  const store = await cacheStore(), key = keyOf(m);
  if (!store) return { url: m.local ? key : `/api/logs/${m.id}/video`, cached: false };
  if (!(await store.match(key))) {
    setStatus(`Downloading ${m.match_info} (${Math.round(m.bytes / 1e6) || "?"} MB)…`);
    const r = await fetch(key);
    if (!r.ok) throw new Error("download " + r.status);
    await store.put(key, r);
    setStatus("");
  }
  saved.add(key);
  return { key, cached: true };
}

// sound is on by default; a browser may refuse to autoplay with sound until someone touches the page, so then play muted and unmute on the first touch
// (the Pi's Chromium kiosk avoids this with --autoplay-policy=no-user-gesture-required)
function setMuteIcon() { $("mute").innerHTML = video.muted ? "&#128263;" : "&#128266;"; }
let wantSound = true;
async function startPlayback() {
  video.muted = !wantSound;
  try { await video.play(); } catch (e) {
    if (!video.muted) { video.muted = true; await video.play().catch(() => {}); }
  }
  setMuteIcon();
}
function unmuteOnTouch() { if (wantSound && video.muted) { video.muted = false; setMuteIcon(); } }
["pointerdown", "keydown"].forEach((ev) => document.addEventListener(ev, unmuteOnTouch, { passive: true }));

async function play(m) {
  if (busy) return;
  busy = true;
  try {
    const got = await ensure(m);
    let src = got.url;
    if (got.cached) {
      const blob = await (await (await cacheStore()).match(got.key)).blob();
      src = URL.createObjectURL(blob);
    }
    const old = blobUrl;
    blobUrl = got.cached ? src : "";
    video.src = src;
    await startPlayback();
    if (old) URL.revokeObjectURL(old);
    current = m.id; shownV = m.v; pending = null; lastTime = 0;
    setStatus(offline ? "offline: playing the saved video" : "");
  } catch (e) {
    setStatus("could not load " + m.match_info + " (will retry)");
  } finally { busy = false; draw(); }
}

function draw() {
  $("empty").hidden = items.length > 0;
  $("picks").innerHTML = items.map((m, i) => `<button data-id="${esc(m.id)}" class="${m.id === current ? "on" : ""} ${i === 0 ? "new" : ""} ${saved.has(keyOf(m)) ? "saved" : ""}" title="${esc(m.title)}">` +
    `${esc(m.match_info)}<small>${esc(m.event_label)}</small></button>`).join("");
}

async function prune() {                                                      // keep only the videos in the list
  const store = await cacheStore();
  if (!store) return;
  const keep = new Set(items.map(keyOf));
  for (const req of await store.keys()) {
    const u = new URL(req.url), k = u.pathname + u.search;
    if (keep.has(k)) saved.add(k); else { await store.delete(req); saved.delete(k); }
  }
}

async function refresh() {
  try {
    const r = await fetch("/api/pit?limit=10", { cache: "no-store" });
    if (!r.ok) throw new Error(r.status);
    items = await r.json();
    if (offline) { offline = false; setStatus(""); }
  } catch (e) {
    offline = true; setStatus("offline: playing the saved video");
    return;
  }
  await prune();
  const newest = items[0];
  if (!newest) { current = null; video.removeAttribute("src"); video.load(); draw(); return; }
  const cur = items.find((m) => m.id === current);
  const holding = pickedAt && Date.now() - pickedAt < PICK_HOLD_MS;            // a visitor chose an older match a moment ago
  if (!cur) await play(newest);                                               // first start, or the playing match was removed
  else if (newest.id !== newestId && newest.id !== current) {                 // a match later in the log time than any seen: fetch it now, switch at the end of the loop
    pending = newest; pickedAt = 0;
    ensure(newest).then(draw).catch(() => {});
  } else if (cur.v !== shownV) pending = cur;                                 // the same match was rendered again
  else if (!holding && current !== newest.id) pending = newest;               // the hold is over: back to the newest
  newestId = newest.id;
  draw();
}

// switch at the end of a loop (the time jumps back); if the video is paused or stuck there is no loop to wait for
video.addEventListener("timeupdate", () => {
  if (pending && !busy && video.currentTime < lastTime - 1) play(pending);
  lastTime = video.currentTime;
});
setInterval(() => { if (pending && !busy && (video.paused || video.ended)) play(pending); }, 5000);
video.addEventListener("error", () => {
  const m = items.find((x) => x.id === current);
  if (m && !busy) setTimeout(() => play(m), 5000);
});

$("picks").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-id]");
  const m = b && items.find((x) => x.id === b.dataset.id);
  if (!m) return;
  pickedAt = m === items[0] ? 0 : Date.now();
  pending = null;
  play(m);
});

// the buttons appear on a touch, a mouse move or a key, and go away again
let barTimer = null;
function wake() {
  $("bar").classList.remove("hidden"); document.body.classList.add("active");
  clearTimeout(barTimer);
  barTimer = setTimeout(() => { $("bar").classList.add("hidden"); document.body.classList.remove("active"); }, BAR_MS);
}
["pointerdown", "pointermove", "keydown"].forEach((ev) => document.addEventListener(ev, wake, { passive: true }));
document.addEventListener("keydown", (e) => {                                 // 1 to 9 and 0: the n-th match
  const n = e.key === "0" ? 10 : Number(e.key);
  if (n >= 1 && n <= 10 && items[n - 1]) { pickedAt = n === 1 ? 0 : Date.now(); pending = null; play(items[n - 1]); }
});
$("mute").addEventListener("click", (e) => { e.stopPropagation(); wantSound = video.muted; video.muted = !wantSound; setMuteIcon(); });
$("full").addEventListener("click", () => { if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(() => {}); });

refresh();
setInterval(refresh, POLL_MS);

"use strict";
// Scout2429: one page, hash-routed (#teams, #team/254, #matches, #brief/<key>, #plan, #scout[/<key>/<color>], #pit, #picks, #settings).
// Forms are generated from /api/schema, so a new season only edits scout_web/scoring.py.

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const LS = {
  get(k, d) { try { const v = localStorage.getItem("s2429." + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem("s2429." + k, JSON.stringify(v)); } catch (e) { /* private mode: settings just are not kept */ } },
};
const ROLE_LABEL = { offense: "Offense", auto: "Auto", climb: "Climb", feed: "Feed", defense: "Defense", driving: "Driving" };
let CFG = { team: 2429, event: "" }, SCHEMA = null;
const ev = () => LS.get("event", "") || CFG.event;
const us = () => Number(LS.get("team", 0)) || CFG.team;
const view = () => $("#view");

async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: { "Content-Type": "application/json", "X-Scout-Code": LS.get("code", ""), ...(opts.headers || {}) } });
  const ct = r.headers.get("content-type") || "";
  const body = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) { const e = new Error((body && body.detail) || `HTTP ${r.status}`); e.status = r.status; throw e; }
  return body;
}
function toast(msg, ms = 2200) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.appendChild(t);
  setTimeout(() => t.remove(), ms);
}
function heat(v) { return v == null ? "" : v >= 67 ? "h2" : v >= 34 ? "h1" : "h0"; }
function roleCell(p, r) {
  const v = p.roles[r], n = (p.evidence[r] || []).length;
  return `<td class="heat ${heat(v)}" title="${esc((p.evidence[r] || []).join(", ") || "no evidence")}">${v == null ? "&ndash;" : Math.round(v)}<span class="ev">${n ? "•".repeat(n) : ""}</span></td>`;
}
function teamLink(t) { return `<a href="#team/${t}" class="${t === us() ? "us" : ""}">${t}</a>`; }
function teamsLinks(ts, cls) { return `<span class="${cls}">${ts.map(teamLink).join(" ")}</span>`; }
const fmt = (x, d = 0) => (x == null ? "–" : Number(x).toFixed(d));
const pct = (x) => (x == null ? "–" : Math.round(x * 100) + "%");
const when = (t) => (t ? new Date(t * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" }) : "");
function needEvent() {
  if (ev()) return false;
  view().innerHTML = `<div class="panel"><h1>Pick an event</h1><p>Set the event key (for example <code>2027cacha</code>) in <a href="#settings">Settings</a>.</p></div>`;
  return true;
}
function stale(list, substitute) {
  const b = $("#stale");
  const msgs = [];
  if (substitute) msgs.push("Statbotics is unreachable: the schedule and results are The Blue Alliance's, and each team's strength (EPA) is match13's expected points.");
  const rest = (list || []).filter((x) => !(substitute && x === "statbotics"));
  if (rest.length) msgs.push(`No connection to ${rest.join(", ")}: showing the last saved data.`);
  b.hidden = !msgs.length;
  b.textContent = msgs.join(" ");
}

// ------------------------------------------------------------------------------------------------------------------ offline queue
// Every form submission is saved on the phone first and removed only once the server has it, so a dead venue wifi loses nothing.
// It lives in IndexedDB (room for hundreds of pit photos; localStorage holds ~5 MB and silently filled up with photos before).  If
// saving fails the scout is told at once and the form is kept.  A submission the server refuses goes to "not sent" instead of being
// dropped, so it can still be handed over by QR or file.  The server keys rows on (event, match, team, scouter): sending twice is harmless.
const QDB = (() => {
  let dbp = null;
  const open = () => dbp || (dbp = new Promise((ok, bad) => {
    if (!window.indexedDB) { bad(new Error("no IndexedDB")); return; }
    const r = indexedDB.open("scout2429", 1);
    r.onupgradeneeded = () => ["queue", "failed"].forEach((s) => { if (!r.result.objectStoreNames.contains(s)) r.result.createObjectStore(s, { keyPath: "id" }); });
    r.onsuccess = () => ok(r.result); r.onerror = () => bad(r.error); r.onblocked = () => bad(new Error("storage blocked by another tab"));
  }).catch((e) => { dbp = null; throw e; }));
  const tx = async (store, mode, fn) => {
    const db = await open();
    return new Promise((ok, bad) => {
      const t = db.transaction(store, mode), req = fn(t.objectStore(store));
      t.oncomplete = () => ok(req.result); t.onerror = () => bad(t.error); t.onabort = () => bad(t.error || new Error("not saved"));
    });
  };
  return { put: (s, item) => tx(s, "readwrite", (o) => o.put(item)), del: (s, id) => tx(s, "readwrite", (o) => o.delete(id)),
           all: (s) => tx(s, "readonly", (o) => o.getAll()), count: (s) => tx(s, "readonly", (o) => o.count()) };
})();
const LSQ = {                                          // only where IndexedDB is missing; unlike LS.set it throws when full
  get: (s) => { try { return JSON.parse(localStorage.getItem("s2429.q." + s) || "[]"); } catch (e) { return []; } },
  setAll: (s, a) => localStorage.setItem("s2429.q." + s, JSON.stringify(a)),
  async put(s, item) { this.setAll(s, [...this.get(s).filter((x) => x.id !== item.id), item]); },
  async del(s, id) { this.setAll(s, this.get(s).filter((x) => x.id !== id)); },
  async all(s) { return this.get(s); },
  async count(s) { return this.get(s).length; },
};
let QB = null;
async function qb() {
  if (!QB) { try { await QDB.count("queue"); QB = QDB; } catch (e) { QB = LSQ; } }
  return QB;
}
const newId = () => Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 8);
const byTime = (a, b) => a.at - b.at;
async function queued(store = "queue") { return (await (await qb()).all(store)).sort(byTime); }
// Saved on the phone, or the scout is told it was NOT and the form stays on screen.  Returns whether it was saved.
async function enqueue(path, body, { send = true } = {}) {
  try { await (await qb()).put("queue", { id: newId(), path, body, at: Date.now() }); }
  catch (e) {
    alert(`NOT SAVED on this phone (${e.name || e.message}).\n\nThe phone's storage for this site is full or blocked. ` +
          `Hand your waiting submissions to your lead (Settings > On this phone > Hand over by QR), then submit again.`);
    return false;
  }
  showQueue(); if (send) flush();
  return true;
}
async function showQueue() {
  let n = { wait: 0, failed: 0 };
  try { const b = await qb(); n = { wait: await b.count("queue"), failed: await b.count("failed") }; } catch (e) { /* unreadable: show nothing */ }
  const c = $("#queue-chip");
  c.hidden = !(n.wait || n.failed);
  c.textContent = [n.wait ? `${n.wait} waiting to send` : "", n.failed ? `${n.failed} not sent` : ""].filter(Boolean).join(" · ");
  return n;
}
// One send at a time. A call while one is running asks for another pass (so a submission added meanwhile goes out now, not in 30 s),
// and every caller gets a promise that settles when the queue has been worked through.
let flushing = false, flushAgain = false, flushP = null;
function flush() {
  if (flushP) { flushAgain = true; return flushP; }
  flushing = true;
  flushP = (async () => {
    try { do { flushAgain = false; await flushOnce(); } while (flushAgain); }
    finally { flushing = false; flushP = null; showQueue(); }
  })();
  return flushP;
}
async function flushOnce() {
  try {
    const b = await qb();
    for (const item of await queued()) {
      try { await api(item.path, { method: "POST", body: JSON.stringify(item.body) }); }
      catch (e) {
        if (e.status === 403 || e.status === 429) { toast(e.status === 429 ? e.message : "Scout code missing or wrong: see Settings", 4000); break; }
        if (!(e.status && e.status < 500)) break;                       // offline / server down: keep it and the ones after it
        await b.put("failed", { ...item, error: e.message, failed_at: Date.now() });   // refused: keep it, never drop it
        toast(`Refused: ${e.message}. Kept in Settings.`, 5000);
      }
      await b.del("queue", item.id);
    }
  } catch (e) { /* storage unreadable: try again next time */ }
}
window.addEventListener("online", flush);
setInterval(flush, 30000);
async function migrateOldQueue() {                     // submissions saved by the earlier localStorage-only version
  const old = LS.get("queue", null);
  if (!Array.isArray(old) || !old.length) return;
  const b = await qb();
  for (const q of old) await b.put("queue", { id: "old-" + newId(), path: q.path, body: q.body, at: q.at || Date.now() });
  localStorage.removeItem("s2429.queue");
}

// ------------------------------------------------------------------------------------------------------------------ hand-over
// For a phone with no signal: it shows its waiting submissions as QR codes (cycling through the parts), and the scouting lead's phone
// scans them, adds them to its own queue and sends them.  Or as a file, for AirDrop / Nearby Share / a cable.  Photos are too big for
// QR: they stay on the phone (or go in the file).  Each part reads "S2429|<handover id>|<part>|<parts>|<data>", in any order.
const HANDOVER_PATHS = new Set(["/api/scout", "/api/pit", "/api/photo"]);
const QR_CHUNK = 500;                                  // characters per code: a version ~13 code (69 x 69), easy to scan off a phone screen
const b64 = (u8) => { let s = ""; for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode(...u8.subarray(i, i + 0x8000)); return btoa(s); };
const unb64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
async function pack(text) {                            // "z" + deflated base64 where the browser can, else "j" + plain base64
  const raw = new TextEncoder().encode(text);
  if (window.CompressionStream) {
    const z = new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new CompressionStream("deflate-raw"))).arrayBuffer());
    return "z" + b64(z);
  }
  return "j" + b64(raw);
}
async function unpack(s) {
  const bytes = unb64(s.slice(1));
  if (s[0] === "j") return new TextDecoder().decode(bytes);
  if (!window.DecompressionStream) throw new Error("this phone's browser is too old to unpack it: update it, or use the file");
  return new TextDecoder().decode(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate-raw"))).arrayBuffer());
}
async function handoverItems(withPhotos) {             // everything still on this phone: waiting first, then refused ones
  return [...await queued("queue"), ...await queued("failed")]
    .filter((q) => HANDOVER_PATHS.has(q.path) && (withPhotos || q.path !== "/api/photo"))
    .map((q) => ({ id: q.id, path: q.path, body: q.body, at: q.at }));
}
const handoverDoc = (items) => ({ kind: "scout2429-handover", v: 1, from: LS.get("scouter", ""), event: ev(), at: Date.now(), items });
function itemLabel(q) {
  const b = q.body || {};
  return q.path === "/api/scout" ? `${String(b.match_key || "").split("_")[1] || "?"} ${b.mode === "robot" ? "robot" : "alliance"} ${(b.entries || []).map((e) => e.team).join(" ")}`
    : q.path === "/api/pit" ? `pit ${b.team}` : q.path === "/api/photo" ? `photo ${b.team}` : q.path;
}
// The lead's side: add received submissions to this phone's queue (skipping ones already received), then send them.
async function receiveHandover(doc) {
  if (!doc || doc.kind !== "scout2429-handover" || doc.v !== 1 || !Array.isArray(doc.items)) throw new Error("not a Scout2429 hand-over");
  const seen = new Set(LS.get("received", []));
  let added = 0, dup = 0;
  for (const q of doc.items) {
    if (!HANDOVER_PATHS.has(q.path) || !q.body || typeof q.body !== "object") continue;
    if (q.id && seen.has(q.id)) { dup++; continue; }
    if (!(await enqueue(q.path, q.body, { send: false }))) break;
    if (q.id) seen.add(q.id);
    added++;
  }
  LS.set("received", [...seen].slice(-2000));
  flush();
  return { added, dup, from: doc.from || "a scout" };
}

const QRBOX = { timer: null, stream: null, detector: null, rx: null };
function qrBoxOpen(title) {
  $("#qrtitle").textContent = title; $("#qrimg").innerHTML = ""; $("#qrmsg").textContent = ""; $("#qrbtns").innerHTML = "";
  $("#qrvideo").hidden = true; $("#qrbox").hidden = false;
}
function qrBoxClose() {
  clearInterval(QRBOX.timer); QRBOX.timer = null;
  if (QRBOX.stream) QRBOX.stream.getTracks().forEach((t) => t.stop());
  QRBOX.stream = null; QRBOX.rx = null; $("#qrbox").hidden = true;
  if ((location.hash.slice(1) || "").startsWith("settings")) viewSettings();
}
function qrSvg(text) {
  const q = qrcode(0, "L"); q.addData(text, "Byte"); q.make();
  return q.createSvgTag({ cellSize: 4, margin: 4, scalable: true });
}
async function showHandoverQr() {
  const items = await handoverItems(false);
  const photos = (await handoverItems(true)).length - items.length;
  if (!items.length) { toast(photos ? "Only photos are waiting: they are too big for QR. Use Save as file, or wait for signal." : "Nothing waiting on this phone"); return; }
  const data = await pack(JSON.stringify(handoverDoc(items)));
  const sid = Math.random().toString(36).slice(2, 7), n = Math.ceil(data.length / QR_CHUNK);
  const parts = Array.from({ length: n }, (_, i) => `S2429|${sid}|${i + 1}|${n}|${data.slice(i * QR_CHUNK, (i + 1) * QR_CHUNK)}`);
  qrBoxOpen(`Hand over ${items.length} submission${items.length > 1 ? "s" : ""}`);
  let i = 0, paused = false;
  const draw = () => {
    $("#qrimg").innerHTML = qrSvg(parts[i]);
    $("#qrmsg").innerHTML = `${n > 1 ? `<b>Part ${i + 1} of ${n}</b>: the parts cycle by themselves; the lead keeps the camera on until all are in. ` : ""}` +
      `Your lead opens <b>Settings &gt; Receive</b> and scans this. Turn the screen brightness up.` +
      (photos ? `<br><span class="dim">${photos} photo${photos > 1 ? "s" : ""} stay${photos > 1 ? "" : "s"} on this phone (too big for QR): Save as file, or send them with signal.</span>` : "");
  };
  draw();
  if (n > 1) QRBOX.timer = setInterval(() => { if (!paused) { i = (i + 1) % n; draw(); } }, 900);
  $("#qrbtns").innerHTML = `${n > 1 ? `<button id="qrpause">Pause</button><button id="qrnext">Next part</button>` : ""}
    <button id="qrdone" class="primary">My lead has them all</button>`;
  if (n > 1) {
    $("#qrpause").onclick = (e) => { paused = !paused; e.target.textContent = paused ? "Resume" : "Pause"; };
    $("#qrnext").onclick = () => { i = (i + 1) % n; draw(); };
  }
  $("#qrdone").onclick = async () => {
    if (!confirm(`Remove these ${items.length} submissions from this phone?\n\nOnly do this once your lead's phone says it received them.`)) return;
    const b = await qb();
    for (const q of items) { await b.del("queue", q.id); await b.del("failed", q.id); }
    toast("Removed: your lead's phone will send them"); qrBoxClose(); showQueue();
  };
}
async function saveHandoverFile() {
  const items = await handoverItems(true);
  if (!items.length) { toast("Nothing waiting on this phone"); return; }
  const who = (LS.get("scouter", "") || "scout").replace(/[^\w-]+/g, "_");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(handoverDoc(items))], { type: "application/json" }));
  a.download = `scout2429_handover_${who}_${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "")}.json`; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  toast(`Saved ${items.length} submission${items.length === 1 ? "" : "s"} as a file. ${items.length === 1 ? "It also stays" : "They also stay"} on this phone until sent.`, 4000);
}
async function scanHandover() {
  qrBoxOpen("Receive a hand-over");
  QRBOX.rx = { sid: null, n: 0, parts: {} };
  $("#qrbtns").innerHTML = `<button id="qrstop">Stop</button>`;
  $("#qrstop").onclick = qrBoxClose;
  const msg = (h) => { $("#qrmsg").innerHTML = h; };
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { msg("No camera access here (the site needs https). Ask the scout to use <b>Save as file</b> instead."); return; }
  const v = $("#qrvideo"); v.hidden = false;
  msg("Point the camera at the scout's hand-over code.");
  try {
    QRBOX.stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
    v.srcObject = QRBOX.stream; await v.play();
  } catch (e) { v.hidden = true; msg(`No camera access (${esc(e.message)}): allow the camera, or use <b>Load a file</b>.`); return; }
  QRBOX.detector = "BarcodeDetector" in window ? new BarcodeDetector({ formats: ["qr_code"] }) : null;
  const cv = $("#qrcanvas"), ctx = cv.getContext("2d", { willReadFrequently: true });
  const tick = async () => {
    if (!QRBOX.stream) return;
    let text = null;
    try {
      if (QRBOX.detector) { const c = await QRBOX.detector.detect(v); if (c.length) text = c[0].rawValue; }
      else if (window.jsQR && v.videoWidth) {
        const w = Math.min(800, v.videoWidth), h = Math.round(v.videoHeight * w / v.videoWidth);
        cv.width = w; cv.height = h; ctx.drawImage(v, 0, 0, w, h);
        const r = window.jsQR(ctx.getImageData(0, 0, w, h).data, w, h, { inversionAttempts: "dontInvert" });
        if (r) text = r.data;
      }
    } catch (e) { /* a frame it could not read */ }
    if (text && await takePart(text, msg)) return;
    if (QRBOX.stream) setTimeout(tick, 150);
  };
  tick();
}
async function takePart(text, msg) {                  // true once the hand-over is complete (or failed for good)
  const m = /^S2429\|(\w+)\|(\d+)\|(\d+)\|([\s\S]*)$/.exec(text);
  const rx = QRBOX.rx;
  if (!m || !rx) { if (!m) msg("That is not a Scout2429 hand-over code. Keep pointing at the scout's screen."); return false; }
  const [, sid, i, n, data] = m;
  if (rx.sid !== sid) { rx.sid = sid; rx.n = Number(n); rx.parts = {}; }
  if (!(i in rx.parts)) { rx.parts[i] = data; if (navigator.vibrate) navigator.vibrate(40); }
  const have = Object.keys(rx.parts).length;
  if (have < rx.n) { msg(`Got <b>${have} of ${rx.n}</b> parts. Keep the camera on the scout's screen.`); return false; }
  if (QRBOX.stream) QRBOX.stream.getTracks().forEach((t) => t.stop());
  QRBOX.stream = null; $("#qrvideo").hidden = true;
  try {
    const doc = JSON.parse(await unpack(Array.from({ length: rx.n }, (_, k) => rx.parts[k + 1]).join("")));
    const r = await receiveHandover(doc);
    msg(`<b>Received ${r.added} submission${r.added === 1 ? "" : "s"} from ${esc(r.from)}</b>${r.dup ? ` (${r.dup} already received)` : ""}. ` +
        `This phone sends them with its own code. Tell the scout they can tap <b>My lead has them all</b>.`);
  } catch (e) { msg(`Could not read the hand-over: ${esc(e.message)}. Try again, or use the file.`); }
  $("#qrbtns").innerHTML = `<button id="qrstop" class="primary">Done</button><button id="qragain">Scan another</button>`;
  $("#qrstop").onclick = qrBoxClose; $("#qragain").onclick = scanHandover;
  return true;
}

// ------------------------------------------------------------------------------------------------------------------ teams
let teamsSort = LS.get("sort", { key: "rank", dir: 1 });
// ------------------------------------------------------------------------------------------------------------------ strength charts
// Two small SVG charts above the team list: how strength is spread over the field (histogram), and where each team's points come from
// (auto vs teleop).  One series each, in the accent color; our team is named on the chart, never told apart by color alone.  Hover a
// bar or a dot for its numbers; a dot opens that team.  The team list below is the table view of the same numbers.
function niceStep(range, n) {
  const raw = Math.max(range, 1e-9) / n, p = 10 ** Math.floor(Math.log10(raw)), f = raw / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p;
}
const svgText = (x, y, t, a = "middle", cls = "ax") => `<text x="${x}" y="${y}" text-anchor="${a}" class="${cls}">${esc(t)}</text>`;
function histogramSvg(teams, label) {
  const vals = teams.map((p) => p.epa);
  const step = niceStep(Math.max(...vals) - Math.min(...vals), 10);
  const lo = Math.floor(Math.min(...vals) / step) * step, nb = Math.max(1, Math.ceil((Math.max(...vals) - lo) / step + 1e-9));
  const bins = Array.from({ length: nb }, (_, i) => ({ a: lo + i * step, b: lo + (i + 1) * step, ts: [] }));
  for (const p of teams) bins[Math.min(nb - 1, Math.floor((p.epa - lo) / step))].ts.push(p);
  const W = 520, H = 230, L = 30, R = 8, T = 12, B = 36, pw = W - L - R, ph = H - T - B;
  const top = Math.max(...bins.map((b) => b.ts.length)), yStep = niceStep(top, 4), yMax = Math.ceil(top / yStep) * yStep;
  const x = (v) => L + ((v - lo) / (nb * step)) * pw, y = (c) => T + ph - (c / yMax) * ph, bw = pw / nb;
  let s = "";
  for (let c = 0; c <= yMax; c += yStep) s += `<line x1="${L}" x2="${W - R}" y1="${y(c)}" y2="${y(c)}" class="grid"/>` + svgText(L - 5, y(c) + 4, c, "end");
  bins.forEach((b, i) => {
    const h = (b.ts.length / yMax) * ph, x0 = L + i * bw + 1, w = bw - 2, y0 = T + ph - h, r = Math.min(4, w / 2, h);
    const tip = `${fmt(b.a, 0)}–${fmt(b.b, 0)}: ${b.ts.length} team${b.ts.length === 1 ? "" : "s"}${b.ts.length ? " (" + b.ts.map((p) => p.team).join(", ") + ")" : ""}`;
    if (h > 0) s += `<path d="M${x0},${T + ph}V${y0 + r}Q${x0},${y0} ${x0 + r},${y0}H${x0 + w - r}Q${x0 + w},${y0} ${x0 + w},${y0 + r}V${T + ph}Z" class="bar"/>`;
    s += `<rect x="${L + i * bw}" y="${T}" width="${bw}" height="${ph}" class="hit" data-tip="${esc(tip)}"/>`;
  });
  const every = Math.max(1, Math.ceil(nb / 5));
  for (let i = 0; i <= nb; i += every) s += svgText(x(lo + i * step), T + ph + 15, fmt(lo + i * step, 0));
  s += `<line x1="${L}" x2="${W - R}" y1="${T + ph}" y2="${T + ph}" class="axis"/>`;             // the panel's heading names the measure
  const me = teams.find((p) => p.team === us());
  if (me) { const mx = x(me.epa); s += `<path d="M${mx},${T + ph + 2}l-5,8h10z" class="me"/>` + svgText(mx, T + ph + 29, `${us()}: ${fmt(me.epa, 1)}`, "middle", "melabel"); }
  return `<svg viewBox="0 0 ${W} ${H}" class="chart" role="img" aria-label="How many teams have each ${esc(label)}">${s}</svg>`;
}
function scatterSvg(teams, label) {
  const W = 520, H = 230, L = 34, R = 10, T = 12, B = 36, pw = W - L - R, ph = H - T - B;
  const xs = teams.map((p) => p.breakdown.teleop_points), ys = teams.map((p) => p.breakdown.auto_points);   // teleop across, auto up
  const xStep = niceStep(Math.max(...xs), 4), yStep = niceStep(Math.max(...ys), 4);
  const xMax = Math.ceil(Math.max(...xs) / xStep) * xStep || xStep, yMax = Math.ceil(Math.max(...ys) / yStep) * yStep || yStep;
  const xMin = Math.min(0, Math.floor(Math.min(...xs) / xStep) * xStep), yMin = Math.min(0, Math.floor(Math.min(...ys) / yStep) * yStep);
  const x = (v) => L + ((v - xMin) / (xMax - xMin)) * pw, y = (v) => T + ph - ((v - yMin) / (yMax - yMin)) * ph;
  let s = "";
  for (let v = yMin; v <= yMax + 1e-9; v += yStep) s += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="grid"/>` + svgText(L - 5, y(v) + 4, fmt(v, 0), "end");
  for (let v = xMin; v <= xMax + 1e-9; v += xStep) s += svgText(x(v), T + ph + 15, fmt(v, 0));
  s += `<line x1="${L}" x2="${W - R}" y1="${T + ph}" y2="${T + ph}" class="axis"/>` + svgText(L + pw / 2, H - 4, `Teleop points (${label})`);
  s += `<text transform="translate(10 ${T + ph / 2}) rotate(-90)" text-anchor="middle" class="ax">Auto points</text>`;
  const me = us(), order = [...teams].sort((a, b) => (a.team === me) - (b.team === me));          // ours drawn last, on top
  for (const p of order) {
    const cx = x(p.breakdown.teleop_points), cy = y(p.breakdown.auto_points), mine = p.team === me;
    const tip = `${p.team}${p.name ? " " + p.name : ""}: auto ${fmt(p.breakdown.auto_points, 1)}, teleop ${fmt(p.breakdown.teleop_points, 1)}`;
    s += `<a href="#team/${p.team}"><circle cx="${cx}" cy="${cy}" r="${mine ? 6.5 : 4.5}" class="${mine ? "me" : "dot"}"/>` +
      `<circle cx="${cx}" cy="${cy}" r="11" class="hit" data-tip="${esc(tip)}"/></a>`;
    if (mine) s += svgText(cx + 9, cy - 8, String(p.team), "start", "melabel");
  }
  return `<svg viewBox="0 0 ${W} ${H}" class="chart" role="img" aria-label="Each team's teleop points across, auto points up">${s}</svg>`;
}
function strengthPanel(d) {
  const st = d.strength || {}, prior = st.source === "prior";
  const label = prior ? `${st.measure || "EPA"} ${st.year}` : d.substitute ? "match13 xP" : "EPA";
  const withEpa = d.teams.filter((p) => p.epa != null);
  const both = withEpa.filter((p) => p.breakdown && p.breakdown.auto_points != null && p.breakdown.teleop_points != null);
  const note = prior ? `<div class="tip">Strength is <b>last season's (${st.year})</b> ${st.measure === "OPR" ? "best event OPR, from The Blue Alliance (Statbotics is down)" : "EPA"}
      until more than half the teams have one this season (${st.have} of ${st.of} so far). It shows who has been strong, not this year's robots; rookies have none.</div>` : "";
  if (withEpa.length < 3) return note + `<div class="panel dim small">No strength numbers yet for this event${prior ? "" : " (they come from Statbotics, or match13 when it stands in)"}.</div>`;
  return `${note}<div class="charts">
      <div class="panel"><h2 style="margin-top:0">How strong is the field? <span class="dim small">${esc(label)}, ${withEpa.length} teams</span></h2>${histogramSvg(withEpa, label)}</div>
      <div class="panel"><h2 style="margin-top:0">Teleop vs auto <span class="dim small">points per match</span></h2>
        ${both.length >= 3 ? scatterSvg(both, label) : '<p class="dim small">No auto / teleop split in this data.</p>'}</div>
    </div><div id="charttip" class="charttip" hidden></div>`;
}
function wireChartTips(root) {
  const tip = $("#charttip");
  if (!tip) return;
  root.querySelectorAll("[data-tip]").forEach((el) => {
    el.addEventListener("mouseenter", () => { tip.textContent = el.dataset.tip; tip.hidden = false; });
    el.addEventListener("mousemove", (e) => { tip.style.left = Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = e.clientY + 14 + "px"; });
    el.addEventListener("mouseleave", () => { tip.hidden = true; });
  });
}

async function viewTeams() {
  if (needEvent()) return;
  const d = await api(`/api/event/${ev()}/teams`);
  stale(d.stale, d.substitute);
  const roles = SCHEMA.roles;
  const epaLabel = (d.strength || {}).source === "prior" ? `${d.strength.measure || "EPA"} ${d.strength.year}` : d.substitute ? "xP" : "EPA";
  const cols = [["rank", "Rk"], ["team", "Team"], ["epa", epaLabel], ["trend_rel", "Trend"], ...roles.map((r) => ["role:" + r, ROLE_LABEL[r]]), ["seen", "Seen"]];
  const val = (p, k) => k.startsWith("role:") ? p.roles[k.slice(5)] : k === "seen" ? (p.scout.matches || 0) + (p.video.n || 0) : p[k];
  const draw = () => {
    const q = ($("#tf") || {}).value || "";
    const rows = d.teams.filter((p) => !q || String(p.team).includes(q) || p.name.toLowerCase().includes(q.toLowerCase()))
      .sort((a, b) => { const x = val(a, teamsSort.key), y = val(b, teamsSort.key); return ((x ?? -1e9) > (y ?? -1e9) ? 1 : (x ?? -1e9) < (y ?? -1e9) ? -1 : 0) * teamsSort.dir; });
    $("#tt").innerHTML = `<tr>${cols.map(([k, l]) => `<th data-k="${k}" class="${["epa", "trend_rel", "seen", "rank"].includes(k) ? "num" : ""}">${l}${teamsSort.key === k ? (teamsSort.dir > 0 ? " ▲" : " ▼") : ""}</th>`).join("")}<th>Notes</th></tr>` +
      rows.map((p) => `<tr><td class="num">${p.rank ?? ""}</td><td>${teamLink(p.team)} <span class="dim small hide-sm">${esc(p.name)}</span></td>
        <td class="num">${fmt(p.epa, 1)}</td><td class="num ${p.trend_rel > 0 ? "" : "dim"}" title="EPA change since the event started, minus the field's median change">${p.trend_rel == null ? "" : (p.trend_rel > 0 ? "+" : "") + fmt(p.trend_rel)}</td>
        ${roles.map((r) => roleCell(p, r)).join("")}<td class="num">${val(p, "seen")}</td>
        <td>${p.flags.map((f) => `<span class="flag ${f.startsWith("rising") || f.startsWith("supp") ? "good" : ""}">${esc(f)}</span>`).join("")}</td></tr>`).join("");
    $("#tt").querySelectorAll("th[data-k]").forEach((th) => th.onclick = () => {
      const k = th.dataset.k; teamsSort = { key: k, dir: teamsSort.key === k ? -teamsSort.dir : (k === "rank" || k === "team" ? 1 : -1) };
      LS.set("sort", teamsSort); draw();
    });
  };
  const i = d.info || {};
  view().innerHTML = `<h1>${esc(i.name || d.event)} <span class="dim small">${esc(i.status || "")}</span></h1>
    <div class="row small dim" style="margin-bottom:8px">${d.teams.length} teams · ${d.scouted_entries} scouting entries · ${d.video_entries} video analyses ·
      role scores are event percentiles; dots = sources behind each score (hover for which)</div>
    ${strengthPanel(d)}
    <div class="row" style="margin-bottom:8px"><input id="tf" type="text" placeholder="Filter team or name" autocomplete="off"></div>
    <div class="panel scroll" style="padding:4px"><table id="tt"></table></div>`;
  wireChartTips(view());
  $("#tf").oninput = draw;
  draw();
}

// ------------------------------------------------------------------------------------------------------------------ one team
async function viewTeam(t) {
  const d = await api(`/api/event/${ev()}/team/${t}`);
  const p = d.profile, bd = p.breakdown || {}, s = p.scout;
  const bdRows = [["Auto fuel", "auto_fuel"], ["Transition fuel", "transition_fuel"], ["1st shift fuel", "first_shift_fuel"], ["2nd shift fuel", "second_shift_fuel"],
    ["Endgame fuel", "endgame_fuel"], ["Auto tower", "auto_tower"], ["Endgame tower", "endgame_tower"]].filter(([, k]) => bd[k] != null);
  const maxv = Math.max(1, ...bdRows.map(([, k]) => bd[k]));
  const ch = (f, v) => f.type === "choice" ? f.options[v] : f.type === "multi" ? v.map((i) => f.options[i]).join(", ") : f.type === "bool" ? (v ? "yes" : "no") : v;
  view().innerHTML = `<h1>${p.team} <span class="dim">${esc(p.name)}</span></h1>
    <div class="row small" style="margin-bottom:10px">Rank ${p.rank ?? "–"} · ${esc(p.record)} · ${p.played} quals played · EPA ${fmt(p.epa, 1)}
      ${p.trend != null ? `(${p.trend >= 0 ? "+" : ""}${fmt(p.trend, 1)} since the event started)` : ""} · OPR ${fmt(p.opr, 1)}
      ${p.flags.map((f) => `<span class="flag">${esc(f)}</span>`).join("")}</div>
    <div class="grid">
      <div class="panel"><h2 style="margin-top:0">Roles (event percentile)</h2>
        ${SCHEMA.roles.map((r) => `<div class="row" style="margin:6px 0;flex-wrap:nowrap"><span style="width:70px">${ROLE_LABEL[r]}</span>
          <div class="bar" style="flex:1"><i style="width:${p.roles[r] ?? 0}%"></i></div><b style="width:30px;text-align:right">${p.roles[r] == null ? "–" : Math.round(p.roles[r])}</b>
          <span class="dim small" style="width:150px">${esc((p.evidence[r] || []).join(", ") || "no evidence")}</span></div>`).join("")}
        <div class="small dim">Defense impact (data only): ${p.impact ? `${p.impact.pts > 0 ? "opponents scored " + fmt(p.impact.pts, 1) + " pts below their EPA" : "no suppression"} over ${p.impact.n} alliances faced` : "–"}</div>
      </div>
      <div class="panel"><h2 style="margin-top:0">EPA breakdown (points per match)${p.epa_year ? ` <span class="dim small">${p.epa_year} season</span>` : ""}</h2>
        ${bdRows.map(([l, k]) => `<div class="row" style="margin:5px 0"><span style="width:120px">${l}</span><div class="bar" style="flex:1"><i style="width:${Math.max(0, bd[k]) / maxv * 100}%"></i></div><b style="width:40px;text-align:right">${fmt(bd[k], 1)}</b></div>`).join("")}
      </div>
      <div class="panel"><h2 style="margin-top:0">Our scouting (${s.n || 0} entries)</h2>
        ${s.n ? `<div class="kv"><span>Climb</span><span>best L${s.climb_best}, success ${pct(s.climb_rate)}, ${s.climb_fails} failed</span>
          <span>Auto climb</span><span>${pct(s.auto_climb_rate)}</span><span>Feeder</span><span>${pct(s.feeder_rate)} of matches</span>
          <span>Defender</span><span>${pct(s.defender_rate)} of matches</span><span>Broke down</span><span>${pct(s.breakdown_rate)}</span>
          <span>Super-scout</span><span>${Object.entries(p.bt).filter(([, v]) => v != null).map(([k, v]) => `${k} ${v > 0 ? "+" : ""}${v.toFixed(2)}`).join(", ") || "–"}</span></div>
          ${(s.notes || []).map((n) => `<div class="tip"><span class="dim small">${esc(n.match.split("_")[1])} · ${esc(n.scouter)}</span><br>${esc(n.text)}</div>`).join("")}`
          : `<p class="dim">Not scouted yet. <a href="#plan">Plan</a> says when it is worth it.</p>`}
      </div>
      <div class="panel"><h2 style="margin-top:0">Pit</h2>
        <img id="tph" class="robotphoto" hidden alt="robot photo">
        ${p.pit ? `<div class="kv">${SCHEMA.pit.filter((f) => p.pit[f.key] != null).map((f) => `<span>${esc(f.label)}</span><span>${esc(ch(f, p.pit[f.key]))}</span>`).join("")}</div>` : `<p class="dim">No pit visit. <a href="#pit/${p.team}">Add one</a>.</p>`}
        ${(p.pit_check || []).length ? `<h2>Pit vs field</h2>${p.pit_check.map((c) => `<div class="small" style="color:var(${c.level === "warn" ? "--warn" : c.level === "good" ? "--good" : "--ink"})">• ${esc(c.text)}</div>`).join("")}` : ""}
        ${p.video.n ? `<h2>Video analysis (${p.video.n} matches)</h2><div class="kv">${Object.entries(p.video).filter(([k]) => k !== "n").map(([k, v]) => `<span>${esc(k)}</span><span>${fmt(v, 2)}</span>`).join("")}</div>` : ""}
        ${p.official && p.official.climb != null ? `<h2>Official (TBA per robot)</h2><div class="kv"><span>Climb</span><span>mean level ${fmt(p.official.climb, 2)} over ${p.official.climb_n}</span></div>` : ""}
        ${d.note ? `<h2>Pick-list note</h2><p>${esc(d.note)}</p>` : ""}
      </div>
    </div>
    <h2>Matches</h2><div class="panel scroll"><table>
      ${d.matches.map((m) => `<tr><td><a href="#brief/${m.key}">${esc(m.name || m.key)}</a></td><td class="${m.color}">${m.color}</td>
        <td>with ${m.partners.map(teamLink).join(" ")}</td><td class="hide-sm">vs ${m.opponents.map(teamLink).join(" ")}</td>
        <td class="num">${m.score != null ? `<b class="${m.won ? "" : "dim"}">${m.score}–${m.opp_score}</b>` : `<span class="dim">${when(m.time)}</span>`}</td>
        <td>${m.video ? `<a href="https://youtu.be/${esc(m.video)}" target="_blank" rel="noopener">video</a>` : ""}</td>
        <td><a href="#scout/${m.key}/${m.color}">scout</a></td></tr>`).join("")}</table></div>`;
  if (p.photo) showPhoto(p.team, $("#tph"));
}

// ------------------------------------------------------------------------------------------------------------------ matches + brief
async function viewMatches() {
  if (needEvent()) return;
  const d = await api(`/api/event/${ev()}/matches`);
  stale(d.stale, d.substitute);
  let onlyUs = LS.get("onlyUs", true);
  const draw = () => {
    const rows = d.matches.filter((m) => !onlyUs || m.red.includes(us()) || m.blue.includes(us()));
    // Like match13: alliance-coloured teams, our row tinted by result, the winner's score green, the win bar from our side (or red's).
    $("#mt").innerHTML = `<tr><th>Match</th><th>Red</th><th>Blue</th><th class="num hide-sm">Pred</th><th class="hide-sm">Win prob</th><th class="num">Final</th><th></th></tr>` +
      rows.map((m) => {
        const side = m.red.includes(us()) ? "red" : m.blue.includes(us()) ? "blue" : null, played = m.red_score != null;
        const won = played && m.red_score !== m.blue_score ? (m.red_score > m.blue_score ? "red" : "blue") : null;
        const res = side && won ? (won === side ? "mwin" : "mloss") : "";
        const ours = m.red_win == null ? null : side === "blue" ? 1 - m.red_win : m.red_win;
        const sc = (c, v) => `<span class="${won === c ? "wscore" : c}">${v}</span>`;
        return `<tr class="${res}"><td><a href="#brief/${m.key}"><b>${esc(m.name || m.key)}</b></a></td>
      <td>${teamsLinks(m.red, "red")}</td><td>${teamsLinks(m.blue, "blue")}</td>
      <td class="num hide-sm dim">${m.red_pred != null ? `${fmt(m.red_pred)}–${fmt(m.blue_pred)}` : ""}</td>
      <td class="hide-sm">${ours != null ? `<div class="wbar ${side ? "" : "rb"}"><i style="width:${Math.round(ours * 100)}%"></i><span>${pct(ours)}</span></div>` : ""}</td>
      <td class="num">${played ? `${sc("red", m.red_score)}–${sc("blue", m.blue_score)}` : `<span class="dim">${when(m.time)}</span>`}</td>
      <td>${m.video ? `<a href="https://youtu.be/${esc(m.video)}" target="_blank" rel="noopener">▶</a>` : ""}</td></tr>`;
      }).join("") || `<tr><td class="dim">No matches yet.</td></tr>`;
  };
  view().innerHTML = `<h1>Matches</h1><label class="row" style="margin-bottom:8px"><input type="checkbox" id="ou" ${onlyUs ? "checked" : ""}> only ${us()}'s matches</label>
    <div class="panel scroll"><table id="mt"></table></div>`;
  $("#ou").onchange = (e) => { onlyUs = e.target.checked; LS.set("onlyUs", onlyUs); draw(); };
  draw();
}

async function viewBrief(key) {
  const b = await api(`/api/event/${ev()}/brief/${key}?team=${us()}`);
  const side = (c) => `<div class="panel robot ${c}"><h2 style="margin-top:0" class="${c}">${c.toUpperCase()}${b.ours === c ? " (us)" : ""}</h2>
    <table><tr><th>Team</th><th class="num">EPA</th><th class="num">Fuel</th>${SCHEMA.roles.map((r) => `<th>${ROLE_LABEL[r]}</th>`).join("")}</tr>
    ${b[c].map((x) => `<tr><td>${teamLink(x.team)}</td><td class="num">${fmt(x.epa)}</td><td class="num">${fmt(x.fuel)}</td>
      ${SCHEMA.roles.map((r) => `<td class="heat ${heat(x.roles[r])}">${x.roles[r] == null ? "–" : Math.round(x.roles[r])}</td>`).join("")}</tr>
      ${x.flags.length ? `<tr><td></td><td colspan="9">${x.flags.map((f) => `<span class="flag">${esc(f)}</span>`).join("")}</td></tr>` : ""}`).join("")}</table></div>`;
  const sb = b.statbotics, m13 = b.match13 || {}, r = b.result;
  view().innerHTML = `<h1>${esc(b.name || b.match)} <span class="dim small">${when(b.time)}</span></h1>
    <div class="panel"><div class="kv">
      <span>Statbotics</span><span><span class="red">${fmt(sb.red)}</span> – <span class="blue">${fmt(sb.blue)}</span>, red wins ${pct(sb.red_win)}</span>
      <span>match13</span><span>${m13.status === "ready" ? `<span class="red">${fmt(m13.red.score)}</span> – <span class="blue">${fmt(m13.blue.score)}</span>, red wins ${pct(m13.red.win)}` : esc(m13.message || "–")}</span>
      <span>RP odds</span><span>${["red", "blue"].map((c) => `<span class="${c}">${sb.rp[c].map((v) => pct(v)).join(" / ")}</span>`).join(" &nbsp; ")} <span class="dim small">(energized / supercharged / traversal)</span></span>
      ${r ? `<span>Result</span><span><b class="red">${r.red_score}</b> – <b class="blue">${r.blue_score}</b> ${b.video ? `<a href="https://youtu.be/${esc(b.video)}" target="_blank" rel="noopener">video</a>` : ""}</span>` : ""}
    </div>${b.tips.length ? `<h2>Strategy notes</h2>${b.tips.map((t) => `<div class="tip">${esc(t)}</div>`).join("")}` : ""}</div>
    <div class="grid">${side("red")}${side("blue")}</div>
    <div class="row"><a href="#scout/${b.match}/red"><button>Scout red</button></a><a href="#scout/${b.match}/blue"><button>Scout blue</button></a>
      ${b.ours ? `<a href="#strategy/${b.match}"><button class="primary">Strategy for this match</button></a>` : ""}</div>`;
}

// ------------------------------------------------------------------------------------------------------------------ plan
async function viewPlan() {
  if (needEvent()) return;
  const n = LS.get("scouters", 1), h = LS.get("horizon", 4);
  const d = await api(`/api/event/${ev()}/plan?scouters=${n}&horizon=${h}&team=${us()}`);
  view().innerHTML = `<h1>Scouting plan</h1>
    <p class="dim small">A super-scouter watches one alliance and ranks its three robots. This list puts your scouters on the alliances
      you know least about, weighted by strength, and counts robots in ${us()}'s next ${h} matches double.</p>
    <div class="row" style="margin-bottom:10px"><label>Scouters <input id="sn" type="number" min="1" max="6" value="${n}" style="width:60px"></label>
      <label>Our next <input id="sh" type="number" min="1" max="12" value="${h}" style="width:60px"> matches</label></div>
    <div class="panel scroll"><table><tr><th>Match</th><th>Red</th><th>Blue</th><th>Watch</th><th class="num">Value</th></tr>
    ${d.matches.map((m) => `<tr><td>${m.ours ? "<b>" : ""}${esc(m.name || m.match)}${m.ours ? "</b>" : ""} <span class="dim small">${when(m.time)}</span></td>
      <td>${teamsLinks(m.red, "red")}</td><td>${teamsLinks(m.blue, "blue")}</td>
      <td>${m.watch.map((c) => `<a href="#scout/${m.match}/${c}"><button class="${c}">${c}</button></a>`).join(" ")}</td>
      <td class="num dim">${fmt(m.value)}</td></tr>`).join("") || `<tr><td class="dim" colspan="5">No unplayed qualification matches.</td></tr>`}</table></div>
    <h2>Strong teams we have barely seen</h2><div class="panel">${d.unscouted_strong.map((x) => `${teamLink(x.team)} <span class="dim small">(${Math.round(x.overall)}, seen ${x.known})</span>`).join(" &nbsp; ") || "none"}</div>`;
  $("#sn").onchange = (e) => { LS.set("scouters", Number(e.target.value)); viewPlan(); };
  $("#sh").onchange = (e) => { LS.set("horizon", Number(e.target.value)); viewPlan(); };
}

// ------------------------------------------------------------------------------------------------------------------ the scouting form
function fieldHtml(f, val, id) {
  if (f.type === "text") return `<div class="field"><label>${esc(f.label)}</label><textarea data-id="${id}" data-k="${f.key}">${esc(val || "")}</textarea></div>`;
  const opts = f.type === "bool" ? ["No", "Yes"] : f.options;
  const on = (i) => f.type === "multi" ? (val || []).includes(i) : f.type === "bool" ? (val === true && i === 1) || (val === false && i === 0) : val === i;
  return `<div class="field"><label>${esc(f.label)}</label>${f.help ? `<div class="dim small" style="margin:-2px 0 4px">${esc(f.help)}</div>` : ""}
    <div class="opts">${opts.map((o, i) =>
    `<button type="button" class="${on(i) ? "on" : ""}" data-id="${id}" data-k="${f.key}" data-v="${i}" data-t="${f.type}">${esc(o)}</button>`).join("")}</div></div>`;
}
function bindForm(root, data, redraw) {
  root.querySelectorAll(".opts button[data-k]").forEach((b) => b.onclick = () => {
    const d = data[b.dataset.id], v = Number(b.dataset.v), k = b.dataset.k;
    if (b.dataset.t === "multi") {                               // tap all that apply
      const cur = d[k] || [];
      d[k] = cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v].sort();
      if (!d[k].length) d[k] = undefined;
    } else {
      const nv = b.dataset.t === "bool" ? v === 1 : v;
      d[k] = d[k] === nv ? undefined : nv;                       // a second tap clears it
    }
    redraw();
  });
  root.querySelectorAll("textarea").forEach((t) => t.oninput = () => { data[t.dataset.id][t.dataset.k] = t.value; });
}

async function viewScout(key, color) {
  if (needEvent()) return;
  const d = await api(`/api/event/${ev()}/matches`);
  const ms = d.matches;
  const next = ms.find((m) => m.status !== "Completed") || ms[ms.length - 1];
  const st = { mode: LS.get("mode", "alliance"), key: key || (next && next.key), color: color || "red", robot: null, data: {}, ranks: {} };
  // a scouter on the crew roster is handed their assignment instead of choosing one; submissions still in the phone's queue count as done
  let mine = [];
  const doneHere = new Set(LS.get("done:" + ev(), []));
  const loadMine = async () => {
    const who = LS.get("scouter", "");
    if (!who) return;
    try {
      const r = await api(`/api/event/${ev()}/my?name=${encodeURIComponent(who)}`);
      mine = r.on_roster ? r.next.filter((a) => !doneHere.has(a.match)) : [];
    } catch (e) { /* offline: the scouter picks the match by hand */ }
  };
  const applyNext = () => {
    const a = mine.find((x) => x.slot !== "break");
    if (!a) return;
    st.key = a.match; st.color = a.color; st.mode = a.slot === "target" ? "robot" : "alliance"; st.robot = a.team || null;
  };
  const slotText = (a) => a.slot === "break" ? "break" : a.slot === "target" ? `follow ${a.team}` : a.slot === "check" ? `${a.color} (double-check)` : a.color;
  if (!key) { await loadMine(); applyNext(); }
  const draw = () => {
    const m = ms.find((x) => x.key === st.key);
    const teams = m ? m[st.color] : [];
    if (st.mode === "robot" && !teams.includes(st.robot)) st.robot = teams[0];
    const shown = st.mode === "alliance" ? teams : [st.robot].filter(Boolean);
    shown.forEach((t) => { st.data[t] = st.data[t] || {}; });
    const fields = SCHEMA.scout.filter((f) => st.mode === "robot" || f.alliance);
    const cur = mine.find((a) => a.match === st.key && a.slot !== "break");
    view().innerHTML = `<h1>Scout</h1>
      ${mine.length ? `<div class="panel"><b>Your rotation</b>
        ${mine[0].slot === "break" ? `<span class="small">: you are on break for ${esc(mine[0].name)}. Rest your eyes.</span>` : ""}
        <div class="row small" style="margin-top:6px">${mine.map((a) => `<span class="chip ${a.match === st.key && a.slot !== "break" ? "on" : ""}">${esc(a.name || a.match)} · ${esc(slotText(a))}</span>`).join("")}</div>
        ${cur && cur.slot === "target" ? `<p class="small" style="margin-bottom:0">Follow <b>${cur.team}</b> the whole match and fill in everything you can.</p>` : ""}
        ${cur && cur.slot === "check" ? `<p class="small" style="margin-bottom:0">Someone else is also on this alliance: rate it on your own, don't compare notes.</p>` : ""}</div>` : ""}
      <div class="panel"><div class="row">
        <select id="sm">${ms.map((x) => `<option value="${x.key}" ${x.key === st.key ? "selected" : ""}>${esc(x.name || x.key)}${x.status === "Completed" ? " ✓" : ""}</option>`).join("")}</select>
        <div class="opts">${["red", "blue"].map((c) => `<button type="button" data-c="${c}" class="${st.color === c ? "on" : ""}">${c}</button>`).join("")}</div>
        <div class="opts">${[["alliance", "Whole alliance"], ["robot", "One robot"]].map(([k, l]) => `<button type="button" data-mode="${k}" class="${st.mode === k ? "on" : ""}">${l}</button>`).join("")}</div>
        <input id="who" type="text" placeholder="Your name" value="${esc(LS.get("scouter", ""))}" style="width:130px">
      </div>
      ${st.mode === "robot" ? `<div class="opts" style="margin-top:8px">${teams.map((t) => `<button type="button" data-r="${t}" class="${t === st.robot ? "on" : ""}">${t}</button>`).join("")}</div>` : ""}</div>
      ${st.mode === "alliance" && teams.length ? `<div class="panel"><h2 style="margin-top:0">Rank the three robots, best first</h2>
        <p class="dim small">Tap in order. Tap again to start over. Skip a row if you could not tell.</p>
        ${SCHEMA.ranks.map((c) => `<div class="field"><label>${esc(c.label)}</label><div class="rankrow">${teams.map((t) => {
          const i = (st.ranks[c.key] || []).indexOf(t); return `<button type="button" data-rank="${c.key}" data-t="${t}" class="${i >= 0 ? "on" : ""}">${t}${i >= 0 ? `<sup>${i + 1}</sup>` : ""}</button>`; }).join("")}</div></div>`).join("")}</div>` : ""}
      ${shown.map((t) => `<div class="panel robot ${st.color}"><h2 style="margin-top:0">${t}</h2>${fields.map((f) => fieldHtml(f, st.data[t][f.key], t)).join("")}</div>`).join("")}
      <div class="stick"><button class="primary" id="go" ${shown.length ? "" : "disabled"}>Submit ${shown.length > 1 ? "alliance" : "robot"}</button>
        <span class="dim small">&nbsp;Saved on this phone first; sent when there is signal.</span></div>`;
    $("#sm").onchange = (e) => { st.key = e.target.value; st.data = {}; st.ranks = {}; draw(); };
    view().querySelectorAll("[data-c]").forEach((b) => b.onclick = () => { st.color = b.dataset.c; st.data = {}; st.ranks = {}; draw(); });
    view().querySelectorAll("[data-mode]").forEach((b) => b.onclick = () => { st.mode = b.dataset.mode; LS.set("mode", st.mode); draw(); });
    view().querySelectorAll("[data-r]").forEach((b) => b.onclick = () => { st.robot = Number(b.dataset.r); draw(); });
    view().querySelectorAll("[data-rank]").forEach((b) => b.onclick = () => {
      const k = b.dataset.rank, t = Number(b.dataset.t), cur = st.ranks[k] || [];
      st.ranks[k] = cur.includes(t) ? [] : [...cur, t];
      if (st.ranks[k].length === teams.length - 1) st.ranks[k].push(teams.find((x) => !st.ranks[k].includes(x)));   // the last one is implied
      draw();
    });
    $("#who").onchange = (e) => LS.set("scouter", e.target.value.trim());
    bindForm(view(), st.data, draw);
    $("#go").onclick = async () => {
      const who = $("#who").value.trim();
      if (!who) { toast("Enter your name first"); $("#who").focus(); return; }
      LS.set("scouter", who);
      const clean = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== ""));
      const saved = await enqueue("/api/scout", { event: ev(), match_key: st.key, scouter: who, mode: st.mode, entries: shown.map((t) => ({ team: t, data: clean(st.data[t]) })),
        ranks: st.mode === "alliance" ? Object.fromEntries(Object.entries(st.ranks).filter(([, v]) => v.length >= 2)) : {} });
      if (!saved) return;                                          // not on the phone: keep the form as it is
      toast(`Saved ${st.key.split("_")[1]} ${st.color}`);
      doneHere.add(st.key); LS.set("done:" + ev(), [...doneHere].slice(-200));
      const prev = st.key;
      st.data = {}; st.ranks = {};
      if (mine.length) {                                           // on to the next assignment
        mine = mine.filter((a) => a.match !== prev);
        if (mine.filter((a) => a.slot !== "break").length < 2) await loadMine();
        applyNext();
      }
      if (st.key === prev) {                                       // not on the roster: the next match, same alliance colour
        const i = ms.findIndex((x) => x.key === st.key);
        st.key = (ms[i + 1] || ms[i]).key;
      }
      draw(); window.scrollTo(0, 0);
    };
  };
  draw();
}

// Pit scouting for younger scouts: a visit list (who next, and why) and, per team, a short script, a photo, the questions this team's own
// data raises, then the standard tap form.  The answers feed the Strategy page (autos, roles) and the pick list (pit vs field flags).
async function showPhoto(team, img) {          // a photo needs the team code, which an <img src> can't send: fetch it, show a blob
  try {
    const r = await fetch(`/api/event/${ev()}/photo/${team}`, { headers: { "X-Scout-Code": LS.get("code", "") } });
    if (r.ok) { img.src = URL.createObjectURL(await r.blob()); img.hidden = false; }
  } catch (e) { /* offline: no photo */ }
}
function shrinkPhoto(file) {                   // phone photos are 3-12 MB; ~1024 px JPEG is plenty to recognise a robot
  return new Promise((ok, bad) => {
    const im = new Image();
    im.onload = () => {
      const k = Math.min(1, 1024 / Math.max(im.width, im.height)), c = document.createElement("canvas");
      c.width = Math.round(im.width * k); c.height = Math.round(im.height * k);
      c.getContext("2d").drawImage(im, 0, 0, c.width, c.height);
      URL.revokeObjectURL(im.src); ok(c.toDataURL("image/jpeg", 0.72));
    };
    im.onerror = bad; im.src = URL.createObjectURL(file);
  });
}

async function viewPit(team) {
  if (needEvent()) return;
  const d = await api(`/api/event/${ev()}/pitplan?team=${us()}`);
  const who = LS.get("scouter", "");
  if (team) return pitInterview(d, Number(team));
  const card = (t) => `<div class="panel pitcard ${t.done ? "done" : ""}">
      <div class="row" style="justify-content:space-between"><span><span class="tnum">${t.team}</span> <span class="dim small">${esc(t.name)}</span></span>
        ${t.done ? `<span class="chip">done ✓</span>` : t.busy ? `<span class="chip">busy</span>` : t.claimed_by ? `<span class="chip warn">${esc(t.claimed_by)} is on it</span>` : ""}</div>
      <div class="small" style="margin:4px 0">${t.reasons.map((r) => `<span class="flag good">${esc(r)}</span>`).join("")}
        ${t.open ? `<span class="flag">${t.open} question${t.open > 1 ? "s" : ""} to ask</span>` : ""}</div>
      ${t.busy ? `<div class="small dim">${esc(t.busy)}</div>` : ""}
      ${t.done ? "" : `<div class="row" style="margin-top:6px"><a href="#pit/${t.team}"><button class="primary" data-claim="${t.team}">${t.visited ? "Ask the new questions" : "Start visit"}</button></a></div>`}</div>`;
  const todo = d.teams.filter((t) => !t.done), done = d.teams.filter((t) => t.done);
  view().innerHTML = `<h1>Pit scouting</h1>
    <p class="small">${d.visited} of ${d.total} teams visited. Go to the <b>first card that isn't busy</b>: the list puts our next partners and
      pick-list teams first. Tap <b>Start visit</b> so the other pit scout knows you have it.${who ? "" : ` <b>Set your name in <a href="#settings">Settings</a> first.</b>`}</p>
    <div class="cards">${todo.slice(0, 24).map(card).join("")}</div>
    ${done.length ? `<details style="margin-top:12px"><summary class="small">Done (${done.length})</summary><div class="small" style="margin-top:6px">
      ${done.map((t) => `<a href="#pit/${t.team}">${t.team}</a>`).join(" · ")}</div></details>` : ""}`;
  view().querySelectorAll("[data-claim]").forEach((b) => b.addEventListener("click", () => {
    if (who) api("/api/pit/claim", { method: "POST", body: JSON.stringify({ event: ev(), team: Number(b.dataset.claim), scouter: who }) }).catch(() => {});
  }));
}

async function pitInterview(d, team) {
  const t = d.teams.find((x) => x.team === team);
  if (!t) { view().innerHTML = `<div class="panel">Team ${team} isn't at this event.</div>`; return; }
  const prof = (await api(`/api/event/${ev()}/team/${team}`)).profile;
  const pit = prof.pit || {};
  const st = { data: { p: { ...pit }, c: { ...(pit.checks || {}) } }, photo: null };
  const asked = t.questions;
  const draw = () => {
    view().innerHTML = `<h1>Pit visit: ${team} <span class="dim small">${esc(t.name)}</span></h1>
      <div class="panel" style="border-left:4px solid var(--accent)"><b>Say:</b> "Hi! I'm ${esc(LS.get("scouter", "") || "…")} from team ${us()}. Could I ask a few quick
        questions about your robot? It takes about two minutes." <span class="dim small">If they're busy fixing the robot, say thanks and come back later.</span></div>
      <div class="panel"><h2 style="margin-top:0">Photo</h2><p class="small dim">Ask first: "Can I take a picture of your robot?"</p>
        <img id="ph" class="robotphoto" hidden alt="robot photo">
        <label class="row"><button type="button" id="phb">${prof.photo || st.photo ? "Retake photo" : "Take photo"}</button>
        <input id="phf" type="file" accept="image/*" capture="environment" hidden></label></div>
      ${asked.length ? `<div class="panel"><h2 style="margin-top:0">Questions just for this team</h2>
        <p class="small dim">Read them out as written. These matter most: ask them first.</p>
        ${asked.map((q) => `${fieldHtml({ key: q.id, label: q.q, type: q.text ? "text" : q.multi ? "multi" : "choice", options: q.options }, st.data.c[q.id], "c")}
          ${q.note ? fieldHtml({ key: q.id + "_note", label: "What did they say?", type: "text" }, st.data.c[q.id + "_note"], "c") : ""}
          <div class="dim small" style="margin:-4px 0 10px">why we ask: ${esc(q.why)}</div>`).join("")}</div>` : ""}
      <div class="panel"><h2 style="margin-top:0">Standard questions</h2>${SCHEMA.pit.map((f) => fieldHtml(f, st.data.p[f.key], "p")).join("")}</div>
      ${t.validation.length ? `<div class="panel"><h2 style="margin-top:0">What we already know</h2>${t.validation.map((v) => `<div class="small">• ${esc(v.text)}</div>`).join("")}</div>` : ""}
      <div class="stick"><button class="primary" id="go">Save ${team}</button> <a href="#pit"><button>Back to the list</button></a></div>`;
    if (st.photo) { $("#ph").src = st.photo; $("#ph").hidden = false; } else if (prof.photo) showPhoto(team, $("#ph"));
    $("#phb").onclick = () => $("#phf").click();
    $("#phf").onchange = async (e) => {
      const f = e.target.files[0]; if (!f) return;
      try { st.photo = await shrinkPhoto(f); draw(); } catch (err) { toast("Couldn't read that photo"); }
    };
    bindForm(view(), st.data, draw);
    $("#go").onclick = async () => {
      const who = LS.get("scouter", "");
      if (!who) { toast("Set your name in Settings first"); return; }
      const clean = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== ""));
      if (!(await enqueue("/api/pit", { event: ev(), team, scouter: who, data: { ...clean(st.data.p), checks: clean(st.data.c) } }))) return;
      if (st.photo && !(await enqueue("/api/photo", { event: ev(), team, jpeg: st.photo }))) return;   // answers saved; photo kept on screen to retry
      api("/api/pit/claim", { method: "POST", body: JSON.stringify({ event: ev(), team, scouter: "" }) }).catch(() => {});
      toast(`Saved ${team}. Say thank you!`);
      location.hash = "#pit";
    };
  };
  draw();
}

// ------------------------------------------------------------------------------------------------------------------ pick list
async function viewPicks() {
  if (needEvent()) return;
  const d = await api(`/api/event/${ev()}/picks?team=${us()}`);
  const keys = [...SCHEMA.roles, "overall"];
  const save = async (patch) => {
    try { await api(`/api/event/${ev()}/picks`, { method: "PUT", body: JSON.stringify(patch) }); viewPicks(); }
    catch (e) { toast(e.status === 403 ? (CFG.sso ? "Only an admin can do that" : "Changing the pick list needs the admin code (Settings)") : e.message, 3500); }
  };
  const dr = d.draft;
  view().innerHTML = `<h1>Pick list</h1>
    <div class="grid"><div class="panel"><h2 style="margin-top:0">Weights</h2>
      ${keys.map((k) => `<div class="row" style="margin:4px 0"><span style="width:80px">${ROLE_LABEL[k] || "EPA overall"}</span>
        <input type="range" min="0" max="10" step="0.5" value="${d.weights[k] ?? 0}" data-w="${k}"><b data-wv="${k}" style="width:28px">${d.weights[k] ?? 0}</b>
        ${d.complement ? `<span class="dim small">→ ${fmt(d.effective_weights[k], 1)}</span>` : ""}</div>`).join("")}
      <label class="row" style="margin-top:8px"><input type="checkbox" id="cp" ${d.complement ? "checked" : ""}> Complement ${us()}: weight roles we are weak at higher</label>
      <div class="row" style="margin-top:8px"><button id="sw">Save weights</button></div></div>
      <div class="panel"><h2 style="margin-top:0">Alliance selection forecast</h2>
        ${!dr.ok ? `<p class="dim">${esc(dr.message)}</p>` : `<p class="small">We are ranked <b>${dr.our_rank}</b>${dr.captain ? " (a captain now)" : ""}.
          Over ${dr.runs} simulated selections where other captains pick by EPA with some disagreement:
          ${dr.picked_rate > 0 ? `we get picked <b>${pct(dr.picked_rate)}</b> of the time, most often by ${dr.picked_by.map((x) => `${teamLink(x.captain)} (${pct(x.p)})`).join(", ")}.` : ""}</p>
          ${dr.picks.filter((p) => p.seen >= dr.runs * 0.2).map((p) => `<p class="small"><b>Our round ${p.round} pick</b> (we pick in ${pct(p.seen / dr.runs)} of runs). Still there:<br>
            ${p.available.slice(0, 14).map((x) => `${teamLink(x.team)}<span class="dim small"> ${pct(x.p)}</span>`).join(", ")}</p>`).join("")}`}
        <p class="dim small">Captains are assumed to pick the best EPA they see, which real captains roughly do. Use it to see who will be gone, not who to pick.</p>
      </div></div>
    <div class="panel scroll"><table><tr><th>#</th><th>Team</th><th class="num">Score</th>${SCHEMA.roles.map((r) => `<th>${ROLE_LABEL[r]}</th>`).join("")}<th></th><th>DNP</th><th>Taken</th><th>Note</th></tr>
      ${d.list.map((x, i) => `<tr class="${x.dnp ? "dim" : ""}"><td>${i + 1}</td><td>${teamLink(x.team)} <span class="dim small hide-sm">${esc(x.name)}</span></td>
        <td class="num"><b>${fmt(x.score, 1)}</b></td>${SCHEMA.roles.map((r) => `<td class="heat ${heat(x.roles[r])}">${x.roles[r] == null ? "–" : Math.round(x.roles[r])}</td>`).join("")}
        <td>${x.flags.map((f) => `<span class="flag">${esc(f)}</span>`).join("")}</td>
        <td><input type="checkbox" data-dnp="${x.team}" ${x.dnp ? "checked" : ""}></td><td><input type="checkbox" data-tk="${x.team}"></td>
        <td><input type="text" data-note="${x.team}" value="${esc(d.notes[x.team] || "")}" style="width:180px"></td></tr>`).join("")}</table></div>
    ${d.taken.length ? `<p class="small">Taken: ${d.taken.map(teamLink).join(" ")} <button id="ut">Clear taken</button></p>` : ""}`;
  view().querySelectorAll("[data-w]").forEach((r) => r.oninput = () => { $(`[data-wv="${r.dataset.w}"]`).textContent = r.value; });
  $("#sw").onclick = () => save({ weights: Object.fromEntries([...view().querySelectorAll("[data-w]")].map((r) => [r.dataset.w, Number(r.value)])) });
  $("#cp").onchange = (e) => save({ complement: e.target.checked });
  view().querySelectorAll("[data-dnp]").forEach((c) => c.onchange = () => save({ dnp: [...view().querySelectorAll("[data-dnp]:checked")].map((x) => Number(x.dataset.dnp)) }));
  view().querySelectorAll("[data-tk]").forEach((c) => c.onchange = () => save({ taken: [...d.taken, Number(c.dataset.tk)] }));
  view().querySelectorAll("[data-note]").forEach((c) => c.onchange = () => save({ notes: { ...d.notes, [c.dataset.note]: c.value } }));
  if ($("#ut")) $("#ut").onclick = () => save({ taken: [] });
}

// ------------------------------------------------------------------------------------------------------------------ strategy
// The match plan to talk through with partners in the queue: big, tappable, readable on an iPad or a phone held out to someone.
async function viewStrategy(key) {
  if (needEvent()) return;
  const d = await api(`/api/event/${ev()}/strategy?team=${us()}${key ? `&match=${encodeURIComponent(key)}` : ""}`);
  const ROLE = { S: "Shoot", F: "Feed", D: "Defend" }, NEXT = { S: "F", F: "D", D: "S" };
  const st = { roles: d.best ? d.best.roles : "S".repeat(d.us.length), lanes: {} };
  d.auto.robots.forEach((r) => { if (r.plan_lane) st.lanes[r.team] = r.plan_lane; });
  const sign = (x) => (x > 0 ? "+" : "") + Math.round(x);
  const bar = (v) => `<div class="bar" style="flex:1"><i style="width:${v ?? 0}%"></i></div>`;
  const other = d.ours === "red" ? "blue" : "red";
  const draw = () => {
    const p = d.plans[st.roles] || d.best;
    const lanesTaken = Object.values(st.lanes).filter(Boolean);
    const clash = lanesTaken.length !== new Set(lanesTaken).size;
    view().innerHTML = `<div class="strat">
    <div class="row" style="justify-content:space-between;align-items:flex-end">
      <h1 style="margin:0">${esc(d.name)} <span class="dim small">${when(d.time)}</span></h1>
      <select id="sm2">${d.choices.map((c) => `<option value="${c.key}" ${c.key === d.match ? "selected" : ""}>${esc(c.name)}${c.played ? " ✓" : ""}</option>`).join("")}</select>
    </div>
    <p class="small" style="margin:4px 0 12px"><b class="${d.ours}">${d.ours.toUpperCase()}</b>: ${d.us.map((b) => teamLink(b.team)).join(" · ")}
      &nbsp; vs &nbsp;<span class="${other}">${d.them.map((b) => teamLink(b.team)).join(" · ")}</span></p>

    <div class="panel big"><div class="row" style="justify-content:space-between">
      <div><div class="dim small">Predicted with this plan</div><div class="score"><span class="${d.ours}">${p.us}</span> – <span class="${other}">${p.them}</span>
        <span class="${p.margin >= 0 ? "good" : "bad"}">${sign(p.margin)}</span></div>
        ${d.baseline && p.roles !== d.baseline.roles ? `<div class="small">vs everyone shooting: <b>${sign(p.margin - d.baseline.margin)}</b></div>` : ""}</div>
      <div class="small" style="text-align:right">Statbotics: win <b>${pct(d.statbotics.win)}</b>, ${fmt(d.statbotics.us)} – ${fmt(d.statbotics.them)}<br>
        ${d.match13 && d.match13.status === "ready" ? `match13: win <b>${pct(d.match13[d.ours].win)}</b>, ${fmt(d.match13[d.ours].score)} – ${fmt(d.match13[other].score)}<br>` : ""}
        RP: ${d.statbotics.rp.map((v, i) => `${["energized", "supercharged", "traversal"][i]} ${pct(v)}`).join(" · ")}</div>
    </div>
    ${d.result ? `<div class="small" style="margin-top:6px">Result: <b class="${d.ours}">${d.result[d.ours + "_score"]}</b> – <b class="${other}">${d.result[other + "_score"]}</b></div>` : ""}</div>

    <h2>Who does what <span class="dim small">tap a role to try another</span></h2>
    <div class="cards">${d.us.map((b, i) => `<div class="panel robotcard ${b.team === us() ? "mine" : ""}">
        <div class="row" style="justify-content:space-between"><span class="tnum">${b.team}</span>
          <button class="role r${st.roles[i]}" data-i="${i}">${ROLE[st.roles[i]]}</button></div>
        <div class="dim small">${esc(b.name)}</div>
        <div class="kv small" style="margin-top:6px"><span>Teleop fuel</span><span>${fmt(b.tele)}</span><span>Auto</span><span>${fmt(b.auto)}</span>
          <span>Tower</span><span>${fmt(b.tower)}</span></div>
        ${["offense", "feed", "defense", "driving"].map((r) => `<div class="row small" style="margin:3px 0;flex-wrap:nowrap"><span style="width:58px">${ROLE_LABEL[r]}</span>${bar(b.roles[r])}<b style="width:24px;text-align:right">${b.roles[r] == null ? "–" : Math.round(b.roles[r])}</b></div>`).join("")}
        ${b.flags.length ? `<div style="margin-top:4px">${b.flags.map((f) => `<span class="flag">${esc(f)}</span>`).join("")}</div>` : ""}
        ${b.notes.map((n) => `<div class="tip small">${esc(n)}</div>`).join("")}
        ${b.pit.roles ? `<div class="small" style="margin-top:4px"><span class="dim">pit:</span> can ${b.pit.roles.map((i) => ["shoot", "feed", "defend"][i]).join(", ")}</div>` : ""}
        ${b.pit_check.map((c) => `<div class="small dim">• ${esc(c)}</div>`).join("")}</div>`).join("")}</div>
    ${p.why.length || p.unwilling.length ? `<div class="panel">${p.unwilling.map((w) => `<div class="tip small">&#9888; ${esc(w)}</div>`).join("")}
      ${p.why.map((w) => `<div class="small">• ${esc(w)}</div>`).join("")}</div>` : ""}
    <div class="row small" style="margin-bottom:6px"><span class="dim">Best plans:</span>${d.ranked.map((k) => `<button class="plan ${k === st.roles ? "on" : ""}" data-plan="${k}">
      ${[...k].map((r, i) => `${d.us[i].team} ${ROLE[r][0]}`).join(" · ")} <b>${sign(d.plans[k].margin)}</b>${d.plans[k].unwilling.length ? " &#9888;" : ""}</button>`).join("")}</div>

    <h2>Autonomous</h2>
    <div class="panel">
      ${d.auto.robots.map((r) => { const hist = r.history.map((h) => h.pts); const mx = Math.max(10, ...hist.map(Math.abs));
        return `<div class="autorow"><span class="tnum small">${r.team}</span>
          <div class="small" style="flex:1"><b>${fmt(r.avg ?? r.epa_auto)}</b> pts avg ${r.sd != null ? `<span class="dim">± ${fmt(r.sd)}</span>` : ""} ·
            worked in <b>${r.works}/${r.played}</b> ${r.auto_climb ? ` · auto climb ${r.auto_climb[0]}/${r.auto_climb[1]}` : ""}
            ${r.goes_middle != null ? ` · goes to the middle ${pct(r.goes_middle)}` : ""}
            ${Object.keys(r.lanes).length ? `<br><span class="dim">by start lane:</span> ${Object.entries(r.lanes).map(([ln, v]) => `${ln} ${v.avg == null ? "?" : fmt(v.avg)} pts (${v.n})`).join(", ")}${r.best_lane ? ` → best <b>${r.best_lane}</b>` : ""}`
              : r.pit_lanes.length ? `<br><span class="dim">pit: autos from</span> ${r.pit_lanes.join(", ")} <span class="dim">(best first)</span>` : ""}</div>
          <div class="spark" title="estimated auto points, last ${hist.length} matches">${hist.map((v) => `<i style="height:${Math.max(2, Math.abs(v) / mx * 26)}px" class="${v < Math.max(3, (r.epa_auto || 0) / 2) ? "low" : ""}"></i>`).join("")}</div>
          <div class="opts lanes">${["left", "centre", "right"].map((ln) => `<button data-lane="${r.team}:${ln}" class="${st.lanes[r.team] === ln ? "on" : ""}">${ln[0].toUpperCase()}</button>`).join("")}</div></div>`; }).join("")}
      ${clash ? `<div class="tip">Two robots are set to the same start lane.</div>` : ""}
      ${d.auto.notes.map((n) => `<div class="tip">${esc(n)}</div>`).join("")}
      <p class="dim small" style="margin:6px 0 0">${d.auto.video ? "Lanes and middle runs come from the video analysis; points per lane from the match results."
        : d.auto.pit ? "Lanes come from what partners told our pit scouts (no video analysis yet); confirm with them, then set the lanes (L / C / R, drivers' view)."
        : "No video analysis or pit answers for these robots yet, so lanes are not known: ask each partner which autos they have and set the lanes (L / C / R, from the drivers' view) to avoid collisions."}
        Auto points per match = the alliance's auto minus the partners' expected auto, so one match can be off; look at the pattern.</p></div>

    <h2>Teleop</h2>
    <div class="panel">
      ${d.talk.map((t) => `<div><b>${esc(t.split(":")[0])}</b>:${esc(t.slice(t.indexOf(":") + 1))}</div>`).join("")}
      ${d.threats.map((t) => `<div class="tip small">${esc(t)}</div>`).join("")}
    </div>

    <h2>Endgame</h2>
    <div class="panel">${d.endgame.map((e) => `<div class="autorow"><span class="tnum small">${e.team}</span>
        <div class="climbbars" title="TBA climb record">${[0, 1, 2, 3].map((l) => `<span><i style="height:${e.matches ? 4 + 28 * e.levels[l] / e.matches : 4}px"></i>${l ? "L" + l : "–"}</span>`).join("")}</div>
        <div class="small" style="flex:1">${esc(e.advice)}<br><span class="dim">tower EPA ${fmt(e.tower_epa, 1)} · endgame fuel EPA ${fmt(e.endgame_fuel, 1)}</span></div></div>`).join("")}
      <p class="dim small" style="margin:6px 0 0">Traversal RP odds: <b>${pct(d.statbotics.rp[2])}</b>.</p></div>

    <h2>Opponents</h2>
    <div class="panel scroll"><table><tr><th>Team</th><th class="num">Teleop fuel</th><th class="num">Auto</th><th class="num">Tower</th><th>Defense</th><th></th></tr>
      ${d.them.map((b) => `<tr><td>${teamLink(b.team)}${b.team === d.their_defender ? ' <span class="flag">defender</span>' : ""}</td><td class="num">${fmt(b.tele)}</td><td class="num">${fmt(b.auto)}</td>
        <td class="num">${fmt(b.tower)}</td><td class="heat ${heat(b.roles.defense)}">${b.roles.defense == null ? "–" : Math.round(b.roles.defense)}</td>
        <td>${b.flags.map((f) => `<span class="flag">${esc(f)}</span>`).join("")}</td></tr>`).join("")}</table></div>

    <div class="row" style="margin:12px 0"><button class="primary" id="copy">Copy plan as text</button>
      <a href="#brief/${d.match}"><button>Match brief</button></a></div>
    <details class="small dim"><summary>How the plan is estimated</summary>
      <p>Every split of our three robots into shoot / feed / defend is scored with one simple model: a shooter scores its teleop fuel EPA;
      a feeder keeps ${Math.round(d.model.feeder_own * 100)}% of its own fuel and adds up to ${Math.round(d.model.feed_boost * 100)}% to the shooters' fuel (scaled by its feed score);
      a defender keeps ${Math.round(d.model.defender_own * 100)}% of its own and takes ${Math.round(d.model.def_base * 100)}–${Math.round((d.model.def_base + d.model.def_skill) * 100)}% of
      the target's fuel (scaled by its defense score, averaged with the points it has actually taken off opponents). A clear opposing defender
      is assumed to defend our top shooter. Auto and tower are the same in every plan. The percentages are judgement, not measurement:
      use the numbers to compare plans, then trust what partners tell you about their robots.</p></details>
    </div>`;
    $("#sm2").onchange = (e) => { location.hash = `#strategy/${e.target.value}`; };
    view().querySelectorAll("[data-i]").forEach((b) => b.onclick = () => {
      const i = Number(b.dataset.i), r = [...st.roles];
      r[i] = NEXT[r[i]];
      if (!r.includes("S")) r[i] = NEXT[r[i]];                     // someone has to shoot
      st.roles = r.join(""); draw();
    });
    view().querySelectorAll("[data-plan]").forEach((b) => b.onclick = () => { st.roles = b.dataset.plan; draw(); });
    view().querySelectorAll("[data-lane]").forEach((b) => b.onclick = () => {
      const [t, ln] = b.dataset.lane.split(":"); st.lanes[t] = st.lanes[t] === ln ? null : ln; draw();
    });
    $("#copy").onclick = async () => {
      const lines = [`${d.name} (${d.ours}) plan`, ...d.us.map((b, i) => `${b.team}: ${ROLE[st.roles[i]].toLowerCase()}${st.lanes[b.team] ? `, auto from ${st.lanes[b.team]}` : ""}`),
        ...d.endgame.map((e) => `${e.team} endgame: ${e.advice}`), ...d.threats];
      try { await navigator.clipboard.writeText(lines.join("\n")); toast("Plan copied"); } catch (e) { toast("Copy not allowed here"); }
    };
  };
  draw();
}

// ------------------------------------------------------------------------------------------------------------------ crew
async function viewCrew() {
  if (needEvent()) return;
  const d = await api(`/api/event/${ev()}/crew`);
  const ro = d.roster, names = ro.names;
  const nowIdx = d.rotation.findIndex((x) => x.status !== "Completed");
  const cell = (a) => !a ? "" : a.slot === "break" ? `<span class="dim">break</span>`
    : a.slot === "target" ? `<b>&#127919; ${a.team ?? "–"}</b>` : a.slot === "check" ? `<span class="${a.color}">${a.color} ✓✓</span>` : `<span class="${a.color}">${a.color}</span>`;
  const pctOr = (x) => (x == null ? "–" : pct(x));
  view().innerHTML = `<h1>Scouting crew</h1>
    <div class="grid"><div class="panel"><h2 style="margin-top:0">Roster</h2>
      <p class="dim small">One name per line, spelled as each scouter types it on their phone (Settings &gt; Your name).</p>
      <textarea id="rn" style="min-height:110px">${esc(names.join("\n"))}</textarea>
      <div class="kv" style="margin-top:8px;align-items:center">
        <span>Quals covered</span><span><input id="rs" type="number" min="1" value="${ro.start || 1}" style="width:70px"> to
          <input id="re" type="number" min="0" value="${ro.end || ""}" placeholder="${d.default_end}" style="width:70px">
          <span class="dim small">of ${d.quals} (blank = first 80%)</span></span>
        <span>Rotate every</span><span><input id="rb" type="number" min="1" max="20" value="${ro.block}" style="width:70px"> matches</span>
        <span>Double-check every</span><span><input id="ro" type="number" min="0" max="50" value="${ro.overlap_every}" style="width:70px"> matches <span class="dim small">(0 = never)</span></span>
      </div>
      <div class="row" style="margin-top:10px"><button class="primary" id="rsave">Save roster</button></div></div>
      <div class="panel"><h2 style="margin-top:0">How it works</h2><p class="small">
        Each match gets one scouter on <span class="red">red</span> and one on <span class="blue">blue</span> (every robot covered),
        ${names.length > 3 ? `${names.length - 3} following one robot (&#127919;, a strong robot or one we meet soon), ` : ""}
        ${names.length >= 3 ? "and one on break. " : ""}Slots shift every ${ro.block} matches, so everyone works both colours and gets a break.
        Every ${ro.overlap_every || "–"}th match the follower instead doubles an alliance (✓✓) to measure agreement.
        Scouters just open <b>Scout</b>: their assignment is filled in.</p>
        <p class="small dim">Accuracy is checked against TBA's per-robot climb (${d.tba ? "on" : "needs TBA_AUTH_KEY"}). Each scouter's weight (0.25–1)
        scales their entries in the averages and rankings; everyone starts at 0.75 until TBA has checked a few of their climbs.</p></div></div>
    <h2>Scouter accuracy</h2>
    <div class="panel scroll"><table><tr><th>Scouter</th><th class="num">Entries</th><th class="num">Climb vs TBA</th><th class="num">Auto climb vs TBA</th><th class="num">Agrees with others</th><th class="num">Weight</th></tr>
      ${[...new Set([...names, ...Object.keys(d.entries)])].map((n) => { const a = d.accuracy[n] || {}, g = d.agreement.by_scouter[n] || {};
        const w = a.weight ?? 0.75;
        return `<tr><td>${esc(n)}</td><td class="num">${d.entries[n] || 0}</td>
          <td class="num">${a.climb ? `${a.climb[0]}/${a.climb[1]}` : "–"}</td><td class="num">${a.auto ? `${a.auto[0]}/${a.auto[1]}` : "–"}</td>
          <td class="num">${g.n ? `${pctOr(g.agree)} <span class="dim small">(${g.n})</span>` : "–"}</td>
          <td class="num heat ${w >= 0.9 ? "h2" : w >= 0.6 ? "h1" : "h0"}">${w.toFixed(2)}</td></tr>`; }).join("") || `<tr><td class="dim" colspan="6">No scouters yet.</td></tr>`}
    </table></div>
    ${d.misses.length ? `<h2>Latest disagreements with TBA</h2><div class="panel scroll"><table><tr><th>Scouter</th><th>Match</th><th>Team</th><th>What</th><th>Scouted</th><th>TBA</th></tr>
      ${d.misses.map((x) => `<tr><td>${esc(x.scouter)}</td><td><a href="#brief/${x.match}">${esc(x.match.split("_")[1])}</a></td><td>${teamLink(x.team)}</td><td>${esc(x.what)}</td>
        <td>${esc(x.what === "climb" ? ["none", "L1", "L2", "L3", "failed"][x.scouted] : x.scouted ? "yes" : "no")}</td><td>${esc(x.what === "climb" ? (x.tba ? "L" + x.tba : "none") : x.tba ? "yes" : "no")}</td></tr>`).join("")}</table></div>` : ""}
    <h2>Rotation</h2>
    ${names.length ? `<div class="panel scroll" style="max-height:70vh"><table><tr><th>Match</th>${names.map((n) => `<th>${esc(n)}</th>`).join("")}<th class="hide-sm">Red</th><th class="hide-sm">Blue</th></tr>
      ${d.rotation.map((x, i) => `<tr ${i === nowIdx ? 'id="now" style="outline:2px solid var(--accent)"' : ""} class="${x.status === "Completed" && i < nowIdx ? "dim" : ""}">
        <td>${esc(x.name || x.match)}</td>${names.map((n) => `<td>${cell(x.assign[n])}</td>`).join("")}
        <td class="hide-sm">${teamsLinks(x.red, "red")}</td><td class="hide-sm">${teamsLinks(x.blue, "blue")}</td></tr>`).join("")}</table></div>`
      : `<p class="dim">Add names to the roster to build the rotation.</p>`}`;
  $("#rsave").onclick = async () => {
    const body = { names: $("#rn").value.split(/[\n,]/).map((x) => x.trim()).filter(Boolean), start: Number($("#rs").value) || 1,
      end: Number($("#re").value) || 0, block: Number($("#rb").value) || 4, overlap_every: Number($("#ro").value) || 0 };
    try { await api(`/api/event/${ev()}/roster`, { method: "PUT", body: JSON.stringify(body) }); toast("Roster saved"); viewCrew(); }
    catch (e) { toast(e.status === 403 ? (CFG.sso ? "Only an admin can do that" : "Changing the roster needs the admin code (Settings)") : e.message, 3500); }
  };
  const now = $("#now"); if (now) now.scrollIntoView({ block: "center" });
}

// ------------------------------------------------------------------------------------------------------------------ settings
function viewSettings() {
  view().innerHTML = `<h1>Settings</h1><div class="panel"><div class="kv" style="align-items:center">
      <span>Event key</span><span><input id="se" type="text" value="${esc(ev())}" placeholder="2027cacha"> <span class="dim small">server default: ${esc(CFG.event || "none")}</span></span>
      <span>Our team</span><span><input id="st" type="number" value="${us()}"></span>
      <span>Your name</span><span><input id="sn" type="text" value="${esc(LS.get("scouter", ""))}"></span>
      ${CFG.sso ? `<span>Signed in</span><span id="cr" class="small">checking…</span>`
        : `<span>Code</span><span><input id="sc" type="password" value="${esc(LS.get("code", ""))}" autocomplete="off"> <button id="ck">Check</button> <span id="cr" class="small"></span></span>`}
    </div><div class="row" style="margin-top:12px"><button class="primary" id="ss">Save</button>
      <button id="lo">Log off</button><span class="dim small">${CFG.sso
        ? `clears your name so the next scout can type theirs. The phone stays signed in; <a href="/cdn-cgi/access/logout">sign out of this phone</a> (an admin should, before handing theirs over)`
        : "clears your name and code so the next scout can sign in"}</span></div></div>
    <div class="panel"><h2 style="margin-top:0">Data</h2><div class="row">
      <button data-dl="export.csv">Scouting CSV</button>
      <button data-dl="export.json">Export JSON (for an allied team)</button>
      <label><button id="im">Import an ally's JSON</button><input id="if" type="file" accept=".json" hidden></label></div>
      <div class="row" style="margin-top:10px"><button id="bk">Full backup (admin)</button>
        <span class="dim small">one zip with every event: the database, the robot photos and a readable JSON copy. Keep one after each event; its README says how to rebuild the site from it.</span></div></div>
    <div class="panel"><h2 style="margin-top:0">On this phone</h2>
      <p id="qsum" class="small">Checking&hellip;</p>
      <div class="row"><button id="qsend">Send now</button><button id="qqr" class="primary">Hand over by QR</button><button id="qfile">Save as file</button>
        <button id="qretry" hidden>Retry the refused ones</button></div>
      <div id="qlist" class="small" style="margin-top:8px"></div>
      <p class="dim small">No signal in the stands? <b>Hand over by QR</b> shows what is waiting; your lead scans it below and their phone sends it.</p>
      <h2>Receive <span class="dim small">(scouting lead)</span></h2>
      <div class="row"><button id="qscan" class="primary">Scan a hand-over QR</button>
        <label><button id="qload">Load a hand-over file</button><input id="qlf" type="file" accept=".json,application/json" hidden></label></div>
      <p class="dim small">Received submissions join this phone's queue and are sent with this phone's code, under the scout's own name.</p></div>
    <div class="panel"><h2 style="margin-top:0">Data sources</h2>
      <p class="dim small">Asks Statbotics, TBA and match13 directly (not the cache) about ${esc(ev() || "the event")}.</p>
      <button id="chk">Check now</button><div id="srcs" style="margin-top:10px"></div></div>`;
  $("#chk").onclick = async () => {
    const box = $("#srcs"); box.innerHTML = `<p class="dim">Asking&hellip;</p>`;
    try {
      const d = await api(`/api/event/${ev()}/sources`);
      box.innerHTML = [["statbotics", "Statbotics"], ["tba", "The Blue Alliance"], ["match13", "match13"]].map(([k, l]) => {
        const x = d[k] || {};
        return `<div class="tip" style="border-left-color:var(${x.ok ? "--good" : "--red"})"><b>${x.ok ? "✓" : "✗"} ${l}</b>
          ${x.ms != null ? `<span class="dim small">${x.ms} ms</span>` : ""}<br><span class="small">${esc(x.detail || x.message || "")}</span>
          ${x.robot_fields && x.robot_fields.length ? `<br><span class="dim small">per-robot fields: ${esc(x.robot_fields.join(", "))}</span>` : ""}</div>`;
      }).join("");
    } catch (e) { box.innerHTML = `<p class="red">${esc(e.message)}</p>`; }
  };
  $("#ss").onclick = () => {
    LS.set("event", $("#se").value.trim().toLowerCase()); LS.set("team", Number($("#st").value) || CFG.team);
    LS.set("scouter", $("#sn").value.trim()); if (!CFG.sso) LS.set("code", $("#sc").value.trim()); toast("Saved"); header(); flush();
  };
  $("#lo").onclick = logOff;
  const drawPhone = async () => {
    const wait = await queued("queue").catch(() => []), failed = await queued("failed").catch(() => []);
    $("#qsum").innerHTML = !wait.length && !failed.length ? "Nothing waiting: everything from this phone has reached the server."
      : `<b>${wait.length}</b> waiting to send${failed.length ? `, <b class="red">${failed.length}</b> refused by the server (kept, not lost)` : ""}.` +
        (QB === LSQ ? ` <span class="warn">This browser has no IndexedDB, so space is small: hand over often.</span>` : "");
    $("#qretry").hidden = !failed.length;
    $("#qlist").innerHTML = [...wait.map((q) => `<div>• ${esc(itemLabel(q))} <span class="dim">${when(q.at / 1000)}</span></div>`),
      ...failed.map((q) => `<div class="red">• ${esc(itemLabel(q))}: ${esc(q.error || "refused")}</div>`)].slice(0, 40).join("");
  };
  drawPhone();
  $("#qsend").onclick = async () => { await flush(); drawPhone(); };
  $("#qqr").onclick = showHandoverQr;
  $("#qfile").onclick = saveHandoverFile;
  $("#qretry").onclick = async () => {                 // after the cause is fixed (event key, name...): back into the queue
    const b = await qb();
    for (const q of await queued("failed")) { await b.put("queue", { id: q.id, path: q.path, body: q.body, at: q.at }); await b.del("failed", q.id); }
    await flush(); drawPhone();
  };
  $("#qscan").onclick = scanHandover;
  $("#qload").onclick = () => $("#qlf").click();
  $("#qlf").onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    try { const r = await receiveHandover(JSON.parse(await f.text()));
      toast(`Received ${r.added} from ${r.from}${r.dup ? ` (${r.dup} already received)` : ""}`, 4000); await flush(); drawPhone(); }
    catch (err) { toast("Could not read that file: " + err.message, 4000); }
    e.target.value = "";
  };
  if (CFG.sso) api("/api/check", { method: "POST" })
    .then((r) => { $("#cr").textContent = `${r.name || r.email} · ${r.email} · ${r.level}`; })
    .catch((e) => { $("#cr").innerHTML = `not signed in (${esc(e.message)}) · <a href="/cdn-cgi/access/logout">sign in again</a>`; });
  if ($("#ck")) $("#ck").onclick = async () => {
    LS.set("code", $("#sc").value.trim());
    const r = $("#cr");
    try { await api("/api/check?level=admin", { method: "POST" }); r.textContent = "admin ✓"; }
    catch (e) { try { await api("/api/check?level=scout", { method: "POST" }); r.textContent = "scout ✓"; } catch (e2) { r.textContent = "✗ " + e2.message; } }
  };
  view().querySelectorAll("[data-dl]").forEach((b) => b.onclick = async () => {   // fetched, not linked: a link cannot carry the code
    const r = await fetch(`/api/event/${ev()}/${b.dataset.dl}`, { headers: { "X-Scout-Code": LS.get("code", "") } });
    if (!r.ok) { toast(r.status === 403 ? "Needs the team code" : `HTTP ${r.status}`); return; }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob()); a.download = `${ev()}_scout2429.${b.dataset.dl.split(".")[1]}`; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  });
  $("#bk").onclick = async () => {                                // fetched, not linked, for the same reason
    toast("preparing the backup…");
    const r = await fetch("/api/backup.zip", { headers: { "X-Scout-Code": LS.get("code", "") } });
    if (!r.ok) { toast(r.status === 403 ? "The backup is for admins" : `HTTP ${r.status}`); return; }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob()); a.download = `scout2429_backup_${new Date().toISOString().slice(0, 10)}.zip`; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  };
  $("#im").onclick = () => $("#if").click();
  $("#if").onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    try { const body = JSON.parse(await f.text()); const prefix = prompt("Label for their scouters (e.g. their team number)", "ally") || "ally";
      const r = await api(`/api/import?prefix=${encodeURIComponent(prefix)}`, { method: "POST", body: JSON.stringify(body) }); toast(`Imported ${r.imported} entries`); }
    catch (err) { toast(err.status === 403 ? (CFG.sso ? "Only an admin can do that" : "Import needs the admin code") : "Import failed: " + err.message, 3500); }
  };
}

// Handing the phone over: forget who this is and their code (an admin code must not stay on a scout's phone), and drop the cached
// API answers (the pick list among them). Queued submissions stay: they already carry their scouter's name and send with the next code.
async function logOff() {
  const n = (await showQueue()).wait;
  if (!confirm(`Log off ${LS.get("scouter", "") || "this phone"}?${n ? `\n${n} submissions are still waiting; they will send ${CFG.sso ? "when the phone is online" : "once the next scout enters the code"}.` : ""}`)) return;
  LS.set("scouter", ""); LS.set("code", ""); LS.set("signedName", "");
  try { if (window.caches) await caches.delete("scout2429-data-v1"); } catch (e) { /* no cache to clear */ }
  toast("Logged off"); location.hash = "#settings"; route();
}
// ------------------------------------------------------------------------------------------------------------------ router
function header() {
  $("#event-chip").textContent = ev() ? `${ev()} · ${us()}` : "no event";
  const who = LS.get("scouter", ""), w = $("#who-chip");
  w.hidden = !who; w.textContent = `${who} · log off`;
  const v = (location.hash.slice(1) || "teams").split("/")[0];
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("on", a.getAttribute("href").slice(1) === (v === "team" ? "teams" : v === "brief" ? "matches" : v)));}
// Signed in by e-mail: the scout's name comes from the team list (the same on every team site) unless this phone has been handed to
// someone else, who then types theirs.  Asked once per page load.
let NAMED = false;
async function nameFromList() {
  if (NAMED || !CFG.sso) return;
  NAMED = true;
  try {
    const r = await api("/api/check", { method: "POST" });
    if (r.name && (!LS.get("scouter", "") || LS.get("scouter", "") === LS.get("signedName", ""))) { LS.set("scouter", r.name); LS.set("signedName", r.name); }
  } catch (e) { /* offline or not signed in: keep what the phone has */ }
}
async function route() {
  await nameFromList();
  header();
  const [v, a, b] = (location.hash.slice(1) || "teams").split("/");
  const fn = { teams: viewTeams, team: viewTeam, matches: viewMatches, brief: viewBrief, plan: viewPlan, scout: viewScout, pit: viewPit, picks: viewPicks, crew: viewCrew, strategy: viewStrategy, settings: viewSettings }[v] || viewTeams;
  try { await fn(a, b); }
  catch (e) {
    view().innerHTML = e.status === 403
      ? (CFG.sso ? `<div class="panel"><h1>Not signed in</h1><p>Scout2429 is for <b>@lacanadaengineeringclub.org</b> addresses (and people the
          admins added). <a href="/cdn-cgi/access/logout">Sign in with your club e-mail</a>.</p></div>`
        : `<div class="panel"><h1>Team code needed</h1><p>Enter the code from your scouting lead in <a href="#settings">Settings</a>.</p></div>`)
      : `<div class="panel"><h1>Could not load</h1><p>${esc(e.message)}</p><p class="dim small">Check the event key in <a href="#settings">Settings</a>.</p></div>`;
  }
}
(async function start() {
  // the forms are built from /api/schema: keep a copy, so the site still opens with no signal even before the service worker has
  // cached anything (on a phone's first visit it does not control the page yet)
  try { CFG = await api("/api/config"); SCHEMA = await api("/api/schema"); LS.set("cfg", CFG); LS.set("schema", SCHEMA); }
  catch (e) {
    const cfg = LS.get("cfg", null), schema = LS.get("schema", null);
    if (!cfg || !schema) { view().innerHTML = `<p>Server unreachable: ${esc(e.message)}</p>`; return; }
    CFG = cfg; SCHEMA = schema;
  }
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  // ask the browser not to clear this site's storage when the phone runs low (best effort; installed home-screen apps usually get it)
  if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
  window.addEventListener("hashchange", route);
  $("#who-chip").onclick = logOff;
  $("#queue-chip").onclick = () => { location.hash = "#settings"; };
  $("#qrclose").onclick = qrBoxClose;
  try { await migrateOldQueue(); } catch (e) { /* the old queue stays in localStorage and is tried again next start */ }
  showQueue(); route(); flush();
})();

"use strict";
const $ = (id) => document.getElementById(id);
const logId = location.pathname.split("/").filter(Boolean).pop();
const embed = new URLSearchParams(location.search).get("embed") === "1";
if (embed) document.body.classList.add("embed");
$("back").href = "/" + (embed ? "?embed=1" : "");

let locked = false, me = { admin: false }, dataVersion = 0, meta = {}, t = 0, playing = false, loading = false, pending = false, lastWall = 0, frameWidth = 1280, ytPlayer = null, ytReady = false;
const api = (p) => `/api/logs/${logId}${p}`;

// ---------------------------------------------------------------- the replay: dashboard frames drawn by the server
function requestFrame() {
  if (loading) { pending = true; return; }
  loading = true;
  const img = $("stage");
  const done = () => { loading = false; if (pending) { pending = false; requestFrame(); } else if (playing) tick(); };
  img.onload = done; img.onerror = done;
  img.src = api(`/frame.jpg?t=${t.toFixed(2)}&w=${frameWidth}&v=${dataVersion}`);
}
function show(tt) {
  t = Math.max(meta.t_min, Math.min(meta.t_max, tt));
  $("slider").value = t;
  $("clock").textContent = t.toFixed(1) + " s";
  syncInfo();
  requestFrame();
}
function tick() {
  const now = performance.now();
  t += ((now - lastWall) / 1000) * parseFloat($("rate").value);
  lastWall = now;
  if (t >= meta.t_max) { stop(); show(meta.t_max); return; }
  show(t);
}
function play() {
  if (t >= meta.t_max - 0.2) t = meta.t_min;
  playing = true; lastWall = performance.now();
  $("play").innerHTML = "&#10074;&#10074; Pause";
  ytSeek(); if (ytReady) ytPlayer.playVideo();
  tick();
}
function stop() {
  playing = false; $("play").innerHTML = "&#9654; Play";
  if (ytReady) ytPlayer.pauseVideo();
}
$("play").addEventListener("click", () => (playing ? stop() : play()));
$("slider").addEventListener("input", (e) => { show(parseFloat(e.target.value)); });
$("slider").addEventListener("change", () => ytSeek());
$("quality").addEventListener("change", (e) => { frameWidth = parseInt(e.target.value, 10); show(t); });
document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" && e.target.type !== "range") return;
  if (e.key === " ") { e.preventDefault(); playing ? stop() : play(); }
  if (e.key === "ArrowLeft") { show(t - (e.shiftKey ? 10 : 1)); ytSeek(); }
  if (e.key === "ArrowRight") { show(t + (e.shiftKey ? 10 : 1)); ytSeek(); }
});

// ---------------------------------------------------------------- the YouTube match video, kept in step with the slider
function ytId(url) {
  const m = /(?:youtube\.com\/(?:watch\?v=|embed\/|live\/)|youtu\.be\/)([A-Za-z0-9_-]{11})/.exec(url || "");
  return m ? m[1] : "";
}
function ytSeek() {
  if (!ytReady) return;
  ytPlayer.seekTo(Math.max(0, (meta.offset || 0) + t), true);
  if (!playing) ytPlayer.pauseVideo();                      // seeking an unstarted player would start it
}

// ---------------------------------------------------------------- fine-tuning the sync (like the desktop app's -1 / -0.1 / +0.1 / +1 buttons)
const NUDGES = [-5, -1, -0.1, -0.033, 0.033, 0.1, 1, 5], STEPS = [-10, -1, -0.1, 0.1, 1, 10];
const fmt = (d) => (d > 0 ? "+" : "\u2212") + Math.abs(d) + (Math.abs(d) >= 1 ? " s" : "");
let saveTimer = null;
function syncInfo() {
  if (!meta || meta.offset === undefined) return;
  $("syncinfo").textContent = "Replay at " + t.toFixed(2) + " s = video at " + Math.max(0, (meta.offset || 0) + t).toFixed(2) + " s";
}
async function saveOffset() {
  const r = await fetch(api(""), { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ offset: meta.offset }) });
  $("syncmsg").className = "msg " + (r.ok ? "ok" : "bad");
  $("syncmsg").textContent = r.ok ? "Saved" : "Could not save the offset";
}
function setOffset(v) {
  meta.offset = Math.round(v * 1000) / 1000;
  $("ytoffset").value = meta.offset;
  $("syncmsg").textContent = "";
  syncInfo(); ytSeek();
  clearTimeout(saveTimer); saveTimer = setTimeout(saveOffset, 700);
}
function makeButtons(box, deltas, onclick) {
  box.replaceChildren(...deltas.map((d) => { const b = document.createElement("button"); b.className = "secondary"; b.textContent = fmt(d); b.addEventListener("click", () => onclick(d)); return b; }));
}
makeButtons($("nudges"), NUDGES, (d) => setOffset((meta.offset || 0) + d));
makeButtons($("steps"), STEPS, (d) => { show(t + d); ytSeek(); });
$("ytoffset").addEventListener("change", (e) => setOffset(parseFloat(e.target.value) || 0));
// auto-sync: the server downloads the video and finds the offset from the field sounds and the match clock on screen
let syncTimer = null;
function applyOffset(v, redLeft) {                  // the server already saved it
  meta.offset = v; $("ytoffset").value = v; syncInfo(); ytSeek();
  if (redLeft === true || redLeft === false) {      // the broadcast's side: the dashboard's field panel follows it
    const changed = meta.red_left !== redLeft;
    meta.red_left = redLeft; $("redleft").checked = redLeft;
    if (changed) dataChanged();
  }
}
async function pollSync() {
  clearTimeout(syncTimer);
  const r = await fetch(api("/sync"));
  if (!r.ok) return;
  const s = await r.json(), msg = $("autosyncmsg"), busy = s.status === "queued" || s.status === "running";
  $("autosync").disabled = busy || locked;
  if (busy) { msg.className = "msg warn"; msg.textContent = `${s.message || ""} ${Math.round((s.progress || 0) * 100)}%`; syncTimer = setTimeout(pollSync, 2000); return; }
  if (s.status === "done" && s.only_video) {
    msg.className = "msg ok"; msg.textContent = "The server's copy of the video is ready.";
    await refreshMeta(); setupYoutube();
  } else if (s.status === "done") {
    applyOffset(s.offset, s.red_left);
    msg.className = "msg " + (s.quality === "good" ? "ok" : s.quality === "fair" ? "warn" : "bad");
    msg.textContent = `Offset ${s.offset} s: ${s.message}.` + (s.red_left === true || s.red_left === false ? ` The video shows ${s.red_left ? "red" : "blue"} on the left.` : "")
      + " Check it against the video and fine-tune below.";
  } else if (s.status === "failed") { msg.className = "msg bad"; msg.textContent = "Auto-sync failed: " + (s.message || ""); }
  else { msg.className = "msg"; msg.textContent = ""; }
}
$("loadsource").addEventListener("click", async () => {
  const r = await fetch(api("/source"), { method: "POST" });
  if (!r.ok) { const j = await r.json().catch(() => ({})); $("autosyncmsg").className = "msg bad"; $("autosyncmsg").textContent = j.detail || "Could not start the download"; return; }
  pollSync();
});
$("autosync").addEventListener("click", async () => {
  const msg = $("autosyncmsg");
  if ($("yturl").value.trim() !== (meta.youtube_url || "")) { msg.className = "msg bad"; msg.textContent = "Save the YouTube link first (Save, under Details)."; return; }
  const r = await fetch(api("/sync"), { method: "POST" });
  if (!r.ok) { const j = await r.json().catch(() => ({})); msg.className = "msg bad"; msg.textContent = j.detail || "Could not start the auto-sync"; return; }
  pollSync();
});
$("syncnow").addEventListener("click", () => {
  if (!ytReady) { $("syncmsg").className = "msg bad"; $("syncmsg").textContent = "Load the video first"; return; }
  setOffset(ytPlayer.getCurrentTime() - t);
});
// an uploaded clip plays in a native <video>, driven through the same few calls as the YouTube player (seekTo / playVideo / pauseVideo / getCurrentTime)
function useNative(url) {
  const v = $("clipvid");
  if (v.dataset.src === url) return;
  v.dataset.src = url; v.src = url; ytReady = false;
  ytPlayer = {
    seekTo: (s) => { v.currentTime = s; },
    playVideo: () => { v.playbackRate = parseFloat($("rate").value) || 1; v.play().catch(() => {}); },
    pauseVideo: () => v.pause(),
    getCurrentTime: () => v.currentTime,
  };
  v.addEventListener("loadedmetadata", () => { ytReady = true; ytSeek(); });
  v.addEventListener("error", () => { $("syncmsg").className = "msg bad"; $("syncmsg").textContent = "The browser could not play the clip"; });
}
function setupYoutube() {
  const id = ytId(meta.youtube_url);
  // what plays beside the replay: an uploaded clip, else the server's own copy of the YouTube video (no YouTube title over the match clock), else YouTube
  const native = meta.clip_ready ? api("/clip") : meta.source_ready && id ? api("/source?u=" + id) : "";
  $("ytbox").hidden = !(id || native);
  $("sbs").classList.toggle("has-video", !!(id || native));
  $("clipvid").hidden = !native; $("yt").hidden = !!native;
  $("loadsource").hidden = !(id && !native);
  if (native) { useNative(native); return; }
  const v = $("clipvid");
  if (v.dataset.src) { v.pause(); v.removeAttribute("src"); v.dataset.src = ""; ytReady = false; }      // back to YouTube: the native copy is gone
  if (!id) return;
  const start = Math.max(0, Math.floor((meta.offset || 0) + Math.max(0, t)));
  $("yt").src = `https://www.youtube.com/embed/${id}?enablejsapi=1&start=${start}&rel=0&playsinline=1&origin=${encodeURIComponent(location.origin)}`;
  const boot = () => { ytPlayer = new YT.Player("yt", { events: { onReady: () => { ytReady = true; } } }); };
  if (window.YT && window.YT.Player) boot();
  else { window.onYouTubeIframeAPIReady = boot; const s = document.createElement("script"); s.src = "https://www.youtube.com/iframe_api"; document.head.appendChild(s); }
}

// ---------------------------------------------------------------- tabs
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".tabs button").forEach((x) => { x.classList.toggle("on", x === b); x.classList.toggle("secondary", x !== b); });
  document.querySelectorAll(".pane").forEach((p) => p.classList.toggle("on", p.id === "pane-" + b.dataset.pane));
  if (b.dataset.pane === "report" && !$("reportframe").src) $("reportframe").src = api("/report");
  if (b.dataset.pane !== "replay") stop();
}));

// ---------------------------------------------------------------- the MP4
function videoPane() {
  const mp4 = meta.mp4 || {}, ready = mp4.status === "ready";
  const v = "v=" + Math.round(mp4.rendered_at || 0);                         // a new render has a new address: the browser never keeps the old picture
  $("videobox").innerHTML = ready
    ? `<video controls preload="metadata" src="${api("/video?" + v)}"></video><div class="row"><a class="btn" href="${api("/video?download=1&" + v)}">Download MP4</a><span class="dim">${mp4.with_video ? "with the match video" : "dashboard only, without the match video"}</span></div>`
    : 'No MP4 yet. Use <b>Render MP4</b> on the right.';
  const banner = $("mp4banner");                                              // the finished video is the first thing on the page
  banner.hidden = !ready;
  if (ready) banner.textContent = "\u25B6 Watch the processed MP4" + (mp4.with_video ? " (with the match video)" : " (dashboard only)");
  $("mp4tab").classList.toggle("ready", ready);
}
$("mp4banner").addEventListener("click", (e) => { e.preventDefault(); $("mp4tab").click(); window.scrollTo({ top: 0, behavior: "smooth" }); });
async function pollRender() {
  const r = await fetch(api("/render"));
  if (!r.ok) return;
  const s = await r.json();
  const busy = s.status === "queued" || s.status === "rendering";
  $("prog").hidden = !busy; $("prog").value = s.progress || 0;
  $("cancel").hidden = !busy; $("render").disabled = busy || locked;
  $("rendermsg").className = "msg " + (s.status === "ready" ? "ok" : s.status === "failed" ? "bad" : "dim");
  $("rendermsg").textContent = busy ? `${s.status}: ${s.message || ""} ${Math.round((s.progress || 0) * 100)}%` + (s.then ? `. Another render, ${s.then}, starts right after this one.` : "")
    : s.status === "ready" ? `Ready (${(s.bytes / 1048576).toFixed(1)} MB, ${s.with_video ? "with the match video" : "dashboard only"}, rendered in ${s.seconds}s)${s.message && /kept/.test(s.message) ? ". " + s.message : ""}`
    : s.status === "failed" ? `Failed: ${s.error || ""}` : s.status === "cancelled" ? "Cancelled" : "";
  if (busy) setTimeout(pollRender, 2000);
  else if (s.status === "ready" && (s.rendered_at || 0) !== ((meta.mp4 || {}).rendered_at || 0)) { meta = await (await fetch(api(""))).json(); videoPane(); }   // also when a new render replaced a ready one
}
$("render").addEventListener("click", async () => {
  const r = await fetch(api("/render"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ with_video: $("withvideo").checked }) });
  if (!r.ok) { const j = await r.json().catch(() => ({})); $("rendermsg").className = "msg bad"; $("rendermsg").textContent = j.detail || "Could not start the render"; return; }
  pollRender();
});
$("cancel").addEventListener("click", async () => { await fetch(api("/render"), { method: "DELETE" }); });

// ---------------------------------------------------------------- the other robots, found in the video by a separate program on the server
let findTimer = null;
async function pollFind() {
  clearTimeout(findTimer);
  const r = await fetch(api("/robots/find"));
  if (!r.ok) return;
  const s = await r.json(), busy = s.status === "queued" || s.status === "running", msg = $("findmsg");
  const there = (meta.robot_finder || {}).running;
  $("findstep").hidden = !(there || busy || s.status === "failed");
  $("findprog").hidden = !busy; $("findprog").value = s.progress || 0;
  $("stopfind").hidden = !busy || locked; $("findrobots").disabled = busy || locked || !there;
  msg.className = "msg " + (s.status === "done" ? "ok" : s.status === "failed" ? "bad" : "dim");
  const shown = Object.entries(s.shown || {}).filter(([team]) => team !== "2429").map(([team, share]) => `${team} ${Math.round(share * 100)}%`).join(", ");
  msg.textContent = busy ? s.message || s.status : s.status === "done" ? `Found. Shown for this share of the match: ${shown}. Render the MP4 again to see them there.` : s.status === "failed" ? `Failed: ${s.message}` : "";
  if (busy) findTimer = setTimeout(pollFind, 4000);
  else if (s.status === "done" && !meta.robots_ready) { await refreshMeta(); adminState(); dataChanged(); }
}
$("findrobots").addEventListener("click", async () => {
  const r = await fetch(api("/robots/find"), { method: "POST" });
  if (!r.ok) { const j = await r.json().catch(() => ({})); $("findmsg").className = "msg bad"; $("findmsg").textContent = j.detail || "Could not start"; return; }
  meta.robots_ready = false;                                   // so the new positions are shown when they arrive
  pollFind();
});
$("stopfind").addEventListener("click", async () => { await fetch(api("/robots/find"), { method: "DELETE" }); pollFind(); });

// ---------------------------------------------------------------- The Blue Alliance
async function findTba(auto) {
  const msg = $("tbamsg"), sel = $("tbavideos");
  msg.className = "msg"; msg.textContent = "Looking up the match…";
  const r = await fetch(api("/tba"), { method: "POST" });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { msg.className = "msg bad"; msg.textContent = auto ? "" : (j.detail || "Could not look it up"); return; }
  if (!j.key) { msg.className = "msg dim"; msg.textContent = auto ? "" : "Practice matches are not on The Blue Alliance."; return; }
  if (!j.videos.length) { msg.className = "msg dim"; msg.textContent = "No video posted yet for " + j.key + "."; return; }
  meta = j.meta; $("yturl").value = meta.youtube_url || ""; setupYoutube();
  pollSync();                                       // the server lines the new video up by itself: show it
  msg.className = "msg ok"; msg.textContent = j.key + ": " + j.videos.length + " video" + (j.videos.length > 1 ? "s" : "");
  sel.hidden = j.videos.length < 2;
  sel.replaceChildren(...j.videos.map((u, i) => { const o = document.createElement("option"); o.value = u; o.textContent = "Video " + (i + 1) + ": " + u; o.selected = u === meta.youtube_url; return o; }));
}
$("tba").addEventListener("click", () => findTba(false));
$("tbavideos").addEventListener("change", (e) => { $("yturl").value = e.target.value; $("save").click(); });

// ---------------------------------------------------------------- details
$("save").addEventListener("click", async () => {
  const body = { title: $("titlein").value, youtube_url: $("yturl").value.trim(), offset: parseFloat($("ytoffset").value) || 0, red_left: $("redleft").checked,
                 battery: $("batteryin").value.trim() };
  const r = await fetch(api(""), { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  $("savemsg").className = "msg " + (r.ok ? "ok" : "bad");
  $("savemsg").textContent = r.ok ? "Saved" : (j.detail || "Could not save");
  if (r.ok) { const redChanged = meta.red_left !== j.red_left; meta = j; $("title").textContent = j.title; setupYoutube(); if (redChanged) show(t); }
});
// ---------------------------------------------------------------- hoot / console files and what was made from them
function line(text, cls) { const d = document.createElement("div"); d.textContent = text; if (cls) d.className = cls; return d; }
function filesInfo() {
  const h = meta.hoot || {}, rows = [];
  if (h.status === "ready") rows.push(line("CTRE hoot: used (" + (meta.hoot_files || []).join(", ") + "; clock offset " + (h.offset >= 0 ? "+" : "") + h.offset + " s)", "ok"));
  else if (h.status === "failed") rows.push(line("CTRE hoot: not used. " + (h.error || ""), "bad"));
  else if (h.status === "converting" || h.status === "pending") rows.push(line("CTRE hoot: converting…", "warn"));
  else rows.push(line("CTRE hoot: none"));
  (h.warnings || []).forEach((w) => rows.push(line("  " + w, "warn")));
  rows.push((meta.console_files || []).length ? line("Console log: " + meta.console_files.join(", "), "ok") : line("Console log: none"));
  const rp = meta.report || {};
  rows.push(meta.report_ready ? line("Report: ready", "ok") : rp.status === "building" ? line("Report: building…", "warn") : rp.status === "failed" ? line("Report: failed. " + (rp.error || ""), "bad") : line("Report: not built"));
  $("filesinfo").replaceChildren(...rows);
}
let metaTimer = null;
async function refreshMeta() {                      // only what the server computes: the person's edits (link, offset) are left alone
  clearTimeout(metaTimer);
  const r = await fetch(api(""));
  if (!r.ok) return;
  const fresh = await r.json();
  const wasReady = (meta.mp4 || {}).status === "ready";
  for (const k of ["mp4", "hoot", "report", "report_ready", "hoot_files", "console_files", "tier", "clip", "clip_ready", "robots", "robots_ready", "robot_finder", "source_ready", "match13"]) meta[k] = fresh[k];
  filesInfo();
  if (wasReady !== ((meta.mp4 || {}).status === "ready")) videoPane();
  const h = (meta.hoot || {}).status;
  if (h === "converting" || h === "pending" || (meta.report || {}).status === "building") metaTimer = setTimeout(refreshMeta, 3000);
}
function dataChanged() {                            // frames and the report were made from the old data
  dataVersion += 1; $("reportframe").removeAttribute("src"); show(t);
}
$("addbtn").addEventListener("click", async () => {
  const files = [...$("addfiles").files], msg = $("filesmsg");
  if (!files.length) { msg.className = "msg bad"; msg.textContent = "Choose a .hoot or console .log file first"; return; }
  for (const f of files) {
    msg.className = "msg"; msg.textContent = "Uploading " + f.name + " (" + (f.size / 1048576).toFixed(1) + " MB)…";
    const fd = new FormData(); fd.append("files", f);
    const r = await fetch(api("/attach"), { method: "POST", body: fd });
    if (!r.ok) { const j = await r.json().catch(() => ({})); msg.className = "msg bad"; msg.textContent = f.name + ": " + (j.detail || "upload failed (" + r.status + ")"); return; }
  }
  $("addfiles").value = ""; msg.className = "msg ok"; msg.textContent = "Added; processing…";
  dataChanged(); refreshMeta();
});
$("reprocess").addEventListener("click", async () => {
  await fetch(api("/reprocess"), { method: "POST" });
  $("filesmsg").className = "msg"; $("filesmsg").textContent = "Rebuilding…";
  dataChanged(); setTimeout(refreshMeta, 800);
});

// ---------------------------------------------------------------- admin: delete bad data
async function adminDelete(what, path, question) {
  if (!confirm(question)) return;
  const r = await fetch(api(path), { method: "DELETE" });
  if (!r.ok) { const j = await r.json().catch(() => ({})); alert(j.detail || "Could not delete"); return; }
  if (what === "hoot" || what === "console" || what === "robots") dataChanged();
  await refreshMeta(); pollRender();
  $("filesmsg").className = "msg ok"; $("filesmsg").textContent = "Deleted the " + what;
}
$("delmp4").addEventListener("click", () => adminDelete("MP4", "/video", "Delete the rendered MP4? The match and its report stay; it can be rendered again."));
$("delreport").addEventListener("click", () => adminDelete("report", "/report", "Delete the stored report? Use Rebuild report to make it again."));
$("delhoot").addEventListener("click", () => adminDelete("hoot", "/hoot", "Delete the uploaded hoot files and what was made from them? The report is rebuilt without them."));
$("delconsole").addEventListener("click", () => adminDelete("console", "/console", "Delete the console log? The report is rebuilt without it."));

function showOdds() { $("oddsbox").innerHTML = oddsCard(meta); }
$("odds").addEventListener("click", async () => {
  $("oddsmsg").className = "msg"; $("oddsmsg").textContent = "Asking match13…";
  const r = await fetch(api("/match13"), { method: "POST" });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { $("oddsmsg").className = "msg bad"; $("oddsmsg").textContent = j.detail || "Could not refresh (" + r.status + ")"; return; }
  meta.match13 = j; showOdds(); $("oddsmsg").textContent = "";
});
// an important match's video, sync and MP4 are prepared with effort: only an admin may change them (the server refuses anyone else; this just says so up front)
function lockIfImportant() {
  locked = meta.tier === "important" && !me.admin;
  $("lockedmsg").hidden = !locked;
  if (!locked) return;
  for (const id of ["tba", "odds", "yturl", "loadsource", "autosync", "ytoffset", "syncnow", "withvideo", "render", "cancel", "titlein", "redleft", "batteryin", "save",
                    "addfiles", "addbtn", "reprocess"]) $(id).disabled = true;
  document.querySelectorAll("#nudges button").forEach((b) => { b.disabled = true; });
}
function adminState() {
  $("tiersel").value = meta.tier || "important";
  $("delclip").hidden = !meta.clip_ready;
  $("clipmsg").className = "msg"; $("clipmsg").textContent = meta.clip_ready ? "Clip uploaded (" + (((meta.clip || {}).bytes || 0) / 1048576).toFixed(1) + " MB)" : "";
  $("delrobots").hidden = !meta.robots_ready;
  $("robotsmsg").className = "msg"; $("robotsmsg").textContent = meta.robots_ready ? "Shown: " + ((meta.robots || {}).teams || []).join(", ") : "";
}
$("tiersel").addEventListener("change", async (e) => {
  const r = await fetch(api(""), { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tier: e.target.value }) });
  $("tiermsg").className = "msg " + (r.ok ? "ok" : "bad"); $("tiermsg").textContent = r.ok ? "Saved" : "Could not change the list";
  if (r.ok) meta.tier = e.target.value;
});
$("clipfile").addEventListener("change", async (e) => {
  const f = e.target.files[0]; e.target.value = "";
  if (!f) return;
  $("clipmsg").className = "msg"; $("clipmsg").textContent = "Uploading " + f.name + "…";
  const fd = new FormData(); fd.append("clip", f);
  const r = await fetch(api("/clip"), { method: "POST", body: fd });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { $("clipmsg").className = "msg bad"; $("clipmsg").textContent = j.detail || "Upload failed (" + r.status + ")"; return; }
  meta = j; setupYoutube(); adminState();
  $("clipmsg").className = "msg ok"; $("clipmsg").textContent += ". Run Auto-sync or set the offset, then tick Include the match video and Render MP4.";
});
$("robotsfile").addEventListener("change", async (e) => {
  const f = e.target.files[0]; e.target.value = "";
  if (!f) return;
  $("robotsmsg").className = "msg"; $("robotsmsg").textContent = "Uploading " + f.name + "…";
  const fd = new FormData(); fd.append("robots", f);
  const r = await fetch(api("/robots"), { method: "POST", body: fd });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { $("robotsmsg").className = "msg bad"; $("robotsmsg").textContent = j.detail || "Upload failed (" + r.status + ")"; return; }
  await refreshMeta(); adminState(); dataChanged();
  $("robotsmsg").className = "msg ok"; $("robotsmsg").textContent += ". Render the MP4 again to show them there.";
});
$("delrobots").addEventListener("click", () => adminDelete("robots", "/robots", "Delete the other robots' positions? The match stays; render the MP4 again to remove them there.").then(refreshMeta).then(adminState));
$("delclip").addEventListener("click", () => adminDelete("clip", "/clip", "Delete the uploaded match clip?").then(refreshMeta).then(() => {
  if (!meta.clip_ready) { const v = $("clipvid"); v.removeAttribute("src"); v.dataset.src = ""; ytPlayer = null; ytReady = false; }
  setupYoutube(); adminState();
}));

$("del").addEventListener("click", async () => {
  if (!confirm("Delete this match and its video, report and data? This cannot be undone.")) return;
  const r = await fetch(api(""), { method: "DELETE" });
  if (r.ok) location.href = "/" + (embed ? "?embed=1" : "");
});

(async function init() {
  const r = await fetch(api(""));
  if (!r.ok) { $("title").textContent = "No such log"; return; }
  meta = await r.json();
  document.title = meta.title || "Scope2429 replay";
  $("title").textContent = meta.title || meta.filename;
  $("titlein").value = meta.title || ""; $("yturl").value = meta.youtube_url || ""; $("ytoffset").value = meta.offset || 0; $("redleft").checked = meta.red_left !== false;
  $("batteryin").value = meta.battery || "";
  $("batteryin").placeholder = meta.battery_auto ? `from the robot: ${meta.battery_auto}` : "not recorded (e.g. 2026-C)";   // the driver picked it on the dashboard
  fetch("/api/batteries").then((b) => b.ok ? b.json() : { batteries: [] }).then((b) => {
    $("batterylist").replaceChildren(...b.batteries.map((x) => { const o = document.createElement("option"); o.value = x; return o; }));
  }).catch(() => { /* the box still takes a typed id */ });
  $("slider").min = meta.t_min; $("slider").max = meta.t_max;
  videoPane(); setupYoutube(); pollRender(); filesInfo();
  try { me = await (await fetch("/api/me")).json(); } catch (e) { /* not an admin as far as the page knows; the server decides anyway */ }
  renderAuth(me);
  $("admincard").hidden = !me.admin;
  lockIfImportant();
  $("withvideo").checked = !!(meta.youtube_url || meta.clip_ready);          // the usual case: render with the match video
  adminState(); showOdds();
  if (meta.tier === "important" && !me.admin) { $("title").textContent += " (important: only an admin can change it)"; }
  const h0 = (meta.hoot || {}).status;
  if (h0 === "converting" || h0 === "pending" || (meta.report || {}).status === "building") refreshMeta();
  if (["queued", "running"].includes((meta.sync || {}).status)) pollSync();
  pollFind();
  const tab = new URLSearchParams(location.search).get("tab");
  const tabButton = tab && document.querySelector('.tabs button[data-pane="' + tab + '"]');
  if (tabButton) tabButton.click();
  else if ((meta.mp4 || {}).status === "ready") $("mp4tab").click();             // a finished video opens first; the replay is one click away
  show(0);
  if (!meta.youtube_url) findTba(true);                     // quietly try The Blue Alliance for a log without a video yet
})();

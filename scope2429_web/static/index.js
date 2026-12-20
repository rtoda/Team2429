"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const embed = new URLSearchParams(location.search).get("embed") === "1";
if (embed) document.body.classList.add("embed");
const q = embed ? "?embed=1" : "";

let me = { user: "", admin: false }, logs = [], timer = null, tier = "important";

// ---------------------------------------------------------------- the archive table
function busy(m) {
  const s = (m.mp4 || {}).status;
  return s === "queued" || s === "rendering" || (m.report || {}).status === "building" || (m.hoot || {}).status === "converting" || (m.hoot || {}).status === "pending";
}
function processedCell(m) {
  const mp4 = m.mp4 || {}, view = `/view/${esc(m.id)}`;
  if (mp4.status === "ready") return `<a class="btn mp4link" href="/api/logs/${esc(m.id)}/video" target="_blank" rel="noopener">&#9654; Watch MP4</a>`;
  if (mp4.status === "queued" || mp4.status === "rendering") return `<span class="warn">rendering ${Math.round((mp4.progress || 0) * 100)}%</span>`;
  if (mp4.status === "failed") return `<a class="bad" href="${view}${q}" title="${esc(mp4.error)}">failed</a>`;
  return '<span class="dim">&mdash;</span>';
}
function reportCell(m) {
  if (m.report_ready) return `<a href="/report/${esc(m.id)}" target="_blank" rel="noopener">Report</a>`;
  const s = (m.report || {}).status;
  if (s === "building") return '<span class="warn">building&hellip;</span>';
  if (s === "waiting" || (m.missing_files || []).length) return `<span class="warn" title="Processing starts when the .wpilog, .hoot and console .log are all here">waiting for ${esc((m.missing_files || (m.report || {}).missing || []).join(" and "))}</span>`;
  if (s === "failed") return `<span class="bad" title="${esc((m.report || {}).error)}">failed</span>`;
  return '<span class="dim">&mdash;</span>';
}
function dataCell(m) {
  const out = [], h = m.hoot || {};
  if (h.status === "ready") out.push('<span class="pill ok" title="CTRE hoot converted and used">hoot</span>');
  else if (h.status === "failed") out.push(`<span class="pill bad" title="${esc(h.error)}">hoot failed</span>`);
  else if (h.status === "converting" || h.status === "pending") out.push('<span class="pill warn">hoot&hellip;</span>');
  if ((m.console_files || []).length) out.push('<span class="pill ok" title="robot console log">console</span>');
  const miss = m.missing_files || [];
  if (miss.length) {
    out.length = 0;
    out.push('<span class="pill ok" title="robot log">wpilog</span>');
    out.push(miss.includes(".hoot") ? '<span class="pill bad" title="missing: drop the CTRE .hoot of this match">no .hoot</span>' : '<span class="pill ok">hoot</span>');
    out.push(miss.includes("console .log") ? '<span class="pill bad" title="missing: drop the robot console_*.log of this match">no console .log</span>' : '<span class="pill ok">console</span>');
    out.push(`<button class="secondary" data-anyway="${esc(m.id)}" title="This boot has no such file: process the match without it">Process anyway</button>`);
  }
  return out.join(" ") || '<span class="dim">&mdash;</span>';
}
function matchCell(m) {
  const main = m.match_info || m.match_label || m.title || m.filename;
  const sub = m.event_label || m.event || (m.kind === "drive" ? "no event (shop or practice field)" : "");
  return `<a href="/view/${esc(m.id)}${q}"><b>${esc(main)}</b></a><div class="dim">${esc(sub)}</div>`;
}
function row(m) {
  const color = (m.color || "").toLowerCase();
  const del = me.admin || m.tier === "practice" ? `<button class="secondary danger" data-del="${esc(m.id)}" title="Delete this match and everything made from it">Delete</button>` : "";
  const move = me.admin ? `<button class="secondary" data-tier="${m.tier === "important" ? "practice" : "important"}" data-id="${esc(m.id)}">${m.tier === "important" ? "Demote" : "Promote"}</button>` : "";
  return `<tr>
    <td class="nowrap" title="${esc(m.has_match && m.when_local ? "match started " + m.when_local : "")}">${esc(m.log_local || m.when_local || ((m.log_time || "").slice(0, 16) + " UTC"))}</td>
    <td>${matchCell(m)}</td>
    <td><span class="pill ${color === "red" ? "red" : color === "blue" ? "blue" : ""}">${esc(m.alliance)}</span></td>
    <td class="teams">${teamsCell(m)}</td><td>${oddsCell(m)}</td><td class="nowrap">${resultCell(m)}</td>
    <td>${processedCell(m)}</td><td>${reportCell(m)}</td><td>${dataCell(m)}</td>
    <td class="nowrap">${move} ${del}</td></tr>`;
}
function render() {
  const text = $("search").value.trim().toLowerCase(), ev = $("eventfilter").value, kind = $("kindfilter").value;
  const isKind = (m) => !kind || (kind === "comp" ? ["qual", "playoff"].includes(m.kind) : m.kind === kind);
  for (const t of ["important", "practice"]) $("n-" + t).textContent = "(" + logs.filter((m) => m.tier === t).length + ")";
  document.querySelectorAll("#tiers button").forEach((b) => b.classList.toggle("on", b.dataset.tier === tier));
  const inTier = logs.filter((m) => m.tier === tier);
  const shown = inTier.filter((m) => isKind(m) && (!ev || (m.event_label || m.event) === ev)
    && (!text || [m.title, m.match_full, m.match_info, m.event_label, m.alliance, m.filename].join(" ").toLowerCase().includes(text)));
  $("count").textContent = shown.length === inTier.length ? inTier.length + " matches" : shown.length + " of " + inTier.length;
  $("rows").innerHTML = shown.length ? shown.map(row).join("") : `<tr><td colspan="10" class="dim">${inTier.length ? "No match fits that search." : tier === "important" ? "Nothing important yet. An admin can promote a practice log." : "No practice logs yet. Add one above."}</td></tr>`;
}
async function load() {
  clearTimeout(timer);
  const r = await fetch("/api/logs");
  if (!r.ok) { $("rows").innerHTML = '<tr><td colspan="10" class="bad">Could not load the list (' + r.status + ")</td></tr>"; return; }
  logs = await r.json();                                        // newest first
  const events = [...new Set(logs.map((m) => m.event_label || m.event).filter(Boolean))].sort();
  const sel = $("eventfilter"), keep = sel.value;
  sel.replaceChildren(new Option("All events", ""), ...events.map((e) => new Option(e, e)));
  sel.value = events.includes(keep) ? keep : "";
  render();
  if (me.admin) fillBatchEvents();
  if (logs.some(busy)) timer = setTimeout(load, 4000);          // processing in the background: keep the table current
}
$("search").addEventListener("input", render);
$("eventfilter").addEventListener("change", render);
$("kindfilter").addEventListener("change", render);
$("tiers").addEventListener("click", (e) => { if (e.target.dataset.tier) { tier = e.target.dataset.tier; render(); } });
$("rows").addEventListener("click", async (e) => {
  if (e.target.dataset && e.target.dataset.id) {                // admin: promote / demote
    const r = await fetch("/api/logs/" + e.target.dataset.id, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tier: e.target.dataset.tier }) });
    if (!r.ok) { const j = await r.json().catch(() => ({})); alert(j.detail || "Could not change the list"); }
    return load();
  }
  if (e.target.dataset && e.target.dataset.anyway) {
    if (!confirm("Process this match without the missing file? The report and video will not have what that file holds.")) return;
    const r = await fetch("/api/logs/" + e.target.dataset.anyway + "/process-anyway", { method: "POST" });
    if (!r.ok) { const j = await r.json().catch(() => ({})); alert(j.detail || "Could not start"); }
    return load();
  }
  const id = e.target.dataset && e.target.dataset.del;
  if (!id) return;
  const m = logs.find((x) => x.id === id);
  if (!confirm("Delete " + (m ? m.title : "this match") + " and its video, report and data? This cannot be undone.")) return;
  const r = await fetch("/api/logs/" + id, { method: "DELETE" });
  if (!r.ok) { const j = await r.json().catch(() => ({})); alert(j.detail || "Could not delete"); }
  load();
});

// ---------------------------------------------------------------- adding a match: the .wpilog first, then each extra file on its own
const msg = $("upmsg");
function say(text, cls) { msg.className = "msg " + (cls || ""); msg.textContent = text; }
const mb = (f) => (f.size / 1048576).toFixed(1) + " MB";

async function postJson(url, body) {
  const r = await fetch(url, { method: "POST", body });
  const j = await r.json().catch(() => ({}));
  return { ok: r.ok, status: r.status, j };
}
// a .hoot / console .log dropped without its .wpilog: the server finds the match it belongs to (a hoot by the CAEL_Q13 in its name, a console log by robot boot)
async function attachToMatches(extras) {
  const lines = []; let bad = false;
  for (const f of extras) {
    say("Uploading " + f.name + " (" + mb(f) + ")…");
    const fd = new FormData(); fd.append("files", f);
    const r = await postJson("/api/attach", fd);
    if (!r.ok) return say(f.name + ": " + (r.j.detail || "upload failed (" + r.status + ")"), "bad");
    const res = r.j.results[0];
    if (res.matches.length) lines.push(f.name + " added to " + res.matches.map((m) => m.title || m.id).join(", "));
    else { bad = true; lines.push(f.name + ": " + res.why); }
  }
  say(lines.join("  "), bad ? "bad" : "ok");
  load();
}
async function addFiles(fileList) {
  const files = [...fileList];
  const logsIn = files.filter((f) => /\.wpilog$/i.test(f.name));
  const extras = files.filter((f) => /\.(hoot|log)$/i.test(f.name) && !/\.wpilog$/i.test(f.name));
  const unknown = files.filter((f) => !logsIn.includes(f) && !extras.includes(f));
  if (unknown.length) return say("Only .wpilog, .hoot and console .log files can be added (not " + unknown[0].name + ").", "bad");
  if (!logsIn.length) return extras.length ? attachToMatches(extras) : say("Choose the match's .wpilog, or a .hoot / console .log for a match that is already here.", "bad");
  const notes = []; let waiting = false;
  for (const log of logsIn) {
    say("Uploading " + log.name + " (" + mb(log) + ") and reading it…");
    const fd = new FormData(); fd.append("log", log);
    const hoots = logsIn.length === 1 ? extras.filter((f) => /\.hoot$/i.test(f.name)) : [], cons = logsIn.length === 1 ? extras.filter((f) => !/\.hoot$/i.test(f.name)) : [];
    for (const h of hoots) fd.append("hoot", h);
    if (cons.length) fd.append("console", cons[0]);                // the first .log rides along; any more are attached below
    const up = await postJson("/api/upload", fd);
    if (!up.ok) return say(log.name + ": " + (up.j.detail || "upload failed (" + up.status + ")"), "bad");
    notes.push((up.j.created ? "Added " : "Already had ") + (up.j.title || up.j.filename));
    if (logsIn.length === 1) {
      for (const f of cons.slice(1)) {
        say("Uploading " + f.name + " (" + mb(f) + ")…");
        const fd2 = new FormData(); fd2.append("files", f);
        const at = await postJson("/api/logs/" + up.j.id + "/attach", fd2);
        if (!at.ok) return say(f.name + ": " + (at.j.detail || "upload failed (" + at.status + ")"), "bad");
      }
      if (extras.length) notes.push(extras.length + " extra file" + (extras.length > 1 ? "s" : ""));
      const miss = up.j.missing_files || [];
      if (miss.length) { notes.push("waiting for the " + miss.join(" and ") + ": processing starts when all three files are here"); waiting = true; }
    } else if (!up.j.missing_files || up.j.missing_files.length) waiting = true;
  }
  if (logsIn.length > 1 && extras.length) notes.push("the .hoot / console files were not added: with several logs, add them from each match's page");
  say(notes.join("; ") + (waiting ? "." : ". Processing continues on the server."), waiting ? "bad" : "ok");
  tier = "practice";                                            // new uploads start in Practice: show them
  load();
}
$("logfile").addEventListener("change", (e) => { addFiles(e.target.files); e.target.value = ""; });
const drop = $("drop");
["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
// Files dropped anywhere on the page are added (capture phase, so no file box can take the drop; and the browser never opens the file instead).
window.addEventListener("dragover", (e) => e.preventDefault(), true);
window.addEventListener("drop", (e) => {
  e.preventDefault(); e.stopPropagation();
  if (e.dataTransfer && e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
}, true);

// the instructions stay open for a newcomer, and stay closed once someone has closed them (this browser only)
const howto = $("howto");
try { if (localStorage.getItem("howto-closed") === "1") howto.open = false; } catch (e) { /* storage blocked: stay open */ }
howto.addEventListener("toggle", () => { try { localStorage.setItem("howto-closed", howto.open ? "0" : "1"); } catch (e) { /* ignore */ } });

// ---------------------------------------------------------------- a whole event at once (admins; the server's batch.py)
let batchTimer = null;
const BATCH_STEPS = ["video", "sync", "robots", "render"];
function fillBatchEvents() {
  const events = [...new Set(logs.filter((m) => m.has_match).map((m) => m.event_label || m.event).filter(Boolean))].sort();
  const sel = $("batchevent"), keep = sel.value;
  sel.replaceChildren(...events.map((e) => new Option(e + " (" + logs.filter((m) => m.has_match && (m.event_label || m.event) === e).length + " matches)", e)));
  if (events.includes(keep)) sel.value = keep;
  $("batchgo").disabled = !events.length;
}
function batchCell(v) {
  if (!v) return '<span class="dim">&mdash;</span>';
  const cls = v.startsWith("failed") ? "bad" : v.startsWith("skipped") || v === "stopped" ? "warn" : v === "done" || v === "found" || v === "had" ? "ok" : "";
  const i = v.indexOf(":"), word = i < 0 ? v : v.slice(0, i), why = i < 0 ? "" : v.slice(i + 1).trim();
  return `<span class="${cls}">${esc(v === "had" ? "already done" : word)}</span>` + (why ? `<div class="dim why">${esc(why)}</div>` : "");
}
async function loadBatch() {
  clearTimeout(batchTimer);
  const r = await fetch("/api/batch");
  if (!r.ok) return;
  const b = await r.json(), live = b.status === "running" || b.status === "stopping";
  $("batchgo").hidden = live; $("batchstop").hidden = !live;
  if (b.status === "none") { $("batchmsg").textContent = b.robot_finder && !b.robot_finder.running ? "The robot finder is not running on the server: leave out Find robots, or start it." : ""; return; }
  const left = (b.matches || []).filter((m) => BATCH_STEPS.some((s) => (m[s] || "").startsWith("running") || m[s] === "queued")).length;
  $("batchmsg").className = "msg " + (b.status === "failed" ? "bad" : "");
  $("batchmsg").textContent = `${b.event}: ${b.message}` + (live && left ? `, ${left} in progress` : "") + (b.by ? ` · started by ${b.by}` : "");
  $("batchtable").hidden = false;
  $("batchrows").innerHTML = (b.matches || []).map((m) => `<tr><td><a href="/view/${esc(m.id)}${q}">${esc(m.title)}</a></td>` +
    BATCH_STEPS.map((s) => `<td>${s in m ? batchCell(m[s]) : '<span class="dim">not asked</span>'}</td>`).join("") + "</tr>").join("");
  if (live) batchTimer = setTimeout(loadBatch, 5000);
  else if (b.status !== "none") load();                         // the table shows the new videos
}
$("batchgo").addEventListener("click", async () => {
  const steps = [...document.querySelectorAll(".batchstep")].filter((c) => c.checked).map((c) => c.value);
  const event = $("batchevent").value, redo = $("batchredo").checked;
  if (!event || !steps.length) return;
  if (!confirm(`Process every match of ${event}?` + (redo ? " Finished steps are done again: hand-set offsets are replaced." : ""))) return;
  const r = await fetch("/api/batch", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ event, steps, redo }) });
  if (!r.ok) { const j = await r.json().catch(() => ({})); $("batchmsg").className = "msg bad"; $("batchmsg").textContent = j.detail || "Could not start (" + r.status + ")"; return; }
  loadBatch();
});
$("batchstop").addEventListener("click", async () => {
  if (!confirm("Stop the batch? The step in hand is stopped; what is finished stays.")) return;
  await fetch("/api/batch", { method: "DELETE" });
  loadBatch();
});

(async function init() {
  try { me = await (await fetch("/api/me")).json(); } catch (e) { /* the list shows the problem */ }
  renderAuth(me);
  $("backup").hidden = !me.admin;                               // the server checks again: the download is for admins
  $("batch").hidden = !me.admin;
  await load();
  if (me.admin) loadBatch();
})();

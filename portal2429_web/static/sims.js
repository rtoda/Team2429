// Team2429 Sim Playground (team.frc2429.org/sims): simulators the team built, each a standalone web page (often a Claude artifact saved as
// .html).  Drop files on the box (or choose them): each waits in "Ready to add" with a note box of its own, and nothing is sent until
// "Add to playground" is pressed.  A simulator opens in a tab of its own, sandboxed by the server: it runs, but it cannot see the viewer's
// sign-in or the team sites.
"use strict";
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let DATA = null, BUSY = 0, FRESH = new Set();
let STAGED = [];          // {key, file, title, note, msg, bad}: files dropped but not added yet
let DONE = [];            // what the last "Add to playground" did: {title, ok, msg}

function toast(msg) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.append(t); setTimeout(() => t.remove(), 4000);
}
const size = (n) => n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
const day = (t) => new Date(t * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
const ext = (name) => (name.includes(".") ? name.split(".").pop() : "").toLowerCase();
const titleIn = (text) => { const m = /<title[^>]*>([\s\S]*?)<\/title>/i.exec(text || ""); return m ? m[1].replace(/<[^>]+>/g, "").replace(/\s+/g, " ").trim() : ""; };
const looksHtml = (text) => /<(!doctype html|html|head|body|script|canvas|svg|div|style)\b/i.test((text || "").slice(0, 4096));

async function load() {
  const r = await fetch("/api/sims");
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { $("#sims").innerHTML = `<p class="err">${esc(j.detail || "Could not load the simulators (" + r.status + ")")}</p>`; return; }
  DATA = j; draw();
}

function card(m) {
  return `<article class="sim${FRESH.has(m.id) ? " fresh" : ""}">
    <h3><a href="${esc(m.url)}" target="_blank" rel="noopener">${esc(m.title)}</a></h3>
    <p class="simnote">${esc(m.note)}</p>
    ${m.same_as && m.same_as.length ? `<p class="dup">Same file as ${m.same_as.map((t) => `"${esc(t)}"`).join(", ")}${DATA.me.mentor ? ": delete the copy you do not need" : ""}</p>` : ""}
    <p class="role">${esc(m.name)} · ${size(m.size)} · added by ${esc(m.by_name)}, ${day(m.at)}</p>
    <div class="simact"><a class="btn" href="${esc(m.url)}" target="_blank" rel="noopener">Open</a>
      <a class="out" href="${esc(m.url)}?download=1">Download</a>
      ${m.can_edit ? `<button data-note="${esc(m.id)}">Edit note</button><button data-del="${esc(m.id)}">Delete</button>` : ""}</div>
  </article>`;
}

function stagedRow(s) {
  return `<div class="stage${s.bad ? " err" : ""}" data-key="${s.key}">
    <div class="stagehead"><b>${esc(s.title || s.file.name)}</b> <span class="role">${esc(s.file.name)} · ${size(s.file.size)}</span>
      <button class="x" data-unstage="${s.key}" title="Leave this one out" aria-label="Leave this one out">&times;</button></div>
    ${s.bad ? `<div class="msg">${esc(s.bad)}</div>` : `<input class="stagenote" data-snote="${s.key}" maxlength="${DATA.note_max}"
      placeholder="Short note (needed): what it simulates, and how to use it" value="${esc(s.note)}">`}
    ${s.msg ? `<div class="msg err">${esc(s.msg)}</div>` : ""}</div>`;
}

function ready() { return STAGED.filter((s) => !s.bad); }

function addButton() {
  const ok = ready(), missing = ok.filter((s) => !s.note.trim()).length;
  const b = $("#addnow"); if (!b) return;
  b.disabled = BUSY > 0 || !ok.length || missing > 0;
  b.textContent = BUSY ? "Adding…" : `Add to playground${ok.length > 1 ? ` (${ok.length})` : ""}`;
  $("#addhint").textContent = !ok.length ? "" : missing ? `Write a note for ${missing === 1 && ok.length === 1 ? "it" : missing + " of them"} first.` : "Ready.";
}

function draw() {
  const keepQ = $("#q") ? $("#q").value : "";
  const q = keepQ.toLowerCase();
  const list = DATA.items.filter((m) => !q || [m.title, m.name, m.note, m.by_name].join(" ").toLowerCase().includes(q));
  $("#sims").innerHTML = `
    <section class="card"><h2>Add a simulator</h2>
      <div id="drop" class="drop" tabindex="0"><b>1.</b> Drop simulator files here (a single .html page each, such as a Claude artifact saved
        as a file), or <label class="btn" for="pick">choose files</label><input id="pick" type="file" accept=".html,.htm,text/html" multiple hidden>
        <div class="dim">Up to ${DATA.max_mb} MB each. Nothing is sent yet.</div></div>
      ${STAGED.length ? `<h3 class="steph"><b>2.</b> Ready to add: give each a short note</h3><div id="staged">${STAGED.map(stagedRow).join("")}</div>
        <div class="addrow"><button id="addnow" class="primary"></button><span id="addhint" class="dim"></span></div>` : ""}
      ${DONE.length ? `<div class="done">${DONE.map((d) => `<div class="${d.ok ? "ok" : "err"}">${d.ok ? "Added" : "Not added"}: <b>${esc(d.title)}</b>${d.msg ? " · " + esc(d.msg) : ""}</div>`).join("")}</div>` : ""}
    </section>
    <section class="card"><h2>Simulators <span class="dim">${DATA.items.length}</span></h2>
      <div class="bar"><input id="q" type="search" placeholder="Find a simulator by name, note or who added it" value="${esc(keepQ)}"></div>
      ${list.length ? `<div class="sims">${list.map(card).join("")}</div>`
        : `<p class="dim">${q ? "No match." : "Nothing here yet. Add the first simulator."}</p>`}
      <p class="dim small">Each simulator opens in its own tab, in a sandbox: it runs, but it cannot see your sign-in or the team sites.
        A simulator that saves its settings in the browser may forget them there. To change a note, use <b>Edit note</b> on its card.</p>
    </section>
    ${DATA.me.mentor ? `<section class="card"><h2>Backup (mentors)</h2>
      <p class="dim">Every simulator and its note in one zip. Keep a copy somewhere other than the server: unpacking it into the sims folder
        rebuilds the playground.</p>
      <p><a class="btn" href="/api/sims/export.zip" download>Export everything (zip)</a></p></section>` : ""}`;
  const qi = $("#q"); qi.oninput = () => { const at = qi.selectionStart; draw(); const n = $("#q"); n.focus(); n.setSelectionRange(at, at); };
  const drop = $("#drop");
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); dropped(e.dataTransfer); };
  $("#pick").onchange = (e) => { stage([...e.target.files]); e.target.value = ""; };
  $$("[data-snote]").forEach((i) => i.oninput = () => { STAGED.find((s) => s.key == i.dataset.snote).note = i.value; addButton(); });
  $$("[data-unstage]").forEach((b) => b.onclick = () => { STAGED = STAGED.filter((s) => s.key != b.dataset.unstage); draw(); });
  if ($("#addnow")) { $("#addnow").onclick = addAll; addButton(); }
  $$("[data-del]").forEach((b) => b.onclick = () => del(b.dataset.del));
  $$("[data-note]").forEach((b) => b.onclick = () => editNote(b.dataset.note));
}

// A drop is usually files; dragging out of a browser or an app can give the page's text instead: take that too when it is a web page.
function dropped(dt) {
  const files = [...(dt.files || [])];
  if (files.length) { stage(files); return; }
  const text = dt.getData("text/html") || dt.getData("text/plain");
  if (text && looksHtml(text)) {
    const name = (titleIn(text) || "simulator").replace(/[^\w .-]+/g, "_").slice(0, 80) + ".html";
    stage([new File([text], name, { type: "text/html" })]);
    return;
  }
  toast("That was not a file. Save the simulator as an .html file first (in Claude: the artifact's Download), then drop that file.");
}

let KEY = 0;
async function stage(files) {
  DONE = [];
  for (const f of files) {
    let bad = "", title = "";
    if (!DATA.types.includes(ext(f.name))) bad = "Not a web page: save the simulator as an .html file.";
    else if (f.size > DATA.max_mb * 1048576) bad = `Bigger than ${DATA.max_mb} MB.`;
    else {
      const text = await f.slice(0, 200000).text().catch(() => "");
      if (!looksHtml(text)) bad = "This file does not look like a web page.";
      title = titleIn(text);
    }
    if (!STAGED.some((s) => s.file.name === f.name && s.file.size === f.size)) STAGED.push({ key: ++KEY, file: f, title, note: "", msg: "", bad });
  }
  draw();
  const first = $(".stagenote"); if (first && !first.value) first.focus();
}

async function addAll() {
  const todo = ready().filter((s) => s.note.trim());
  BUSY++; addButton();
  DONE = [];
  for (const s of todo) {
    try {
      const m = await send(s.file, s.note.trim());
      FRESH.add(m.id);
      DONE.push({ title: m.title, ok: true, msg: m.same_as && m.same_as.length
        ? `exactly the same file as "${m.same_as[0]}", already here. Did you mean a different version? A mentor can delete the copy.` : "" });
      STAGED = STAGED.filter((x) => x !== s);
    } catch (e) {
      s.msg = e.message; DONE.push({ title: s.title || s.file.name, ok: false, msg: e.message });
    }
  }
  BUSY--;
  STAGED = STAGED.filter((s) => !s.bad);            // the ones that could never be added were shown already
  const r = await fetch("/api/sims"); if (r.ok) DATA = await r.json();
  draw();
  setTimeout(() => { FRESH.clear(); $$(".sim.fresh").forEach((el) => el.classList.remove("fresh")); }, 6000);
}

function send(f, note) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", "/api/sims");
    x.setRequestHeader("X-Filename", encodeURIComponent(f.name));
    x.setRequestHeader("X-Note", encodeURIComponent(note));
    x.onload = () => {
      let j = {}; try { j = JSON.parse(x.responseText); } catch (e) { /* not JSON: a proxy's own error page */ }
      if (x.status === 200) resolve(j);
      else if (j.detail) reject(new Error(j.detail));
      else reject(new Error(x.status === 413 ? "too big for the site"            // no answer from the portal itself: Cloudflare or the network
        : x.status === 403 ? "refused before it reached the site (Cloudflare's firewall, or the sign-in ran out): reload the page and try again; if it keeps happening, tell a mentor"
        : "failed (" + x.status + "): try again"));
    };
    x.onerror = () => reject(new Error("the connection dropped: try again"));
    x.send(f);
  });
}

async function del(id) {
  const m = DATA.items.find((x) => x.id === id);
  if (!confirm(`Delete "${m.title}" from the playground? This cannot be undone.`)) return;
  const r = await fetch("/api/sims/" + id, { method: "DELETE" });
  if (!r.ok) { toast((await r.json().catch(() => ({}))).detail || "Could not delete"); return; }
  toast("Deleted"); load();
}

async function editNote(id) {
  const m = DATA.items.find((x) => x.id === id);
  const n = prompt("Note for " + m.title, m.note || "");
  if (n === null) return;
  const r = await fetch("/api/sims/" + id, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ note: n }) });
  if (!r.ok) { toast((await r.json().catch(() => ({}))).detail || "Could not save"); return; }
  load();
}

window.addEventListener("beforeunload", (e) => { if (BUSY || ready().length) { e.preventDefault(); e.returnValue = ""; } });
load();

// Team2429 manuals (team.frc2429.org/manuals): tool and gear manuals the team keeps in one place.  Drop files on the box (or choose them),
// add a short note, and they are listed below for everyone signed in.  Mentors also get a button that exports the whole shelf.
"use strict";
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let DATA = null, BUSY = 0;

function toast(msg) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.append(t); setTimeout(() => t.remove(), 4000);
}
const size = (n) => n >= 1048576 ? (n / 1048576).toFixed(n >= 10485760 ? 0 : 1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
const day = (t) => new Date(t * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
const ext = (name) => (name.includes(".") ? name.split(".").pop() : "").toLowerCase();

async function load() {
  const r = await fetch("/api/manuals");
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { $("#manuals").innerHTML = `<p class="err">${esc(j.detail || "Could not load the manuals (" + r.status + ")")}</p>`; return; }
  DATA = j; draw();
}

function row(m) {
  return `<tr><td><a href="${esc(m.url)}" target="_blank" rel="noopener"><b>${esc(m.name)}</b></a>
      <div class="role">${esc(m.kind)} · ${size(m.size)}</div></td>
    <td>${m.note ? esc(m.note) : '<span class="dim">no note</span>'}</td>
    <td class="nowrap">${esc(m.by_name)}<div class="role">${day(m.at)}</div></td>
    <td class="act"><a class="out" href="${esc(m.url)}?download=1">Download</a>
      ${m.can_edit ? `<button data-note="${esc(m.id)}">Edit note</button><button data-del="${esc(m.id)}">Delete</button>` : ""}</td></tr>`;
}

function draw() {
  const keep = { q: $("#q") ? $("#q").value : "", note: $("#note") ? $("#note").value : "" };
  const q = keep.q.toLowerCase();
  const list = DATA.items.filter((m) => !q || [m.name, m.note, m.by_name, m.kind].join(" ").toLowerCase().includes(q));
  const total = DATA.items.reduce((a, m) => a + m.size, 0);
  $("#manuals").innerHTML = `
    <section class="card"><h2>Add a manual</h2>
      <div id="drop" class="drop" tabindex="0">Drop a manual here (a PDF, a photo, a tutorial video), or
        <label class="btn" for="pick">choose files</label><input id="pick" type="file" multiple hidden>
        <div class="dim">Up to ${DATA.max_mb} MB each. Kinds taken: ${esc(DATA.types.join(", "))}.</div></div>
      <label class="notebox">Short note <span class="dim">(optional: which tool or gear it is for, anything worth knowing; it goes with every file you add next)</span>
        <input id="note" maxlength="${DATA.note_max}" placeholder="e.g. Bandsaw in the back room: blade change on page 14" value="${esc(keep.note)}"></label>
      <div id="up"></div></section>
    <section class="card"><h2>On the shelf <span class="dim">${DATA.items.length}</span></h2>
      <div class="bar"><input id="q" type="search" placeholder="Find a manual by name, note or who added it" value="${esc(keep.q)}"></div>
      ${list.length ? `<div class="scroll"><table><tr><th>Manual</th><th>Note</th><th>Added by</th><th></th></tr>${list.map(row).join("")}</table></div>`
        : `<p class="dim">${q ? "No match." : "Nothing here yet. Be the first to add a manual."}</p>`}
    </section>
    ${DATA.me.mentor ? `<section class="card"><h2>Backup (mentors)</h2>
      <p class="dim">Every manual and its note in one zip (${DATA.items.length} files, ${size(total)}). Keep a copy somewhere other than the server: unpacking it
        into the manuals folder rebuilds the shelf.</p>
      <p><a class="btn" href="/api/manuals/export.zip" download>Export everything (zip)</a></p></section>` : ""}`;
  const qi = $("#q"); qi.oninput = () => { const at = qi.selectionStart; draw(); const n = $("#q"); n.focus(); n.setSelectionRange(at, at); };
  const drop = $("#drop");
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); add([...e.dataTransfer.files]); };
  $("#pick").onchange = (e) => { add([...e.target.files]); e.target.value = ""; };
  $$("[data-del]").forEach((b) => b.onclick = () => del(b.dataset.del));
  $$("[data-note]").forEach((b) => b.onclick = () => editNote(b.dataset.note));
}

// one file after the other, each with its own progress line
async function add(files) {
  const note = $("#note").value;
  for (const f of files) {
    const line = document.createElement("div"); line.className = "upline";
    line.innerHTML = `<span>${esc(f.name)}</span> <progress max="1" value="0"></progress> <span class="msg dim">waiting</span>`;
    $("#up").append(line);
    const bad = !DATA.types.includes(ext(f.name)) ? `not a kind this shelf takes (${DATA.types.join(", ")})`
      : f.size > DATA.max_mb * 1048576 ? `bigger than ${DATA.max_mb} MB` : "";
    if (bad) { line.querySelector(".msg").textContent = bad; line.classList.add("err"); continue; }
    BUSY++;
    try {
      await send(f, note, line);
      line.querySelector(".msg").textContent = "added";
    } catch (e) { line.querySelector(".msg").textContent = e.message; line.classList.add("err"); }
    BUSY--;
  }
  const n = $("#note"); const mine = n ? n.value : "";
  const r = await fetch("/api/manuals"); if (r.ok) { DATA = await r.json(); const keepUp = $("#up").innerHTML; draw(); $("#up").innerHTML = keepUp; $("#note").value = mine; }
}

function send(f, note, line) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", "/api/manuals");
    x.setRequestHeader("X-Filename", encodeURIComponent(f.name));
    x.setRequestHeader("X-Note", encodeURIComponent(note));
    x.upload.onprogress = (e) => { if (e.lengthComputable) { line.querySelector("progress").value = e.loaded / e.total; line.querySelector(".msg").textContent = Math.round(100 * e.loaded / e.total) + "%"; } };
    x.onload = () => {
      let j = {}; try { j = JSON.parse(x.responseText); } catch (e) { /* not JSON: a proxy's own error page */ }
      if (x.status === 200) { line.querySelector("progress").value = 1; resolve(j); }
      else reject(new Error(j.detail || (x.status === 413 ? "too big for the site" : "failed (" + x.status + ")")));
    };
    x.onerror = () => reject(new Error("the connection dropped: try again"));
    x.send(f);
  });
}

async function del(id) {
  const m = DATA.items.find((x) => x.id === id);
  if (!confirm(`Delete "${m.name}" from the shelf? This cannot be undone.`)) return;
  const r = await fetch("/api/manuals/" + id, { method: "DELETE" });
  if (!r.ok) { toast((await r.json().catch(() => ({}))).detail || "Could not delete"); return; }
  toast("Deleted"); load();
}

async function editNote(id) {
  const m = DATA.items.find((x) => x.id === id);
  const n = prompt("Note for " + m.name, m.note || "");
  if (n === null) return;
  const r = await fetch("/api/manuals/" + id, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ note: n }) });
  if (!r.ok) { toast((await r.json().catch(() => ({}))).detail || "Could not save"); return; }
  load();
}

window.addEventListener("beforeunload", (e) => { if (BUSY) { e.preventDefault(); e.returnValue = ""; } });
load();

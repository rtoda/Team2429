// Make2429: our own parts (part numbers, revisions, Onshape links) and the requests to the shop to make them.  One page of the
// Gear2429 app (gear_web/make.py is its server).  Pages: #shop, #parts, #part/<id>, #job/<id>, #help, #video, #settings.
"use strict";
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const view = () => $("#view");
const LS = {                                            // the same keys as Gear2429: one name, code and theme for every page
  get(k, d) { try { const v = localStorage.getItem("g2429." + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem("g2429." + k, JSON.stringify(v)); } catch (e) { /* private mode: not kept */ } },
};
async function api(path, opts = {}) {
  const headers = { "X-Gear-Code": LS.get("code", ""), "X-Gear-Who": encodeURIComponent(LS.get("name", "")), "Content-Type": "application/json", ...(opts.headers || {}) };
  const r = await fetch(path, { ...opts, headers });
  const body = (r.headers.get("content-type") || "").includes("json") ? await r.json() : await r.text();
  if (!r.ok) { const e = new Error((body && body.detail) || `HTTP ${r.status}`); e.status = r.status; throw e; }
  return body;
}
const send = (path, body, method = "POST") => api(path, { method, body: JSON.stringify(body || {}) });
function toast(msg, ms = 2600) { const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.appendChild(t); setTimeout(() => t.remove(), ms); }
const fail = (e) => toast(e.message || String(e), 5000);
const when = (t) => t ? new Date(t * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "";
const today = () => new Date().toLocaleDateString("sv");          // 2026-12-02, the same form as a date field's value
const formData = (f) => Object.fromEntries(new FormData(f).entries());

// ------------------------------------------------------------------------------------------------------------------ the data
let ST = null;
async function load() { ST = await api("/api/make/state"); document.body.classList.toggle("admin", ST.me.admin); }
const statusName = (k) => (ST.statuses.find((x) => x.key === k) || {}).name || k;
const subName = (code) => (ST.subsystems.find((x) => x.code === code) || {}).name || code;
const pidTag = (pid, rev) => `<span class="pid">${esc(pid)}<span class="rev">${esc(rev)}</span></span>`;
const onshapeName = (p) => `${p.pid}${p.rev} ${p.name}${p.material ? ` [${p.material}]` : ""}`;
const osLink = (u) => u ? `<a href="${esc(u)}" target="_blank" rel="noopener">${/onshape\.com/i.test(u) ? "Onshape" : "CAD"}&#8599;</a>` : "";
const procOptions = (cur) => [...new Set([...ST.processes, ...(cur ? [cur] : [])])].map((p) => `<option ${p === cur ? "selected" : ""}>${esc(p)}</option>`).join("");
const materialList = () => `<datalist id="materials">${[...new Set(["AL125", "AL188", "AL250", "PC125", "PC250", "HDPE250", "PLA", "PETG", "Nylon CF",
  ...ST.parts.map((p) => p.material).filter(Boolean)])].map((m) => `<option value="${esc(m)}">`).join("")}</datalist>`;
// ------------------------------------------------------------------------------------------------------------------ a part's files
const FILE_ACCEPT = ".dxf,.dwg,.svg,.pdf,.step,.stp,.stl,.3mf,.obj,.nc,.gcode,.tap,.png,.jpg,.jpeg";
const size = (n) => n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
const nFiles = (n) => n ? `${n} file${n > 1 ? "s" : ""}` : "";
async function download(fid, name) {                    // through fetch, so the team code / name headers go along
  try {
    const r = await fetch("/api/make/files/" + fid, { headers: { "X-Gear-Code": LS.get("code", ""), "X-Gear-Who": encodeURIComponent(LS.get("name", "")) } });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `HTTP ${r.status}`);
    const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = name;
    document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  } catch (e) { fail(e); }
}
// the files of a part: newest first, each with the revision it came at (an older letter is flagged); upload only on the part's page
function filesPanel(files, rev, upload) {
  const rows = files.map((f) => `<tr><td><a href="#" data-dl="${f.id}" data-name="${esc(f.name)}">${esc(f.name)}</a></td>
    <td>rev ${esc(f.rev)}${f.rev !== rev ? ` <span class="flag bad">old rev</span>` : ""}</td><td class="num hide-sm">${size(f.size)}</td>
    <td class="small dim hide-sm">${esc(f.by_name)}, ${when(f.at)}</td>
    <td>${upload && (ST.me.admin || f.by_name === ST.me.name) ? `<button data-rmf="${f.id}" title="remove">✕</button>` : ""}</td></tr>`).join("");
  return `<div class="panel"><h2 style="margin-top:0">Files <span class="dim small">DXF, drawings, models</span></h2>
    ${files.length ? `<div class="scroll"><table>${rows}</table></div>` : `<p class="dim">No files yet.${upload ? " Add the DXF (or drawing, STEP, STL) here so the shop finds it." : ""}</p>`}
    ${upload ? `<form id="upl" class="row" style="margin-top:8px"><input type="file" name="files" multiple accept="${FILE_ACCEPT}" class="grow" required>
      <button class="primary">Add files (rev ${esc(rev)})</button></form>` : ""}</div>`;
}
function hookFiles(partId, again) {
  $$("[data-dl]").forEach((a) => a.onclick = (e) => { e.preventDefault(); download(a.dataset.dl, a.dataset.name); });
  $$("[data-rmf]").forEach((b) => b.onclick = async () => {
    if (!confirm("Remove this file?")) return;
    try { await api("/api/make/files/" + b.dataset.rmf, { method: "DELETE" }); await load(); again(); } catch (e) { fail(e); } });
  const f = $("#upl");
  if (f) f.onsubmit = async (e) => {
    e.preventDefault();
    const btn = $("button", f); btn.disabled = true; btn.textContent = "Uploading…";
    try {
      const r = await fetch(`/api/make/parts/${partId}/files`, { method: "POST", body: new FormData(f),
        headers: { "X-Gear-Code": LS.get("code", ""), "X-Gear-Who": encodeURIComponent(LS.get("name", "")) } });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}`);
      toast(`${body.ids.length} file${body.ids.length > 1 ? "s" : ""} added`); await load(); again();
    } catch (err) { fail(err); btn.disabled = false; btn.textContent = "Add files"; }
  };
}

// the next step a machinist takes on a job, as one button
const NEXT = { requested: ["making", "Start making"], making: ["finishing", "Made: finishing"], finishing: ["done", "Done"], hold: ["requested", "Back in the queue"] };

// ------------------------------------------------------------------------------------------------------------------ the shop
function jobCard(j) {
  const late = j.need_by && j.need_by < today() && j.status !== "done";
  const nx = NEXT[j.status];
  return `<div class="job ${j.priority === "high" ? "high" : ""} ${j.stale ? "stale" : ""}" data-job="${j.id}">
    <div class="row"><span class="grow">${pidTag(j.pid, j.rev)}</span><b>× ${j.qty}</b></div>
    <div class="nm">${esc(j.name)}</div>
    <div class="small dim">${esc([j.process, j.material].filter(Boolean).join(" · "))}${j.onshape ? " · " + osLink(j.onshape) : ""}</div>
    <div class="small">${j.need_by ? `<span class="${late ? "late" : ""}">by ${esc(j.need_by)}</span> · ` : ""}asked by ${esc(j.asked_by)}
      ${j.taken_by ? ` · <b>${esc(j.taken_by)}</b> has it` : ""}${j.n_notes ? ` · ${j.n_notes} note${j.n_notes > 1 ? "s" : ""}` : ""}${j.n_files ? ` · ${nFiles(j.n_files)}` : ""}</div>
    ${j.priority === "high" ? `<span class="flag bad">high</span>` : ""}${j.stale ? `<span class="flag bad">CAD is now rev ${esc(j.part_rev)}</span>` : ""}
    <div class="acts">${nx ? `<button class="primary" data-to="${nx[0]}" data-id="${j.id}">${nx[1]}</button>` : ""}
      ${!j.taken_by && j.status !== "done" ? `<button data-take="${j.id}">I'll make it</button>` : ""}</div></div>`;
}
function shop() {
  const proc = LS.get("makeProc", ""), mine = LS.get("makeMine", false);
  const pick = ST.jobs.filter((j) => (!proc || j.process === proc) && (!mine || j.taken_by === ST.me.name || j.asked_by === ST.me.name));
  const cols = ["requested", "making", "finishing", ...(pick.some((j) => j.status === "hold") ? ["hold"] : [])];
  const done = pick.filter((j) => j.status === "done" || j.status === "cancelled").reverse();
  view().innerHTML = `<h1>Shop <span class="dim small">${ST.jobs.filter((j) => ["requested", "making", "finishing"].includes(j.status)).length} to make</span></h1>
    <div class="seg"><button class="${!proc ? "primary" : ""}" data-proc="">All</button>${ST.processes.map((p) =>
      `<button class="${proc === p ? "primary" : ""}" data-proc="${esc(p)}">${esc(p)}</button>`).join("")}
      <button class="${mine ? "primary" : ""}" id="mine">Mine</button></div>
    ${ST.jobs.length ? "" : `<div class="tip">Nothing asked for yet. Add a part under <a href="#parts">Parts</a>, then <b>Ask the shop</b> on it.</div>`}
    <div class="cols" style="--n:${cols.length}">${cols.map((c) => { const js = pick.filter((j) => j.status === c);
      return `<div class="col"><h2>${esc(statusName(c))} <span class="dim">${js.length}</span></h2>${js.map(jobCard).join("") || `<p class="dim small">none</p>`}</div>`; }).join("")}</div>
    ${done.length ? `<h2>Done lately</h2><div class="panel scroll"><table>${done.slice(0, 30).map((j) => `<tr data-job="${j.id}" style="cursor:pointer">
      <td>${pidTag(j.pid, j.rev)}</td><td>${esc(j.name)}</td><td class="num">× ${j.qty}</td><td>${esc(statusName(j.status))}</td>
      <td class="hide-sm dim small">${esc([j.taken_by, when(j.updated)].filter(Boolean).join(" · "))}</td></tr>`).join("")}</table></div>` : ""}`;
  $$("[data-proc]").forEach((b) => b.onclick = () => { LS.set("makeProc", b.dataset.proc); shop(); });
  $("#mine").onclick = () => { LS.set("makeMine", !mine); shop(); };
  hookJobs();
}
function hookJobs() {
  $$("[data-job]").forEach((el) => el.onclick = (e) => { if (!e.target.closest("button, a")) location.hash = "#job/" + el.dataset.job; });
  $$("[data-to]").forEach((b) => b.onclick = async () => {
    try { await send("/api/make/jobs/" + b.dataset.id, { status: b.dataset.to, ...(b.dataset.to === "making" ? { take: true } : {}) }, "PATCH"); await reload(); } catch (e) { fail(e); } });
  $$("[data-take]").forEach((b) => b.onclick = async () => { try { await send("/api/make/jobs/" + b.dataset.take, { take: true }, "PATCH"); await reload(); } catch (e) { fail(e); } });
}

// ------------------------------------------------------------------------------------------------------------------ parts
function parts() {
  const q = LS.get("makeQ", ""), sub = LS.get("makeSub", "");
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const list = ST.parts.filter((p) => (!sub || p.subsystem === sub)
    && words.every((w) => `${p.pid}${p.rev} ${p.name} ${p.process} ${p.material} ${p.created_by}`.toLowerCase().includes(w)));
  view().innerHTML = `<h1>Parts <span class="dim small">${ST.parts.length} numbered · season ${esc(ST.season)}</span></h1>
    <details class="panel" id="newp" ${ST.parts.length ? "" : "open"}><summary><b>New part</b> <span class="dim small">gets the next free number</span></summary>
      <form id="np" class="form" style="margin-top:8px">
        <div class="field"><label>Subsystem</label><select name="subsystem">${ST.subsystems.map((x) =>
          `<option value="${esc(x.code)}" ${x.code === LS.get("makeLastSub", "") ? "selected" : ""}>${esc(x.code)} · ${esc(x.name)}</option>`).join("")}</select></div>
        <div class="field"><label>What it is</label><input type="text" name="name" maxlength="80" placeholder="Intake side plate" required></div>
        <div class="field"><label>Process</label><select name="process">${procOptions("")}</select></div>
        <div class="field"><label>Material</label><input type="text" name="material" list="materials" maxlength="40" placeholder="AL250"></div>
        <div class="field"><label>How many on a robot</label><input type="number" inputmode="numeric" name="qty" min="1" max="999" value="1"></div>
        <div class="field wide"><label>Onshape link (optional)</label><input type="url" name="onshape" placeholder="https://cad.onshape.com/documents/..."></div>
        <div class="wide"><button class="primary">Give it a number</button></div></form>${materialList()}</details>
    <div id="made"></div>
    <div class="row" style="margin-bottom:10px"><input id="q" type="search" class="grow" placeholder="search: 27-INT, side plate, AL250…" value="${esc(q)}">
      <select id="sub"><option value="">every subsystem</option>${ST.subsystems.map((x) => `<option value="${esc(x.code)}" ${sub === x.code ? "selected" : ""}>${esc(x.code)} · ${esc(x.name)}</option>`).join("")}</select></div>
    <div class="panel scroll"><table><tr><th>Part</th><th>What</th><th class="hide-sm">Process</th><th class="hide-sm">Material</th><th class="num">On robot</th><th></th></tr>
      ${list.map((p) => `<tr data-part="${p.id}" style="cursor:pointer"><td>${pidTag(p.pid, p.rev)}</td><td>${esc(p.name)}${p.open_jobs ? ` <span class="flag good">${p.open_jobs} in the shop</span>` : ""}${p.n_files ? ` <span class="dim small">${nFiles(p.n_files)}</span>` : ""}</td>
        <td class="hide-sm">${esc(p.process)}</td><td class="hide-sm">${esc(p.material)}</td><td class="num">${p.qty}</td><td>${osLink(p.onshape)}</td></tr>`).join("")
        || `<tr><td colspan="6" class="dim">${ST.parts.length ? "Nothing matches." : "No parts yet: give the first one a number above."}</td></tr>`}</table></div>`;
  let t = null;
  $("#q").addEventListener("input", (e) => { clearTimeout(t); t = setTimeout(() => { LS.set("makeQ", e.target.value); parts(); $("#q").focus(); $("#q").setSelectionRange(99, 99); }, 300); });
  $("#sub").onchange = (e) => { LS.set("makeSub", e.target.value); parts(); };
  $$("[data-part]").forEach((r) => r.onclick = (e) => { if (!e.target.closest("a")) location.hash = "#part/" + r.dataset.part; });
  $("#np").onsubmit = async (e) => {
    e.preventDefault();
    const d = formData(e.target);
    try { const p = await send("/api/make/parts", d); LS.set("makeLastSub", d.subsystem); await load(); parts();
      $("#newp").open = false; $("#made").innerHTML = nameBox(p, true); hookCopy(); } catch (err) { fail(err); }
  };
}
// the name the designer gives the part in Onshape, with a copy button
function nameBox(p, fresh) {
  return `<div class="tip good">${fresh ? `<b>${esc(p.pid)}${esc(p.rev)}</b> is yours. ` : ""}Name it in Onshape:
    <div class="copyname" style="margin-top:6px"><code id="osname">${esc(onshapeName(p))}</code><button data-copy>Copy</button>
    ${fresh ? `<a href="#part/${p.id}"><button>Open the part</button></a>` : ""}</div></div>`;
}
function hookCopy() {
  $$("[data-copy]").forEach((b) => b.onclick = async () => {
    try { await navigator.clipboard.writeText($("#osname").textContent); toast("copied"); } catch (e) { toast("select the name and copy it"); } });
}

async function partPage(id) {
  let p;
  try { p = await api("/api/make/parts/" + id); } catch (e) { view().innerHTML = `<p>${esc(e.message)}</p><p><a href="#parts">‹ Parts</a></p>`; return; }
  const open = p.jobs.filter((j) => ["requested", "making", "finishing", "hold"].includes(j.status));
  view().innerHTML = `<p class="small"><a href="#parts">‹ Parts</a></p>
    <h1>${pidTag(p.pid, p.rev)} ${esc(p.name)}</h1>
    <p class="dim small">${esc(subName(p.subsystem))} · numbered by ${esc(p.created_by)} ${when(p.created)}${p.onshape ? " · " + osLink(p.onshape) : ""}</p>
    ${nameBox(p, false)}
    ${filesPanel(p.files, p.rev, true)}
    <div class="grid">
      <div class="panel"><h2 style="margin-top:0">Ask the shop to make it</h2><form id="ask" class="form">
        <div class="field"><label>How many</label><input type="number" inputmode="numeric" name="qty" min="1" max="999" value="${p.qty}"></div>
        <div class="field"><label>Needed by</label><input type="date" name="need_by"></div>
        <div class="field"><label>Priority</label><select name="priority"><option>normal</option><option>high</option><option>low</option></select></div>
        <div class="field wide"><label>Note for the machinist</label><input type="text" name="note" maxlength="500" placeholder="2 spares; tap the 10-32 holes"></div>
        <div class="wide"><button class="primary">Ask the shop (rev ${esc(p.rev)})</button></div></form></div>
      <div class="panel"><h2 style="margin-top:0">The part</h2><form id="ed" class="form">
        <div class="field wide"><label>What it is</label><input type="text" name="name" maxlength="80" value="${esc(p.name)}" required></div>
        <div class="field"><label>Process</label><select name="process">${procOptions(p.process)}</select></div>
        <div class="field"><label>Material</label><input type="text" name="material" list="materials" maxlength="40" value="${esc(p.material)}"></div>
        <div class="field"><label>How many on a robot</label><input type="number" inputmode="numeric" name="qty" min="1" max="999" value="${p.qty}"></div>
        <div class="field wide"><label>Onshape link</label><input type="url" name="onshape" value="${esc(p.onshape)}" placeholder="https://cad.onshape.com/documents/..."></div>
        <div class="field wide"><label>Notes</label><input type="text" name="notes" maxlength="500" value="${esc(p.notes)}"></div>
        <div class="wide row"><button class="primary">Save</button><button type="button" id="rev">New revision (${esc(p.rev)} → next)</button>
          <button type="button" id="del" class="danger admin-only">Delete</button></div></form></div>${materialList()}
    </div>
    <h2>In the shop and before</h2>
    ${p.jobs.length ? `<div class="panel scroll"><table>${p.jobs.slice().reverse().map((j) => `<tr data-job="${j.id}" style="cursor:pointer">
      <td>rev ${esc(j.rev)}${j.stale ? ` <span class="flag bad">old rev</span>` : ""}</td><td class="num">× ${j.qty}</td><td>${esc(statusName(j.status))}</td>
      <td class="small">asked by ${esc(j.asked_by)} ${when(j.created)}</td></tr>`).join("")}</table></div>` : `<p class="dim">Never asked for yet.</p>`}`;
  hookCopy();
  hookJobs();
  hookFiles(p.id, () => partPage(id));
  $("#ask").onsubmit = async (e) => { e.preventDefault();
    try { const r = await send("/api/make/jobs", { part_id: p.id, ...formData(e.target) }); await load(); location.hash = "#job/" + r.id; } catch (err) { fail(err); } };
  $("#ed").onsubmit = async (e) => { e.preventDefault();
    try { await send("/api/make/parts/" + p.id, formData(e.target), "PATCH"); await load(); toast("saved"); partPage(id); } catch (err) { fail(err); } };
  $("#rev").onclick = async () => {
    const why = prompt(`A released part changed: ${p.pid}${p.rev} becomes the next letter.${open.length ? ` Its ${open.length} open request(s) get a note.` : ""}\nWhat changed? (optional)`);
    if (why === null) return;
    try { const r = await send(`/api/make/parts/${p.id}/rev`, { why }); await load(); toast(`now rev ${r.rev}: rename it in Onshape`); partPage(id); } catch (err) { fail(err); } };
  $("#del").onclick = async () => {
    if (!confirm(`Delete ${p.pid} and its ${p.jobs.length} request(s)? Its number is not handed out again.`)) return;
    try { await api("/api/make/parts/" + p.id, { method: "DELETE" }); await load(); location.hash = "#parts"; } catch (err) { fail(err); } };
}

// ------------------------------------------------------------------------------------------------------------------ a job
async function jobPage(id) {
  let j;
  try { j = await api("/api/make/jobs/" + id); } catch (e) { view().innerHTML = `<p>${esc(e.message)}</p><p><a href="#shop">‹ Shop</a></p>`; return; }
  view().innerHTML = `<p class="small"><a href="#shop">‹ Shop</a> · <a href="#part/${j.part_id}">the part</a></p>
    <h1>${pidTag(j.pid, j.rev)} × ${j.qty} <span class="flag">${esc(statusName(j.status))}</span></h1>
    <p>${esc(j.name)} <span class="dim">· ${esc([j.process, j.material].filter(Boolean).join(" · "))}</span>${j.onshape ? " · " + osLink(j.onshape) : ""}</p>
    ${j.stale ? `<div class="tip bad">The CAD has moved on to <b>rev ${esc(j.part_rev)}</b> since this was asked for (rev ${esc(j.rev)}).
      <button id="follow">Make rev ${esc(j.part_rev)} instead</button></div>` : ""}
    ${j.note ? `<div class="tip">${esc(j.note)}</div>` : ""}
    ${filesPanel(j.files, j.part_rev, false)}
    <div class="panel"><div class="kv"><span>Asked by</span><span>${esc(j.asked_by)} · ${when(j.created)}</span>
      <span>Needed by</span><span>${esc(j.need_by || "–")}</span><span>Priority</span><span>${esc(j.priority)}</span>
      <span>Who has it</span><span>${esc(j.taken_by || "nobody yet")}</span></div>
      <div class="row" style="margin-top:10px">${ST.statuses.filter((s) => s.key !== j.status).map((s) =>
        `<button data-st="${s.key}" class="${NEXT[j.status] && NEXT[j.status][0] === s.key ? "primary" : s.key === "cancelled" ? "danger" : ""}">${esc(s.name)}</button>`).join("")}
        ${j.taken_by === ST.me.name ? `<button id="let">Let it go</button>` : `<button id="take">I'll make it</button>`}</div></div>
    <details class="panel"><summary><b>Change the request</b></summary><form id="ch" class="form" style="margin-top:8px">
      <div class="field"><label>How many</label><input type="number" inputmode="numeric" name="qty" min="1" max="999" value="${j.qty}"></div>
      <div class="field"><label>Needed by</label><input type="date" name="need_by" value="${esc(j.need_by)}"></div>
      <div class="field"><label>Priority</label><select name="priority">${["normal", "high", "low"].map((x) => `<option ${x === j.priority ? "selected" : ""}>${x}</option>`).join("")}</select></div>
      <div class="field wide"><label>Note for the machinist</label><input type="text" name="note" maxlength="500" value="${esc(j.note)}"></div>
      <div class="wide"><button class="primary">Save</button></div></form></details>
    <h2>Updates</h2>
    <div class="panel"><ul class="notes">${j.notes.map((n) => `<li>${esc(n.text)} <span class="dim small">· ${esc(n.by_name)}, ${when(n.at)}</span></li>`).join("")
      || `<li class="dim">Nothing yet.</li>`}</ul>
      <form id="say" class="row" style="margin-top:8px"><input type="text" name="text" class="grow" maxlength="500" placeholder="cut, needs deburring; out of AL250…" required>
        <button class="primary">Post</button></form></div>`;
  hookFiles(j.part_id, () => jobPage(id));
  const patch = async (body) => { try { await send("/api/make/jobs/" + j.id, body, "PATCH"); await load(); jobPage(id); } catch (e) { fail(e); } };
  $$("[data-st]").forEach((b) => b.onclick = () => patch({ status: b.dataset.st, ...(b.dataset.st === "making" && !j.taken_by ? { take: true } : {}) }));
  if ($("#take")) $("#take").onclick = () => patch({ take: true });
  if ($("#let")) $("#let").onclick = () => patch({ take: false });
  if ($("#follow")) $("#follow").onclick = () => patch({ current_rev: true });
  $("#ch").onsubmit = (e) => { e.preventDefault(); patch(formData(e.target)); };
  $("#say").onsubmit = async (e) => { e.preventDefault();
    try { await send(`/api/make/jobs/${j.id}/notes`, formData(e.target)); jobPage(id); } catch (err) { fail(err); } };
}

// ------------------------------------------------------------------------------------------------------------------ naming rules
function help() {
  const s = ST.season;
  view().innerHTML = `<h1>How we name parts <a href="#video"><button>&#9654; Watch the 2-minute video</button></a></h1>
    <div class="panel"><p>Every part we cut, print or machine has a number. It goes in the Onshape part name, on the request to the shop,
      and on the part itself.</p>
      <div class="copyname"><code>${esc(s)}-INT-014B Intake side plate [AL250]</code></div>
      <table style="margin-top:10px">
        <tr><td class="mono">${esc(s)}</td><td>the season (${esc(s)} = 20${esc(s)})</td></tr>
        <tr><td class="mono">INT</td><td>the subsystem: ${ST.subsystems.map((x) => `<span class="mono">${esc(x.code)}</span> ${esc(x.name)}`).join(", ")}</td></tr>
        <tr><td class="mono">014</td><td>the part's number in that subsystem. <b>This page hands it out</b> (Parts → New part), so two people never take the same one</td></tr>
        <tr><td class="mono">B</td><td>the revision: <b>A</b> when first made, then B, C… each time a part that was already made changes</td></tr>
        <tr><td class="mono">[AL250]</td><td>the material, so Onshape's search finds every part cut from the same stock</td></tr></table></div>
    <div class="panel"><h2 style="margin-top:0">The rules</h2><ol>
      <li><b>Still designing?</b> Name it <span class="mono">WIP …</span> in Onshape and do not ask the shop for it. A number means it is ready to make.</li>
      <li><b>Changed a part that was already made?</b> Press <b>New revision</b> on its page, then rename it in Onshape. Requests for the old letter get flagged so nobody cuts the old one.</li>
      <li><b>Same part, several places?</b> One number; set "how many on a robot".</li>
      <li><b>Numbers are never reused</b>, even when a part is deleted.</li>
      <li><b>Write the number and letter on the part</b> (marker, engraving, or embossed in a 3D print). Revisions A and B can look the same.</li>
      <li><b>Bought parts</b> (COTS) keep the vendor's part number. They live in <a href="/">Gear2429</a>, not here.</li>
      <li>In Onshape's search, <span class="mono">${esc(s)}-INT</span> finds a subsystem, <span class="mono">[AL250]</span> a stock.</li></ol></div>
    <div class="panel"><h2 style="margin-top:0">Getting a part made</h2><ol>
      <li><a href="#parts">Parts</a> → <b>New part</b>: pick the subsystem, say what it is. Copy the name it gives you into Onshape, and paste the Onshape link back.</li>
      <li>On the part, under <b>Files</b>: add the DXF (and a drawing, STEP or STL if it helps). Each file is marked with the part's revision.</li>
      <li>On the part: <b>Ask the shop</b>, with how many and by when.</li>
      <li>The machinist presses <b>I'll make it</b> on the <a href="#shop">Shop</a> board, then <b>Start making</b> → <b>Made: finishing</b> (deburr, tap) → <b>Done</b>.</li>
      <li>Anyone can post an update on a request ("out of AL250", "needs a new DXF"); everyone sees it.</li></ol></div>`;
}

// ------------------------------------------------------------------------------------------------------------------ the video
function video() {
  view().innerHTML = `<h1>Make2429 in 2 minutes</h1>
    <video class="tutorial" controls playsinline preload="metadata" src="/guide/make-tutorial.mp4">
      <track kind="captions" src="/guide/make-tutorial.vtt" srclang="en" label="English" default></video>
    <p class="dim small">How a part gets its number, adding the DXF, asking the shop, the shop board, and a new revision.
      The rules are on <a href="#help">Naming</a>.</p>`;
}

// ------------------------------------------------------------------------------------------------------------------ settings
function settings() {
  if (!ST.me.admin) { view().innerHTML = `<p class="dim">Settings are for admins.</p>`; return; }
  view().innerHTML = `<h1>Settings</h1>
    <form id="gen" class="panel form"><div class="field"><label>Season (two digits)</label><input type="text" name="season" maxlength="2" value="${esc(ST.season)}"></div>
      <div class="field wide"><label>The shop's processes, one per line</label><textarea name="processes" rows="6">${esc(ST.processes.join("\n"))}</textarea></div>
      <div class="wide"><button class="primary">Save</button> <span class="dim small">A new season starts every subsystem at 001 again.</span></div></form>
    <div class="panel"><h2 style="margin-top:0">Subsystem codes</h2><table>${ST.subsystems.map((x) => `<tr><td class="mono">${esc(x.code)}</td>
      <td><input type="text" value="${esc(x.name)}" data-sub="${esc(x.code)}" maxlength="40"></td><td><button data-rm="${esc(x.code)}">Remove</button></td></tr>`).join("")}</table>
      <form id="addsub" class="row" style="margin-top:8px"><input type="text" name="code" maxlength="4" placeholder="ARM" style="width:80px" required>
        <input type="text" name="name" maxlength="40" placeholder="Arm" class="grow" required><button class="primary">Add</button></form>
      <p class="dim small">A code that has parts numbered under it cannot be removed.</p></div>`;
  $("#gen").onsubmit = async (e) => { e.preventDefault(); const d = formData(e.target);
    try { await send("/api/make/settings", { season: d.season, processes: d.processes.split("\n") }, "PUT"); await load(); toast("saved"); settings(); } catch (err) { fail(err); } };
  $$("[data-sub]").forEach((i) => i.onchange = async () => { try { await send("/api/make/subsystems/" + i.dataset.sub, { name: i.value }, "PUT"); await load(); toast("saved"); } catch (e) { fail(e); } });
  $$("[data-rm]").forEach((b) => b.onclick = async () => { try { await api("/api/make/subsystems/" + b.dataset.rm, { method: "DELETE" }); await load(); settings(); } catch (e) { fail(e); } });
  $("#addsub").onsubmit = async (e) => { e.preventDefault(); const d = formData(e.target);
    try { await send("/api/make/subsystems/" + encodeURIComponent(d.code.toUpperCase()), { name: d.name }, "PUT"); await load(); settings(); } catch (err) { fail(err); } };
}

// ------------------------------------------------------------------------------------------------------------------ routing
function route() {
  const [page, arg] = (location.hash.slice(1) || "shop").split("/");
  $$("#nav a").forEach((a) => a.classList.toggle("on", a.getAttribute("href") === "#" + (page === "job" ? "shop" : page === "part" ? "parts" : page)));
  const chip = $("#who-chip"); chip.hidden = false; chip.textContent = ST.me.name + (ST.me.admin ? " · admin" : "");
  ({ shop, parts, part: () => partPage(arg), job: () => jobPage(arg), help, video, settings }[page] || shop)();
}
async function reload() { await load(); route(); }
async function refresh() {                              // what others did meanwhile; never while someone is typing
  if (document.visibilityState !== "visible" || (document.activeElement && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName))) return;
  const page = (location.hash.slice(1) || "shop").split("/")[0];
  if (!["shop", "parts"].includes(page) || ($("#newp") && $("#newp").open) || ($("#made") && $("#made").innerHTML)) return;
  try { await reload(); } catch (e) { /* offline: keep what is shown */ }
}
async function boot() {
  const t = LS.get("theme", ""); if (t) document.documentElement.dataset.theme = t;
  try { await load(); } catch (e) {
    view().innerHTML = `<div class="panel"><h1>Make2429</h1><p>${esc(e.message)}</p>
      <p>${e.status === 400 ? 'Open <a href="/#settings">Gear2429 → Settings</a>, type your name, and come back.' : 'Sign in on <a href="/">Gear2429</a> first, then come back.'}</p></div>`;
    return;
  }
  addEventListener("hashchange", route);
  document.addEventListener("visibilitychange", refresh);
  setInterval(refresh, 20000);
  route();
}
boot();

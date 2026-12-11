// Team2429 manuals (team.frc2429.org/manuals): tool, part and gear manuals the team keeps in one place, by category.  The shelf is a
// tree at the top of the page: a colored row per category (closed until clicked), in it a line per item (title and kinds of file),
// and an item opens to show its note, its files and, for whoever may change it, Add files / Edit / Delete.  An item has a title, one
// category, a short note and any number of files (the manual, its video, its slides...): the files dropped on the box together make
// one item.  Mentors also get a button that exports the whole shelf.
"use strict";
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let DATA = null, BUSY = 0;
const VIEW = { q: "", cats: new Set(), items: new Set() };     // the search text, and which categories and items are open
// One color per category (names as in manuals.py CATEGORIES); a category not listed here is grey.
const COLORS = { "Safety": "#d1242f", "Build": "#d4630a", "Design": "#0e9aa7", "Electrical": "#b08800", "Programming": "#1a7f37",
  "Competition": "#8250df", "Team": "#8a5a2b", "Other": "#6e7781" };
const color = (c) => COLORS[c] || "#6e7781";
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

function toast(msg) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.append(t); setTimeout(() => t.remove(), 4000);
}
const size = (n) => n >= 1048576 ? (n / 1048576).toFixed(n >= 10485760 ? 0 : 1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
const day = (t) => new Date(t * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
const ext = (name) => (name.includes(".") ? name.split(".").pop() : "").toLowerCase();
const options = (chosen) => DATA.categories.map((c) => `<option${c === chosen ? " selected" : ""}>${esc(c)}</option>`).join("");

async function load() {
  const r = await fetch("/api/manuals");
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { $("#manuals").innerHTML = `<p class="err">${esc(j.detail || "Could not load the manuals (" + r.status + ")")}</p>`; return; }
  const first = DATA === null;
  DATA = j;
  if (first) {                                   // a shared link: /manuals?q=bandsaw searches, /manuals#m-<id> opens that item
    VIEW.q = new URLSearchParams(location.search).get("q") || "";
    const m = location.hash.startsWith("#m-") && DATA.items.find((x) => x.id === location.hash.slice(3));
    if (m) { VIEW.cats.add(m.category); VIEW.items.add(m.id); }
  }
  draw();
  if (first && location.hash.startsWith("#m-")) { const el = document.getElementById(location.hash.slice(1)); if (el) el.scrollIntoView(); }
}

function fileRow(m, f) {
  return `<li><span class="kind">${esc(f.kind)}</span><a class="fname" href="${esc(f.url)}" target="_blank" rel="noopener">${esc(f.name)}</a>
    <span class="fend"><span class="role">${size(f.size)}</span><a class="out" href="${esc(f.url)}?download=1">Download</a>
    ${m.can_edit ? `<button class="x" title="Remove this file" data-rmfile="${esc(m.id)}" data-fid="${esc(f.fid)}">&times;</button>` : ""}</span></li>`;
}

function itemNode(m) {
  const kinds = [...new Set(m.files.map((f) => f.kind))].join(" · ");
  return `<details class="mitem" id="m-${esc(m.id)}" data-item="${esc(m.id)}"${VIEW.items.has(m.id) ? " open" : ""}>
    <summary><span class="mtitle">${esc(m.title)}</span><span class="role">${esc(kinds)}${m.files.length > 1 ? " · " + plural(m.files.length, "file") : ""}</span></summary>
    <div class="mbody">
      ${m.note ? `<p class="mnote">${esc(m.note)}</p>` : ""}
      <ul class="mfiles">${m.files.map((f) => fileRow(m, f)).join("")}</ul>
      <p class="role">Added by ${esc(m.by_name)} · ${day(m.at)} · ${size(m.size)}</p>
      ${m.can_edit ? `<div class="mact"><label class="btn small" for="more-${esc(m.id)}">Add files</label>
        <input id="more-${esc(m.id)}" type="file" multiple hidden data-more="${esc(m.id)}">
        <button data-edit="${esc(m.id)}">Edit</button><button data-del="${esc(m.id)}">Delete</button></div>` : ""}
      <div class="itemup"></div></div></details>`;
}

function catNode(c, list, open) {
  return `<details class="mcat" data-cat="${esc(c)}" style="--c:${color(c)}"${open ? " open" : ""}>
    <summary><span class="cattag">${esc(c)}</span><span class="count">${plural(list.length, "item")}</span></summary>
    <div class="mitems">${list.map(itemNode).join("")}</div></details>`;
}

function draw() {
  const keep = { title: $("#title") ? $("#title").value : "", cat: $("#cat") ? $("#cat").value : "", note: $("#note") ? $("#note").value : "" };
  const q = VIEW.q.toLowerCase();
  const found = DATA.items.filter((m) => !q || [m.title, m.note, m.by_name, m.category, ...m.files.map((f) => f.name + " " + f.kind)]
    .join(" ").toLowerCase().includes(q));
  const byCat = DATA.categories.map((c) => [c, found.filter((m) => m.category === c).sort((a, b) => a.title.localeCompare(b.title))])
    .filter(([, list]) => list.length);
  const files = DATA.items.reduce((a, m) => a + m.files.length, 0), total = DATA.items.reduce((a, m) => a + m.size, 0);
  $("#manuals").innerHTML = `
    <section class="card"><h2>On the shelf <span class="dim">${plural(DATA.items.length, "item")}, ${plural(files, "file")}</span></h2>
      <div class="bar treebar"><input id="q" type="search" placeholder="Find a manual by title, note, file or who added it" value="${esc(VIEW.q)}">
        <button id="openall">Open all</button><button id="closeall">Close all</button></div>
      ${byCat.length ? `<div class="tree">${byCat.map(([c, list]) => catNode(c, list, q ? true : VIEW.cats.has(c))).join("")}</div>`
        : `<p class="dim">${q ? "No match." : "Nothing here yet. Be the first to add a manual (below)."}</p>`}
    </section>
    <section class="card"><h2>Add a manual</h2>
      <div class="ed addform">
        <label>Title <input id="title" maxlength="${DATA.title_max}" placeholder="e.g. Bandsaw (Grizzly G0555)" value="${esc(keep.title)}"></label>
        <label>Category <select id="cat">${options(keep.cat || "Other")}</select></label>
        <label><span>Short note <span class="hint2">(optional: which tool or part it is for, anything worth knowing)</span></span>
          <input id="note" maxlength="${DATA.note_max}" placeholder="e.g. In the back room: blade change on page 14" value="${esc(keep.note)}"></label>
      </div>
      <div id="drop" class="drop" tabindex="0">Drop the files here (a PDF, its video, its slides...): they become <b>one item</b>. Or
        <label class="btn" for="pick">choose files</label><input id="pick" type="file" multiple hidden>
        <div class="dim">Up to ${DATA.max_mb} MB each. Kinds taken: ${esc(DATA.types.join(", "))}. No title: the first file's name is used.</div></div>
      <div id="up"></div></section>
    ${DATA.me.mentor ? `<section class="card"><h2>Backup (mentors)</h2>
      <p class="dim">Every item, its files and its note in one zip (${DATA.items.length} items, ${files} files, ${size(total)}). Keep a copy somewhere other than
        the server: unpacking it into the manuals folder rebuilds the shelf.</p>
      <p><a class="btn" href="/api/manuals/export.zip" download>Export everything (zip)</a></p></section>` : ""}
    <dialog id="edit"></dialog>`;
  const qi = $("#q"); qi.oninput = () => { const at = qi.selectionStart; VIEW.q = qi.value; draw(); const n = $("#q"); n.focus(); n.setSelectionRange(at, at); };
  $("#openall").onclick = () => { DATA.categories.forEach((c) => VIEW.cats.add(c)); draw(); };
  $("#closeall").onclick = () => { VIEW.cats.clear(); VIEW.items.clear(); draw(); };
  // remember what is open, so a reload after an upload or an edit keeps the tree as it was (a search opens every category it matches)
  $$("details.mcat").forEach((d) => d.ontoggle = () => { if (!VIEW.q) { if (d.open) VIEW.cats.add(d.dataset.cat); else VIEW.cats.delete(d.dataset.cat); } });
  $$("details.mitem").forEach((d) => d.ontoggle = () => { if (d.open) VIEW.items.add(d.dataset.item); else VIEW.items.delete(d.dataset.item); });
  const drop = $("#drop");
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); addItem([...e.dataTransfer.files]); };
  $("#pick").onchange = (e) => { addItem([...e.target.files]); e.target.value = ""; };
  $$("[data-more]").forEach((i) => i.onchange = (e) => { addFiles(i.dataset.more, [...e.target.files]); e.target.value = ""; });
  $$("[data-del]").forEach((b) => b.onclick = () => del(b.dataset.del));
  $$("[data-rmfile]").forEach((b) => b.onclick = () => removeFile(b.dataset.rmfile, b.dataset.fid));
  $$("[data-edit]").forEach((b) => b.onclick = () => edit(b.dataset.edit));
}

// a progress line for one file, in the given box
function upline(box, f) {
  const line = document.createElement("div"); line.className = "upline";
  line.innerHTML = `<span>${esc(f.name)}</span> <progress max="1" value="0"></progress> <span class="msg dim">waiting</span>`;
  box.append(line);
  const bad = !DATA.types.includes(ext(f.name)) ? `not a kind this shelf takes (${DATA.types.join(", ")})`
    : f.size > DATA.max_mb * 1048576 ? `bigger than ${DATA.max_mb} MB` : "";
  if (bad) { line.querySelector(".msg").textContent = bad; line.classList.add("err"); }
  return bad ? null : line;
}

// the dropped files, one after the other: the first that goes through makes the item, the rest join it
async function addItem(files) {
  const head = { title: $("#title").value, category: $("#cat").value, note: $("#note").value };
  let id = null;
  for (const f of files) {
    const line = upline($("#up"), f); if (!line) continue;
    BUSY++;
    try {
      const j = await send(id ? `/api/manuals/${encodeURIComponent(id)}/files` : "/api/manuals", f, line, id ? {} : head);
      if (!id) { id = j.id; VIEW.cats.add(j.category); VIEW.items.add(j.id); }   // the new item shows open in the tree
      line.querySelector(".msg").textContent = "added";
    } catch (e) { line.querySelector(".msg").textContent = e.message; line.classList.add("err"); }
    BUSY--;
  }
  if (id) { $("#title").value = ""; $("#note").value = ""; }
  await refresh("#up");
}

async function addFiles(id, files) {
  const box = $(`#m-${CSS.escape(id)} .itemup`);
  for (const f of files) {
    const line = upline(box, f); if (!line) continue;
    BUSY++;
    try { await send(`/api/manuals/${encodeURIComponent(id)}/files`, f, line, {}); line.querySelector(".msg").textContent = "added"; }
    catch (e) { line.querySelector(".msg").textContent = e.message; line.classList.add("err"); }
    BUSY--;
  }
  await refresh(`#m-${CSS.escape(id)} .itemup`);
}

// reload the list, keeping the progress lines of the box that was busy (and what is typed in the form)
async function refresh(boxSel) {
  const keep = $(boxSel) ? $(boxSel).innerHTML : "";
  const r = await fetch("/api/manuals"); if (!r.ok) return;
  DATA = await r.json(); draw();
  if ($(boxSel)) $(boxSel).innerHTML = keep;
}

function send(url, f, line, head) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", url);
    x.setRequestHeader("X-Filename", encodeURIComponent(f.name));
    if (head.title) x.setRequestHeader("X-Title", encodeURIComponent(head.title));
    if (head.category) x.setRequestHeader("X-Category", encodeURIComponent(head.category));
    if (head.note) x.setRequestHeader("X-Note", encodeURIComponent(head.note));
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
  if (!confirm(`Delete "${m.title}" and its ${m.files.length} file${m.files.length === 1 ? "" : "s"} from the shelf? This cannot be undone.`)) return;
  const r = await fetch("/api/manuals/" + encodeURIComponent(id), { method: "DELETE" });
  if (!r.ok) { toast((await r.json().catch(() => ({}))).detail || "Could not delete"); return; }
  toast("Deleted"); load();
}

async function removeFile(id, fid) {
  const m = DATA.items.find((x) => x.id === id), f = m.files.find((x) => x.fid === fid);
  const last = m.files.length === 1;
  if (!confirm(last ? `"${f.name}" is the only file of "${m.title}": removing it deletes the item. Go ahead?` : `Remove "${f.name}" from "${m.title}"?`)) return;
  const r = await fetch(`/api/manuals/${encodeURIComponent(id)}/files/${encodeURIComponent(fid)}`, { method: "DELETE" });
  if (!r.ok) { toast((await r.json().catch(() => ({}))).detail || "Could not remove it"); return; }
  toast(last ? "Item deleted" : "Removed"); load();
}

function edit(id) {
  const m = DATA.items.find((x) => x.id === id), d = $("#edit");
  d.innerHTML = `<form class="ed" method="dialog"><h2>Edit</h2>
    <label>Title <input name="title" required maxlength="${DATA.title_max}" value="${esc(m.title)}"></label>
    <label>Category <select name="category">${options(m.category)}</select></label>
    <label>Short note <input name="note" maxlength="${DATA.note_max}" value="${esc(m.note)}"></label>
    <p class="err" hidden></p>
    <div class="btns"><button value="cancel" formnovalidate>Cancel</button><button value="save" class="btn">Save</button></div></form>`;
  const form = $("form", d);
  form.onsubmit = async (e) => {
    if (e.submitter && e.submitter.value === "cancel") return;
    e.preventDefault();
    const el = form.elements;                    // (form.title would be the form's own title, not the field)
    const body = { title: el.namedItem("title").value, category: el.namedItem("category").value, note: el.namedItem("note").value };
    const r = await fetch("/api/manuals/" + encodeURIComponent(id), { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!r.ok) { const p = $(".err", form); p.hidden = false; p.textContent = (await r.json().catch(() => ({}))).detail || "Could not save"; return; }
    d.close(); load();
  };
  d.showModal();
}

window.addEventListener("beforeunload", (e) => { if (BUSY) { e.preventDefault(); e.returnValue = ""; } });
load();

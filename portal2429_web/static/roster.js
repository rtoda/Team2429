// Team2429 roster (team.frc2429.org/roster): student leaders, students and mentors, from the team's one list of people (kept in
// Gear2429).  Everyone signed in sees it; you edit your own Slack name, interest and name, and mentors edit anyone's and set who leads.
"use strict";
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
  return j;
}
function toast(msg) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.append(t); setTimeout(() => t.remove(), 3500);
}
let DATA = null, SHOW_ALL = false;
const SECTIONS = [["leader", "Student leaders"], ["student", "Students"], ["mentor", "Mentors"]];
const treeName = (k) => ((DATA.trees || []).find((t) => t.key === k) || {}).name || k;
const full = (p) => `${p.first} ${p.last}`.trim();
const mails = () => DATA.me.mentor;                    // e-mail addresses are for mentors: a student's list names people, nothing more

function row(p) {
  const me = p.id === DATA.me.id, can = me || DATA.me.mentor;
  return `<tr class="${me ? "me" : ""}"><td><b>${esc(full(p))}</b>${p.category === "leader" && (p.role || (p.signs || []).length) ? `<div class="role">${esc(p.role)}${(p.signs || []).length ? `${p.role ? " · " : ""}signs off ${p.signs.map((k) => esc(treeName(k))).join(", ")}` : ""}</div>` : ""}</td>
    ${mails() ? `<td><a href="mailto:${esc(p.id)}">${esc(p.id)}</a></td>` : ""}
    <td>${p.slack ? `@${esc(p.slack)}` : '<span class="dim">–</span>'}</td>
    <td>${p.interest ? esc(p.interest) : '<span class="dim">–</span>'}</td>
    <td class="act">${can ? `<button data-edit="${esc(p.id)}">${me ? "Edit mine" : "Edit"}</button>` : ""}</td></tr>`;
}

function draw() {
  const q = ($("#q") && $("#q").value || "").toLowerCase();
  const hit = (p) => !q || [full(p), mails() ? p.id : "", p.slack, p.role, p.interest].join(" ").toLowerCase().includes(q);
  const mine = DATA.people.find((p) => p.id === DATA.me.id);
  $("#roster").innerHTML = `
    ${mine && (!mine.slack || DATA.me.auto) ? `<div class="note">Add ${DATA.me.auto ? "your name" : ""}${DATA.me.auto && !mine.slack ? " and " : ""}${mine.slack ? "" : "your Slack name"} so the team can reach you:
      <button data-edit="${esc(mine.id)}">Edit mine</button></div>` : ""}
    <div class="bar"><input id="q" type="search" placeholder="Find a name, ${mails() ? "e-mail, " : ""}Slack name, interest or role" value="${esc(q)}">
      ${DATA.me.mentor ? '<button id="add">Add a person</button><a class="bk" href="/api/backup.json" download title="The tiles and this roster as one JSON file, for safe keeping (mentors)">Download backup</a>' : ""}</div>
    ${SECTIONS.map(([cat, title]) => { const list = DATA.people.filter((p) => p.category === cat && hit(p));
      return `<section class="card"><h2>${title} <span class="dim">${list.length}</span></h2>${list.length ? `<div class="scroll"><table>
        <tr><th>Name</th>${mails() ? "<th>Team e-mail</th>" : ""}<th>Slack</th><th>Interest</th><th></th></tr>${list.map(row).join("")}</table></div>`
        : `<p class="dim">${q ? "No match." : cat === "leader" ? "No student leaders set yet." + (DATA.me.mentor ? " Edit a student to make them one." : "") : "Nobody yet."}</p>`}</section>`; }).join("")}
    <p class="dim small">Everyone signed in to the team sites sees this list; e-mail addresses show only to mentors. The roster holds no phone numbers.
      A name here is the one every team site shows (first name and last initial).</p>`;
  const qi = $("#q"); qi.oninput = () => { const at = qi.selectionStart; draw(); const n = $("#q"); n.focus(); n.setSelectionRange(at, at); };
  $$("[data-edit]").forEach((b) => b.onclick = () => edit(DATA.people.find((p) => p.id === b.dataset.edit)));
  if ($("#add")) $("#add").onclick = () => edit(null);
}

function edit(p) {
  const adding = !p, me = p && p.id === DATA.me.id, boss = DATA.me.mentor;
  const lockFirst = !adding && !boss && !DATA.me.auto;
  const d = document.createElement("dialog");
  d.innerHTML = `<form method="dialog" class="ed"><h2>${adding ? "Add a person" : me ? "Your details" : esc(full(p))}</h2>
    ${adding ? `<label>Team e-mail<input name="email" type="email" required placeholder="name@lacanadaengineeringclub.org" autocapitalize="off"></label>` : `<p class="dim">${esc(p.id)}</p>`}
    <div class="two"><label>First name<input name="first" value="${esc(adding ? "" : p.first)}" ${lockFirst ? "readonly" : ""} required></label>
      <label>Last name<input name="last" value="${esc(adding ? "" : p.last)}" placeholder="an initial is enough"></label></div>
    ${lockFirst ? '<p class="dim small">A mentor changes a first name. Your last name: write it out, or shorten it to its initial.</p>' : ""}
    <label>Slack name<input name="slack" value="${esc(adding ? "" : p.slack)}" placeholder="your Slack display name, spaces are fine" maxlength="80" autocapitalize="off"></label>
    <label><span>Interest <span class="dim">(30 characters)</span></span><input name="interest" maxlength="30" value="${esc(adding ? "" : p.interest)}" placeholder="CAD, programming, outreach…"></label>
    ${boss ? `<label>On the roster as<select name="category" ${!adding && p.signs_off ? "disabled" : ""}>
        ${[["student", "Student"], ["leader", "Student leader"], ["mentor", "Mentor"]].map(([v, w]) =>
          `<option value="${v}" ${(adding ? "student" : p.category) === v ? "selected" : ""}>${w}</option>`).join("")}</select></label>
      ${!adding && p.signs_off ? '<p class="dim small">Signs off skills (Gear\'s settings), so always with the mentors.</p>'
        : '<p class="dim small">Listing someone as a mentor does not let them sign off skills: that is set in Gear\'s settings.</p>'}
      <label><span>Role <span class="dim">(student leaders)</span></span><input name="role" value="${esc(adding ? "" : p.role)}" placeholder="captain, build lead, scouting lead…"></label>
      <fieldset class="signs" ${(adding ? "student" : p.category) === "leader" ? "" : "hidden"}><legend>Can sign off in Skill2429 <span class="dim">(a leader, for these trees; never their own skills)</span></legend>
        ${(DATA.trees || []).map((t) => `<label class="chk"><input type="checkbox" name="signs" value="${esc(t.key)}" ${!adding && (p.signs || []).includes(t.key) ? "checked" : ""}> ${esc(t.name)}</label>`).join("")}</fieldset>` : ""}
    <p class="err" hidden></p>
    <div class="btns"><button value="cancel" formnovalidate>Cancel</button><button class="primary" value="save">Save</button></div></form>`;
  document.body.append(d); d.showModal();
  const cat = d.querySelector("[name=category]"), fs = d.querySelector(".signs");
  if (cat && fs) cat.onchange = () => { fs.hidden = cat.value !== "leader"; };
  d.querySelector("form").onsubmit = async (e) => {
    if (e.submitter && e.submitter.value === "cancel") { d.close(); d.remove(); return; }
    e.preventDefault();
    const f = new FormData(e.target), body = {};
    for (const k of ["first", "last", "slack", "interest", "role"]) if (f.has(k)) body[k] = f.get(k).trim();
    if (boss && e.target.category && !e.target.category.disabled) body.category = e.target.category.value;
    if (boss) body.signs = f.getAll("signs").length && (body.category || (p && p.category)) === "leader" ? f.getAll("signs") : [];
    try {
      if (adding) await api("/api/roster/add", { email: f.get("email").trim(), ...body });
      else await api("/api/roster/edit", { id: p.id, ...body });
      d.close(); d.remove(); await load(); toast("Saved");
    } catch (err) { const el = d.querySelector(".err"); el.hidden = false; el.textContent = err.message; }
  };
}

async function load() {
  try { DATA = await api("/api/roster"); draw(); }
  catch (e) { $("#roster").innerHTML = `<div class="note">${esc(e.message)}</div>`; }
}
load();

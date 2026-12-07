// Skill2429: each student's skills as trees that mentors sign off.  One page of the Gear2429 app (gear_web/skills.py is its server).
// Pages: #overview, #tree/<tree>/<person>/<category>, #signoff (mentors), #edit (mentors).
"use strict";
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const view = () => $("#view");
const LS = {                                            // the same keys as Gear2429: one name and theme for both pages
  get(k, d) { try { const v = localStorage.getItem("g2429." + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem("g2429." + k, JSON.stringify(v)); } catch (e) { /* private mode: not kept */ } },
};
async function api(path, opts = {}) {
  const headers = { "X-Gear-Code": LS.get("code", ""), "X-Gear-Who": encodeURIComponent(LS.get("name", "")), "Content-Type": "application/json", ...(opts.headers || {}) };
  const r = await fetch(path, { ...opts, headers });
  const body = (r.headers.get("content-type") || "").includes("json") ? await r.json() : await r.text();
  if (!r.ok) {
    const d = body && body.detail;
    const e = new Error(d && d.problems ? d.problems.join("\n") : d || `HTTP ${r.status}`); e.status = r.status; e.problems = d && d.problems; throw e;
  }
  return body;
}
const send = (path, body, method = "POST") => api(path, { method, body: JSON.stringify(body || {}) });
function toast(msg, ms = 2600) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.appendChild(t); setTimeout(() => t.remove(), ms);
}
const fail = (e) => toast(e.message || String(e), 5000);
const pct = (d, n) => (n ? Math.round((100 * d) / n) : 100);
const day = (t) => new Date(t * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });

// ------------------------------------------------------------------------------------------------------------------ the data
let ST = null;                                          // { me, rev, set, people, progress }
let DRAFT = null, DRAFT_REV = 0, OPEN = new Set();      // the editor's working copy, kept while the page lives
async function load() { ST = await api("/api/skills/state"); document.body.classList.toggle("mentor", ST.me.mentor); document.body.classList.toggle("signer", !!(ST.me.signs || []).length); }
// What this person may sign off: a mentor, everything; a student leader, the trees a mentor gave them (never their own progress).
const canSign = () => ST.me.mentor || (ST.me.signs || []).length > 0;
const signsTree = (tkey) => ST.me.mentor || (ST.me.signs || []).includes(tkey);
const trees = () => ST.set.trees;
// Requests for sign-off: a student asks on a skill; the mentors and leaders who sign that tree see it waiting.
const reqOf = (pid, key) => (ST.requests || []).find((r) => r.person === pid && r.skill === key);
const skillInfo = (key) => { for (const t of trees()) for (const c of t.categories) for (const k of c.skills) if (k.key === key) return { skill: k, tree: t, cat: c }; return null; };
const waiting = () => (ST.requests || []).filter((r) => r.person !== ST.me.id && skillInfo(r.skill) && signsTree(skillInfo(r.skill).tree.key));
const students = () => ST.people.filter((p) => !p.mentor && !p.hidden);
const person = (id) => ST.people.find((p) => p.id === id);

// What is done, open or locked for one person.  An empty category or tree counts as complete.
function calc(pid) {
  const pr = ST.progress[pid] || {}, T = {}, C = {}, S = {};
  const done = (k) => (pr[k] || [])[0] === "complete";
  for (const t of trees()) {
    let d = 0, n = 0;
    for (const c of t.categories) {
      const cd = c.skills.filter((k) => done(k.key)).length;
      C[t.key + "/" + c.key] = { done: cd, total: c.skills.length, complete: cd === c.skills.length };
      d += cd; n += c.skills.length;
    }
    T[t.key] = { done: d, total: n, complete: d === n };
  }
  for (const t of trees()) {
    T[t.key].locked = !!(t.requires && T[t.requires] && !T[t.requires].complete);
    for (const c of t.categories) {
      const cc = C[t.key + "/" + c.key];
      cc.locked = T[t.key].locked || c.requires.some((r) => C[t.key + "/" + r] && !C[t.key + "/" + r].complete);
      for (const k of c.skills) {
        S[k.key] = pr[k.key] ? pr[k.key][0] : cc.locked || k.requires.some((r) => !done(r)) ? "locked" : "open";
      }
    }
  }
  return { T, C, S, pr };
}

// ------------------------------------------------------------------------------------------------------------------ overview
function overview() {
  const st = students(), calcs = Object.fromEntries(st.map((p) => [p.id, calc(p.id)]));
  const mine = !ST.me.mentor && calcs[ST.me.id];
  const avg = (t) => (st.length ? Math.round(st.reduce((a, p) => a + pct(calcs[p.id].T[t.key].done, calcs[p.id].T[t.key].total), 0) / st.length) : 0);
  const card = (t, c, sub, to) => `<a class="tcard ${c && c.locked ? "locked" : ""}" href="#tree/${t.key}/${encodeURIComponent(to)}">
      <span class="ic">${esc(t.icon || "🌳")}</span><b>${esc(t.name)}</b>
      <div class="bar"><i class="done" style="width:${c ? pct(c.done, c.total) : avg(t)}%"></i></div><span class="n">${sub}</span></a>`;
  const nw = canSign() ? waiting().length : 0;
  view().innerHTML = `
    ${nw ? `<div class="tip"><a href="#signoff"><b>${nw} skill${nw === 1 ? " is" : "s are"} waiting for sign-off</b> &rarr;</a></div>` : ""}
    ${mine ? `<h1>Your skills</h1><div class="cards">${trees().map((t) => { const c = mine.T[t.key];
        return card(t, c, c.locked ? `🔒 after ${esc((trees().find((x) => x.key === t.requires) || {}).name || "")}` : `${c.done} of ${c.total}`, ST.me.id); }).join("")}</div>` : ""}
    <h1>The team <span class="dim small">${st.length} student${st.length === 1 ? "" : "s"}</span></h1>
    ${st.length ? `<div class="cards">${trees().map((t) => card(t, null, `team average ${avg(t)}%`, LS.get("skillStudent", "") || st[0].id)).join("")}</div>
    <div class="panel scroll"><table class="ptable"><tr><th>Student</th>${trees().map((t) => `<th class="p" title="${esc(t.name)}">${esc(t.icon || "")} ${esc(t.name)}</th>`).join("")}</tr>
      ${st.map((p) => `<tr class="${p.id === ST.me.id ? "me" : ""}"><td><a href="#tree/${trees()[0] ? trees()[0].key : ""}/${encodeURIComponent(p.id)}">${esc(p.name)}</a></td>
        ${trees().map((t) => { const c = calcs[p.id].T[t.key], v = pct(c.done, c.total);
          return `<td class="p ${c.complete && c.total ? "full" : ""}" style="--pct:${v}%"><a href="#tree/${t.key}/${encodeURIComponent(p.id)}">${c.locked && !c.done ? "🔒" : v + "%"}</a></td>`; }).join("")}</tr>`).join("")}
    </table></div>`
    : `<div class="tip">No students yet. A student is on the list from the first time they open this page${ST.me.mentor ? "; you can also add them below" : ""}.</div>`}
    <div class="panel mentor-only"><h2 style="margin-top:0">People</h2>
      <p class="dim small">Everyone who has signed in to a team site. These names are the ones Gear, Scout, Scope and the portal show for each
        e-mail. Mentors are not students. Hiding someone (a graduate, say) keeps their record.</p>
      <div class="scroll"><table>${ST.people.map((p) => `<tr><td>${esc(p.name)} ${p.mentor ? '<span class="flag good">mentor</span>' : ""}${p.hidden ? '<span class="flag">hidden</span>' : ""}</td>
        <td class="dim small">${esc(p.id)}</td><td class="num"><button data-ren="${esc(p.id)}">Rename</button>
        ${p.mentor ? "" : `<button data-hide="${esc(p.id)}" data-to="${p.hidden ? 0 : 1}">${p.hidden ? "Show" : "Hide"}</button>`}</td></tr>`).join("")}</table></div>
      <form id="addp" class="row" style="margin-top:10px"><input type="text" name="email" class="grow" placeholder="student's sign-in e-mail" autocomplete="off" autocapitalize="off">
        <input type="text" name="name" class="grow" placeholder="name (first name, last initial)"><button class="primary">Add a student</button></form>
      <p style="margin-bottom:0"><button id="csv">Download everyone's progress (CSV)</button></p></div>`;
  $$("[data-ren]").forEach((b) => b.onclick = async () => {
    const p = person(b.dataset.ren), name = prompt("Name", p.name);
    if (name && name.trim()) try { await send("/api/skills/people", { id: p.id, name: name.trim() }, "PATCH"); await load(); route(); } catch (e) { fail(e); }
  });
  $$("[data-hide]").forEach((b) => b.onclick = async () => {
    try { await send("/api/skills/people", { id: b.dataset.hide, hidden: b.dataset.to === "1" }, "PATCH"); await load(); route(); } catch (e) { fail(e); }
  });
  if ($("#addp")) $("#addp").onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target);
    try { await send("/api/skills/people", { email: f.get("email"), name: f.get("name") }); await load(); route(); toast("added"); } catch (err) { fail(err); }
  };
  if ($("#csv")) $("#csv").onclick = async () => {
    try {
      const r = await fetch("/api/skills/export.csv", { headers: { "X-Gear-Code": LS.get("code", ""), "X-Gear-Who": encodeURIComponent(LS.get("name", "")) } });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = "skill2429.csv"; a.click();
    } catch (e) { fail(e); }
  };
}

// ------------------------------------------------------------------------------------------------------------------ one tree
function layers(t) {                                    // a category goes one row below the lowest of the ones it waits on
  const depth = {}, by = Object.fromEntries(t.categories.map((c) => [c.key, c]));
  const d = (k, seen = new Set()) => {
    if (depth[k] != null) return depth[k];
    if (seen.has(k)) return 0;
    seen.add(k);
    return (depth[k] = by[k].requires.filter((r) => by[r]).reduce((m, r) => Math.max(m, d(r, seen) + 1), 0));
  };
  const rows = [];
  for (const c of t.categories) (rows[d(c.key)] = rows[d(c.key)] || []).push(c);
  return rows.filter(Boolean);
}
function drawLines(t, C) {
  const g = $("#graph"), svg = $("#lines"); if (!g || !svg) return;
  const b = g.getBoundingClientRect(), box = (k) => { const el = g.querySelector(`[data-cat="${CSS.escape(k)}"]`); return el && el.getBoundingClientRect(); };
  svg.setAttribute("viewBox", `0 0 ${b.width} ${b.height}`);
  svg.innerHTML = t.categories.flatMap((c) => c.requires.map((r) => {
    const a = box(r), z = box(c.key); if (!a || !z) return "";
    const x1 = a.left + a.width / 2 - b.left, y1 = a.bottom - b.top, x2 = z.left + z.width / 2 - b.left, y2 = z.top - b.top, m = (y1 + y2) / 2;
    return `<path class="${C[t.key + "/" + r].complete ? "done" : ""}" d="M${x1} ${y1} C${x1} ${m} ${x2} ${m} ${x2} ${y2}"/>`;
  })).join("");
}
const MARK = { complete: "✓", "in-progress": "◐", open: "", locked: "🔒" };
const WORD = { complete: "Complete", "in-progress": "In progress", open: "Open", locked: "Locked" };
let REDRAW = null;
function tree(tkey, pid, ckey) {
  const st = students();
  const t = trees().find((x) => x.key === tkey) || trees()[0];
  if (!t) { view().innerHTML = `<div class="tip">There are no trees yet.${ST.me.mentor ? ' Add one in <a href="#edit">Edit trees</a>.' : ""}</div>`; return; }
  let p = person(pid) || (!ST.me.mentor && person(ST.me.id)) || person(LS.get("skillStudent", "")) || st[0];
  if (!p || p.mentor) p = st[0];
  if (!p) { view().innerHTML = `<h1>${esc(t.icon)} ${esc(t.name)}</h1><div class="tip">No students yet: a student is on the list from the first time they open this page.</div>`; return; }
  LS.set("skillStudent", p.id);
  const c = calc(p.id), tc = c.T[t.key], go = (a, b, k) => `#tree/${a}/${encodeURIComponent(b)}${k ? "/" + k : ""}`;
  const cat = t.categories.find((x) => x.key === ckey);
  const canSet = signsTree(t.key) && (ST.me.mentor || p.id !== ST.me.id);
  view().innerHTML = `
    <div class="row" style="margin-bottom:10px"><select id="who" class="grow" aria-label="Student">${st.map((x) => `<option value="${esc(x.id)}" ${x.id === p.id ? "selected" : ""}>${esc(x.name)}${x.id === ST.me.id ? " (you)" : ""}</option>`).join("")}</select></div>
    <div class="pick">${trees().map((x) => { const xc = c.T[x.key];
      return `<a class="${x.key === t.key ? "on" : ""}" href="${go(x.key, p.id)}">${esc(x.icon || "")} ${esc(x.name)} <span class="n">${xc.locked && !xc.done ? "🔒" : pct(xc.done, xc.total) + "%"}</span></a>`; }).join("")}</div>
    <h1>${esc(t.icon || "")} ${esc(t.name)} <span class="dim small">${tc.done} of ${tc.total} · ${esc(p.name)}</span></h1>
    ${t.subtitle ? `<p class="dim" style="margin-top:-6px">${esc(t.subtitle)}</p>` : ""}
    ${tc.locked ? `<div class="tip">🔒 This tree opens when <a href="${go(t.requires, p.id)}">${esc((trees().find((x) => x.key === t.requires) || {}).name)}</a> is complete.</div>` : ""}
    <div id="graph"><svg id="lines" aria-hidden="true"></svg>${layers(t).map((row) => `<div class="layer">${row.map((x) => { const xc = c.C[t.key + "/" + x.key];
      return `<a class="cat ${xc.complete ? "complete" : xc.locked ? "locked" : "open"} ${cat && x.key === cat.key ? "sel" : ""}" data-cat="${esc(x.key)}" href="${go(t.key, p.id, x.key)}">
        <b>${xc.locked && !xc.complete ? "🔒 " : ""}${esc(x.name)}</b><div class="bar"><i class="done" style="width:${pct(xc.done, xc.total)}%"></i></div>
        <span class="n">${xc.done} of ${xc.total}</span></a>`; }).join("")}</div>`).join("")}</div>
    ${cat ? `<div class="panel" id="catp"><h2 style="margin-top:0">${esc(cat.name)}
        ${cat.requires.length ? `<span class="dim small">after ${cat.requires.map((r) => esc((t.categories.find((x) => x.key === r) || {}).name)).join(", ")}</span>` : ""}</h2>
      ${cat.skills.map((k) => { const s = c.S[k.key], pr = c.pr[k.key];
        return `<div class="skill ${s}"><div class="st" title="${WORD[s]}">${MARK[s]}</div><h3>${esc(k.name)} ${k.summary ? `<span>· ${esc(k.summary)}</span>` : ""}</h3>
          ${k.description ? `<p>${esc(k.description)}</p>` : ""}
          <div class="meta">${pr ? `${WORD[pr[0]]} · ${pr[0] === "complete" ? "signed off" : "set"} by ${esc(pr[1])}, ${day(pr[2])}`
            : s === "locked" ? `Locked${k.requires.length ? ": after " + k.requires.map((r) => esc((cat.skills.find((x) => x.key === r) || {}).name)).join(", ") : ""}` : "Open: ready to learn"}
            ${reqOf(p.id, k.key) ? `<span class="flag ask">⏳ asked for sign-off ${day(reqOf(p.id, k.key).at)}</span>` : ""}</div>
          ${!ST.me.mentor && p.id === ST.me.id && (s === "open" || s === "in-progress") ? (reqOf(p.id, k.key)
            ? `<div class="setst"><button data-unask="${esc(k.key)}">Take back my request</button></div>`
            : `<div class="setst"><button data-ask="${esc(k.key)}" class="primary">Ask for sign-off</button></div>`) : ""}
          ${canSet ? `<div class="setst">${[["", "Not started"], ["in-progress", "In progress"], ["complete", "Complete"]].map(([v, w]) =>
            `<button data-set="${esc(k.key)}" data-v="${v}" class="${(pr ? pr[0] : "") === v ? "on" : ""}">${w}</button>`).join("")}</div>` : ""}</div>`; }).join("") || '<p class="dim">No skills in this category yet.</p>'}
      ${canSet && cat.skills.length > 1 ? `<p style="margin:10px 0 0"><button id="allc">Complete all ${cat.skills.length}</button></p>` : ""}</div>`
    : `<p class="dim">Tap a box to see its skills.</p>`}`;
  $("#who").onchange = (e) => { location.hash = go(t.key, e.target.value, cat && cat.key); };
  const mark = async (skills, status) => {
    const y = scrollY;
    try { await send("/api/skills/progress", { people: [p.id], skills, status }); await load(); route(); scrollTo(0, y); } catch (e) { fail(e); }
  };
  $$("[data-set]").forEach((b) => b.onclick = () => mark([b.dataset.set], b.dataset.v));
  const ask = async (skill, on) => {
    const y = scrollY;
    try { await send("/api/skills/request", { skill, on }); await load(); route(); scrollTo(0, y); toast(on ? "Asked: a mentor or leader will look at it" : "Request taken back"); } catch (e) { fail(e); }
  };
  $$("[data-ask]").forEach((b) => b.onclick = () => ask(b.dataset.ask, true));
  $$("[data-unask]").forEach((b) => b.onclick = () => ask(b.dataset.unask, false));
  if ($("#allc")) $("#allc").onclick = () => mark(cat.skills.map((k) => k.key), "complete");
  REDRAW = () => drawLines(t, c.C); REDRAW();
  if (cat && ckey !== tree.shown) $("#catp").scrollIntoView({ block: "nearest", behavior: "smooth" });
  tree.shown = ckey;
}
addEventListener("resize", () => REDRAW && REDRAW());

// ------------------------------------------------------------------------------------------------------------------ sign off
function signoff() {
  const st = students().filter((p) => ST.me.mentor || p.id !== ST.me.id);
  const wait = waiting();
  view().innerHTML = `<h1>Sign off <span class="dim small">one status, for several students and several skills</span></h1>
    <div class="panel" id="reqs"><h2 style="margin-top:0">Asked for sign-off <span class="dim small">${wait.length} waiting</span></h2>
      ${wait.map((r) => { const i = skillInfo(r.skill), p = person(r.person);
        return `<div class="row reqrow"><span class="grow"><b>${esc(p ? p.name : r.person)}</b> · ${esc(i.skill.name)} <span class="dim small">${esc(i.tree.name)} · asked ${day(r.at)}</span></span>
          <button data-ok="${esc(r.person)}|${esc(r.skill)}" class="primary">Complete</button><button data-no="${esc(r.person)}|${esc(r.skill)}">Not yet</button></div>`; }).join("")
        || '<p class="dim" style="margin:0">Nothing waiting. When a student taps <b>Ask for sign-off</b> on a skill, it shows up here.</p>'}</div>
    <div class="panel"><h2 style="margin-top:0">1. Who</h2>
      <div class="row"><input id="pf" type="search" class="grow" placeholder="find a name…"><button id="pall">All</button><button id="pnone">None</button></div>
      <div class="ticks" id="plist" style="margin-top:8px">${st.map((p) => `<label><input type="checkbox" name="p" value="${esc(p.id)}">${esc(p.name)}</label>`).join("") || '<span class="dim">No students yet.</span>'}</div></div>
    <h2>2. Which skills</h2>
    ${!ST.me.mentor ? `<p class="dim small">You sign off ${trees().filter((t) => signsTree(t.key)).map((t) => esc(t.name)).join(" and ")}.</p>` : ""}
    ${trees().filter((t) => signsTree(t.key)).map((t) => `<details class="blk"><summary>${esc(t.icon || "")} ${esc(t.name)} <span class="dim small" data-count="${esc(t.key)}"></span></summary><div>
      ${t.categories.map((c) => `<div class="grp"><label><input type="checkbox" data-allof="${esc(t.key + "/" + c.key)}">${esc(c.name)}</label>
        <div class="in">${c.skills.map((k) => `<label><input type="checkbox" name="k" value="${esc(k.key)}" data-in="${esc(t.key + "/" + c.key)}" data-tree="${esc(t.key)}">${esc(k.name)}</label>`).join("")}</div></div>`).join("")}</div></details>`).join("")}
    <div class="stick row"><b>3.</b><select id="sv"><option value="complete">Complete</option><option value="in-progress">In progress</option><option value="">Not started (clear)</option></select>
      <button id="go" class="primary">Sign off</button><span id="sum" class="dim small"></span></div>`;
  const answer = async (pk, yes) => {
    const [person, skill] = pk.split("|");
    try {
      if (yes) await send("/api/skills/progress", { people: [person], skills: [skill], status: "complete" });
      else await send("/api/skills/request", { person, skill, on: false });
      await load(); toast(yes ? "Signed off" : "Request cleared"); signoff();
    } catch (e) { fail(e); }
  };
  $$("[data-ok]").forEach((b) => b.onclick = () => answer(b.dataset.ok, true));
  $$("[data-no]").forEach((b) => b.onclick = () => answer(b.dataset.no, false));
  const picked = (n) => $$(`input[name=${n}]:checked`).map((i) => i.value);
  const sum = () => {
    const a = picked("p").length, b = picked("k").length;
    $("#sum").textContent = `${a} student${a === 1 ? "" : "s"} × ${b} skill${b === 1 ? "" : "s"}`;
    $$("[data-count]").forEach((s) => { const n = $$(`input[name=k][data-tree="${CSS.escape(s.dataset.count)}"]:checked`).length; s.textContent = n ? `${n} chosen` : ""; });
  };
  view().onchange = sum; sum();
  $("#pf").oninput = (e) => { const q = e.target.value.toLowerCase(); $$("#plist label").forEach((l) => { l.hidden = !l.textContent.toLowerCase().includes(q); }); };
  $("#pall").onclick = () => { $$("#plist label:not([hidden]) input").forEach((i) => { i.checked = true; }); sum(); };
  $("#pnone").onclick = () => { $$("#plist input").forEach((i) => { i.checked = false; }); sum(); };
  $$("[data-allof]").forEach((a) => a.onchange = () => { $$(`input[data-in="${CSS.escape(a.dataset.allof)}"]`).forEach((i) => { i.checked = a.checked; }); sum(); });
  $("#go").onclick = async () => {
    const people = picked("p"), skills = picked("k"), status = $("#sv").value;
    if (!people.length || !skills.length) return toast("Choose at least one student and one skill");
    if (!status && !confirm(`Clear ${skills.length} skill${skills.length === 1 ? "" : "s"} for ${people.length} student${people.length === 1 ? "" : "s"}?`)) return;
    try { const r = await send("/api/skills/progress", { people, skills, status }); await load(); toast(`${r.changed} mark${r.changed === 1 ? "" : "s"} changed`); signoff(); } catch (e) { fail(e); }
  };
}

// ------------------------------------------------------------------------------------------------------------------ edit trees
function keyFrom(name, taken) {
  const base = (name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "item").slice(0, 30);
  let k = base, n = 2;
  while (taken.has(k)) k = `${base}-${n++}`;
  return k;
}
const dirty = () => DRAFT && JSON.stringify(DRAFT) !== JSON.stringify(ST.set);
function edit() {
  if (!DRAFT) { DRAFT = structuredClone(ST.set); DRAFT_REV = ST.rev; }
  const D = DRAFT, det = (id) => (OPEN.has(id) ? "open" : "");
  const mv = (at) => `<button class="mv" data-act="up" ${at} title="Move up">↑</button><button class="mv" data-act="down" ${at} title="Move down">↓</button><button class="mv danger" data-act="del" ${at} title="Delete">✕</button>`;
  view().innerHTML = `<div class="ed"><h1>Edit trees</h1>
    <div class="panel"><div class="line"><input type="text" data-f="name" value="${esc(D.name)}" placeholder="name of this set of trees" aria-label="Name of the set"></div>
      <div class="row"><button id="save" class="primary">Save changes</button><button id="discard">Discard changes</button>
        <button id="tofile">Save to a file</button><button id="fromfile">Load a file…</button><input id="file" type="file" accept=".json,application/json" hidden>
        <button id="starter">Starter trees</button><span id="dirty" class="dim small"></span></div>
      <p class="dim small" style="margin-bottom:0">Nothing changes for the team until <b>Save changes</b>, which first shows what would be added and removed.
        Deleting a skill deletes everyone's sign-offs on it; renaming or moving one keeps them.</p>
      <div id="pv" class="pv"></div></div>
    ${D.trees.map((t, ti) => `<details class="blk" data-open="t:${esc(t.key)}" ${det("t:" + t.key)}><summary>${esc(t.icon || "🌳")} ${esc(t.name) || "(no name)"} <span class="dim small">${t.categories.reduce((a, c) => a + c.skills.length, 0)} skills</span></summary><div>
      <div class="line"><input type="text" class="icon" data-f="icon" data-t="${ti}" value="${esc(t.icon)}" placeholder="🙂" aria-label="Icon">
        <input type="text" data-f="name" data-t="${ti}" value="${esc(t.name)}" placeholder="tree name">${mv(`data-t="${ti}"`)}</div>
      <div class="line"><input type="text" data-f="subtitle" data-t="${ti}" value="${esc(t.subtitle)}" placeholder="a line under the name"></div>
      <div class="line"><span class="small dim">Opens after the tree</span><select data-f="requires" data-t="${ti}"><option value="">(open from the start)</option>
        ${D.trees.filter((x) => x !== t).map((x) => `<option value="${esc(x.key)}" ${t.requires === x.key ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select>
        <span class="key">${esc(t.key)}</span></div>
      ${t.categories.map((c, ci) => `<details class="blk" data-open="c:${esc(t.key + "/" + c.key)}" ${det("c:" + t.key + "/" + c.key)}><summary>${esc(c.name) || "(no name)"} <span class="dim small">${c.skills.length} skills</span></summary><div>
        <div class="line"><input type="text" data-f="name" data-t="${ti}" data-c="${ci}" value="${esc(c.name)}" placeholder="category name">${mv(`data-t="${ti}" data-c="${ci}"`)}</div>
        ${t.categories.length > 1 ? `<div class="reqs"><span class="dim">Opens after</span>${t.categories.filter((x) => x !== c).map((x) =>
          `<label><input type="checkbox" data-req="${esc(x.key)}" data-t="${ti}" data-c="${ci}" ${c.requires.includes(x.key) ? "checked" : ""}>${esc(x.name)}</label>`).join("")}</div>` : ""}
        ${c.skills.map((k, si) => { const at = `data-t="${ti}" data-c="${ci}" data-s="${si}"`;
          return `<div class="sk"><div class="line"><input type="text" data-f="name" ${at} value="${esc(k.name)}" placeholder="skill name">${mv(at)}</div>
          <div class="line"><input type="text" data-f="summary" ${at} value="${esc(k.summary)}" placeholder="a few words for the list"></div>
          <textarea data-f="description" ${at} placeholder="what a student must show to have it signed off">${esc(k.description)}</textarea>
          <div class="reqs">${c.skills.length > 1 ? `<span class="dim">Opens after</span>${c.skills.filter((x) => x !== k).map((x) =>
            `<label><input type="checkbox" data-req="${esc(x.key)}" ${at} ${k.requires.includes(x.key) ? "checked" : ""}>${esc(x.name)}</label>`).join("")}` : ""}<span class="key">${esc(k.key)}</span></div></div>`; }).join("")}
        <p style="margin:8px 0 0"><button data-act="addskill" data-t="${ti}" data-c="${ci}">+ Skill</button></p></div></details>`).join("")}
      <p style="margin:8px 0 0"><button data-act="addcat" data-t="${ti}">+ Category</button></p></div></details>`).join("")}
    <p><button data-act="addtree">+ Tree</button></p></div>`;
  const at = (el) => { const t = D.trees[+el.dataset.t], c = t && el.dataset.c != null ? t.categories[+el.dataset.c] : null, k = c && el.dataset.s != null ? c.skills[+el.dataset.s] : null; return { t, c, k }; };
  const mark = () => { $("#dirty").textContent = dirty() ? "changes not saved yet" : "no changes"; };
  mark();
  $$("details[data-open]").forEach((d) => d.ontoggle = () => { d.open ? OPEN.add(d.dataset.open) : OPEN.delete(d.dataset.open); });
  const ed = $(".ed");
  ed.oninput = (e) => {
    const el = e.target;
    if (el.dataset.f) {
      const { t, c, k } = at(el), o = k || c || t || D;
      o[el.dataset.f] = el.dataset.f === "requires" ? el.value || null : el.value;
    } else if (el.dataset.req) {
      const { c, k } = at(el), o = k || c;
      o.requires = el.checked ? [...new Set([...o.requires, el.dataset.req])] : o.requires.filter((r) => r !== el.dataset.req);
    } else return;
    mark();
  };
  ed.onchange = (e) => { if (e.target.dataset.f === "name" || e.target.dataset.f === "icon") edit.keep(); };   // the lists of names follow
  edit.keep = () => { const y = scrollY; edit(); scrollTo(0, y); };
  ed.onclick = (e) => {
    const b = e.target.closest("[data-act]"); if (!b) return;
    const act = b.dataset.act, { t, c, k } = b.dataset.t != null ? at(b) : {};
    const list = k ? c.skills : c ? t.categories : D.trees, item = k || c || t, i = list.indexOf(item);
    const allSkills = new Set(D.trees.flatMap((x) => x.categories.flatMap((y) => y.skills.map((z) => z.key))));
    if (act === "addtree") { const key = keyFrom("tree", new Set(D.trees.map((x) => x.key))); D.trees.push({ key, name: "New tree", icon: "🌳", subtitle: "", requires: null, categories: [] }); OPEN.add("t:" + key); }
    else if (act === "addcat") { const key = keyFrom("category", new Set(t.categories.map((x) => x.key))); t.categories.push({ key, name: "New category", requires: [], skills: [] }); OPEN.add("c:" + t.key + "/" + key); }
    else if (act === "addskill") c.skills.push({ key: keyFrom(`${c.key}-skill`, allSkills), name: "New skill", summary: "", description: "", requires: [] });
    else if (act === "up" && i > 0) [list[i - 1], list[i]] = [list[i], list[i - 1]];
    else if (act === "down" && i < list.length - 1) [list[i + 1], list[i]] = [list[i], list[i + 1]];
    else if (act === "del") {
      const n = k ? 1 : c ? c.skills.length : t.categories.reduce((a, x) => a + x.skills.length, 0);
      if (n > 1 && !confirm(`Delete "${item.name}" and its ${n} skills?`)) return;
      list.splice(i, 1);
      if (k) c.skills.forEach((x) => { x.requires = x.requires.filter((r) => r !== k.key); });
      else if (c) t.categories.forEach((x) => { x.requires = x.requires.filter((r) => r !== c.key); });
      else D.trees.forEach((x) => { if (x.requires === t.key) x.requires = null; });
    } else return;
    edit.keep();
  };
  const preview = async () => {
    const pv = $("#pv");
    try {
      const r = await send("/api/skills/set/preview", { set: D });
      const list = (title, a) => (a.length ? `<b>${title} (${a.length})</b><ul>${a.slice(0, 30).map((x) => `<li>${esc(x)}</li>`).join("")}${a.length > 30 ? "<li>…</li>" : ""}</ul>` : "");
      pv.innerHTML = `<div class="tip ${r.lost.length ? "bad" : "good"}"><p style="margin-top:0">After saving: <b>${r.trees} trees, ${r.skills} skills</b>.</p>
        ${list("New skills", r.added)}${list("Renamed", r.renamed)}${list("Deleted skills", r.removed)}
        ${r.lost.length ? `<b>Sign-offs that would be deleted</b><ul>${r.lost.map((x) => `<li>${esc(x.skill)}: ${x.people.map(esc).join(", ")}</li>`).join("")}</ul>` : ""}
        <div class="row"><button id="really" class="primary">${r.lost.length ? "Save, and delete those sign-offs" : "Save"}</button><button id="nope">Not yet</button></div></div>`;
      $("#nope").onclick = () => { pv.innerHTML = ""; };
      $("#really").onclick = async () => {
        try { await send("/api/skills/set", { set: D, rev: DRAFT_REV }, "PUT"); DRAFT = null; await load(); toast("Trees saved"); edit(); } catch (e) { fail(e); }
      };
    } catch (e) {
      pv.innerHTML = `<div class="tip bad"><b>This cannot be saved yet:</b><ul>${(e.problems || [e.message]).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>`;
    }
    pv.scrollIntoView({ block: "nearest" });
  };
  $("#save").onclick = () => (dirty() ? preview() : toast("No changes to save"));
  $("#discard").onclick = () => { if (!dirty() || confirm("Throw away your changes?")) { DRAFT = null; edit(); } };
  $("#tofile").onclick = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify({ format: "gearbox-skill-trees", version: 1, ...D }, null, 2)], { type: "application/json" }));
    a.download = "skill2429_trees.json"; a.click();
  };
  const take = (doc, what) => {
    if (!doc || !Array.isArray(doc.trees)) return toast("That is not a skill-tree file");
    DRAFT = { name: doc.name || D.name, trees: doc.trees.map((t) => ({ icon: "", subtitle: "", requires: null, ...t,
      categories: (t.categories || []).map((c) => ({ requires: [], ...c, skills: (c.skills || []).map((k) => ({ summary: "", description: "", requires: [], ...k })) })) })) };
    for (const t of DRAFT.trees) { t.requires = t.requires || null; for (const c of t.categories) { c.requires = c.requires || []; for (const k of c.skills) k.requires = k.requires || []; } }
    edit(); toast(`${what} loaded into the editor: Save changes to use it`, 4000); $("#save").click();
  };
  $("#fromfile").onclick = () => $("#file").click();
  $("#file").onchange = async (e) => { const f = e.target.files[0]; if (!f) return; try { take(JSON.parse(await f.text()), f.name); } catch (err) { toast("Could not read that file: " + err.message, 4000); } };
  $("#starter").onclick = async () => { if (confirm("Put the starter trees into the editor? Nothing is saved until you press Save changes.")) try { take(await api("/api/skills/starter"), "Starter trees"); } catch (e) { fail(e); } };
}
addEventListener("beforeunload", (e) => { if (dirty()) { e.preventDefault(); e.returnValue = ""; } });

// ------------------------------------------------------------------------------------------------------------------ help
function help() {
  view().innerHTML = `<h1>Help</h1>
    <div class="panel"><h2 style="margin-top:0">How to use Skill2429 <span class="dim small">(2½ min)</span></h2>
      <video class="tutorial" controls playsinline preload="metadata" src="/guide/skill-tutorial.mp4">
        <track kind="captions" src="/guide/skill-tutorial.vtt" srclang="en" label="English" default></video>
      <p class="small dim">Opening it, reading a tree, what the marks mean, getting signed off, and seeing the team. Captions: the <b>CC</b> button in the player.</p></div>
    <div class="panel"><h2 style="margin-top:0">One-page guides</h2>
      <p><a href="/guide/skill-student-guide.pdf" target="_blank" rel="noopener">Student guide (PDF)</a></p>
      <p><a href="/guide/skill-mentor-guide.pdf" target="_blank" rel="noopener">Mentor and admin guide (PDF)</a></p></div>
    <div class="panel"><h2 style="margin-top:0">In short</h2>
      <p><b>Students:</b> finish <b>Safety</b> first. Open a tree, tap a box, read what a skill asks you to show, learn it, show a mentor, and tap <b>Ask for sign-off</b> so they see it waiting.
        Mentors sign off, and so do student leaders for the trees a mentor gives them (never their own).</p>
      <p style="margin-bottom:0"><b>Mentors:</b> sign off one skill on a student's tree, or a group at once on <b>Sign off</b>. Change the trees on
        <b>Edit trees</b>: renaming keeps sign-offs, deleting a skill deletes them.</p></div>`;
}

// ------------------------------------------------------------------------------------------------------------------ shell
function route() {
  const [page, a, b, c] = (location.hash.slice(1) || "overview").split("/").map(decodeURIComponent);
  $$("#nav a").forEach((x) => x.classList.toggle("on", x.getAttribute("href") === "#" + page));
  REDRAW = null; view().onchange = null;               // handlers a page put on the shared <main> end with that page
  const nw = canSign() ? waiting().length : 0, so = $('#nav a[href="#signoff"]');
  if (so) so.textContent = nw ? `Sign off (${nw})` : "Sign off";
  const chip = $("#who-chip"); chip.hidden = false; chip.textContent = ST.me.name + (ST.me.mentor ? " · mentor" : canSign() ? " · leader" : "");
  if ((page === "edit" && !ST.me.mentor) || (page === "signoff" && !canSign())) { location.hash = "#overview"; return; }
  ({ overview, tree: () => tree(a, b, c), signoff, edit, help }[page] || overview)();
}
async function boot() {
  const t = LS.get("theme", ""); if (t) document.documentElement.dataset.theme = t;
  try { await load(); } catch (e) {
    view().innerHTML = `<div class="panel"><h1>Skill2429</h1><p>${esc(e.message)}</p>
      <p>${e.status === 400 ? 'Open <a href="/#settings">Gear2429 → Settings</a>, type your name, and come back.' : 'Sign in on <a href="/">Gear2429</a> first, then come back.'}</p></div>`;
    return;
  }
  $("#who-chip").onclick = async () => {
    const name = prompt("Your name, as the team knows you (first name, last initial)", ST.me.name);
    if (name && name.trim()) try { await send("/api/skills/me", { name: name.trim() }, "PUT"); await load(); route(); } catch (e) { fail(e); }
  };
  addEventListener("hashchange", route);
  document.addEventListener("visibilitychange", async () => {          // coming back to the page: someone may have been signed off meanwhile
    const page = (location.hash.slice(1) || "overview").split("/")[0];
    if (document.visibilityState === "visible" && (page === "overview" || page === "tree")) try { await load(); route(); } catch (e) { /* offline: keep what is shown */ }
  });
  route();
}
boot();

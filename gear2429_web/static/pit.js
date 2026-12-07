// Pit2429: the competition pit's batteries, checklists and match monitor.  One page of the Gear2429 app (gear_web/pit.py is its server).
// Pages: #overview, #batteries, #battery/<id> (a battery's QR label opens this), #lists, #archives, #monitor, #settings, #labels.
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
const clock = (t) => t ? new Date(t * 1000).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) : "";
function dur(s) {                                       // 0:42, 12:05, 1:03:20
  s = Math.max(0, Math.floor(s)); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}` : `${m}:${String(x).padStart(2, "0")}`;
}

// ------------------------------------------------------------------------------------------------------------------ the data
let ST = null, MON = null, LOADED = 0;                 // the state, the monitor feed, when the state came (Date.now())
async function load() { ST = await api("/api/pit/state"); LOADED = Date.now(); document.body.classList.toggle("admin", ST.me.admin); }
async function loadMon() { if (ST && ST.settings.event) try { MON = await api("/api/pit/monitor"); } catch (e) { /* keep the last one */ } }
const stateName = (k) => (ST.states.find((x) => x.key === k) || {}).name || k;
const inState = (k) => ST.batteries.filter((b) => b.state === k);
// a battery's time in its state, now: the server's count plus the time since the page got it, while its timer runs
const secs = (b) => b.seconds + (b.running ? (Date.now() - LOADED) / 1000 : 0);
const timeTag = (b) => `<span class="t" data-b="${esc(b.id)}">${dur(secs(b))}</span>${b.running ? "" : ' <span class="paused small">paused</span>'}`;
setInterval(() => {                                     // the timers tick on every page without asking the server
  if (!ST) return;
  for (const el of $$("[data-b]")) { const b = ST.batteries.find((x) => x.id === el.dataset.b); if (b) el.textContent = dur(secs(b)); }
  for (const el of $$("[data-until]")) { const s = Number(el.dataset.until) - Date.now() / 1000; el.textContent = s > 0 ? dur(s) : "now"; }
}, 1000);
function checkedCount() { let d = 0, n = 0; for (const l of ST.lists) for (const it of l.items) { n++; if (it.checked_by) d++; } return [d, n]; }
const openIssues = () => ST.lists.flatMap((l) => l.items.flatMap((it) => it.issues.filter((i) => !i.resolved_at).map((i) => ({ ...i, item: it.text, list: l.name }))));

// ------------------------------------------------------------------------------------------------------------------ overview
function overview() {
  const robot = inState("robot")[0], next = inState("next")[0], [d, n] = checkedCount(), iss = openIssues(), nx = MON && MON.next;
  view().innerHTML = `<h1>Pit</h1>
    <div class="ptiles">
      <a class="ptile" href="#batteries"><span class="k">In robot</span><span class="v mono">${robot ? esc(robot.id) : "&mdash;"}</span><span class="s">${robot ? timeTag(robot) : "no battery in the robot"}</span></a>
      <a class="ptile" href="#batteries"><span class="k">Next up</span><span class="v mono">${next ? esc(next.id) : "&mdash;"}</span><span class="s">${next ? timeTag(next) : inState("charged").length + " charged"}</span></a>
      <a class="ptile" href="#lists"><span class="k">Checklists</span><span class="v">${d} / ${n}</span><span class="s">items checked</span></a>
      <a class="ptile" href="#lists"><span class="k">Open issues</span><span class="v" style="color:${iss.length ? "var(--red)" : "inherit"}">${iss.length}</span><span class="s">${iss.length ? esc(iss[0].text) : "nothing reported"}</span></a>
      <a class="ptile ${nx ? nx.color : ""}" href="#monitor"><span class="k">Next match</span><span class="v">${nx ? esc(nx.label) : "&mdash;"}</span>
        <span class="s">${nx ? esc(nx.status || (nx.away != null ? nx.away + " matches away" : nx.start_at ? "about " + clock(nx.start_at) : "")) : ST.settings.event ? "no match ahead" : "set the event in Settings"}</span></a>
    </div>
    ${ST.last_archive ? `<p class="dim small">Last archive: <b>${esc(ST.last_archive.label)}</b> by ${esc(ST.last_archive.by_name)}, ${when(ST.last_archive.at)}.</p>` : ""}`;
}

// ------------------------------------------------------------------------------------------------------------------ batteries
const ORDER = ["robot", "next", "charged", "charging", "used"];
function bcard(b, compact) {
  const acts = ORDER.filter((k) => k !== b.state).map((k) => `<button data-move="${esc(b.id)}" data-to="${k}">${esc(stateName(k))}</button>`).join("");
  return `<div class="bcard st-${b.state}"><a class="id" href="#battery/${encodeURIComponent(b.id)}">${esc(b.id)}</a>
    <div>${compact ? "" : esc(stateName(b.state)) + " · "}${timeTag(b)}</div>
    ${b.note ? `<div class="note">${esc(b.note)}</div>` : ""}<div class="acts">${acts}</div></div>`;
}
async function move(id, to) {
  try { const r = await send(`/api/pit/batteries/${encodeURIComponent(id)}/state`, { state: to }); await load(); route();
    toast(r.moved.length > 1 ? `${id}: ${stateName(to)}; ${r.moved.slice(1).join(", ")} moved on` : `${id}: ${stateName(to)}`); } catch (e) { fail(e); }
}
function wireMoves() { $$("[data-move]").forEach((b) => b.onclick = () => move(b.dataset.move, b.dataset.to)); }
function batteries() {
  view().innerHTML = `<h1>Batteries <span class="dim small">${ST.batteries.length} batteries</span>
      <button id="pause" class="${ST.paused ? "primary" : ""}">${ST.paused ? "Unpause all timers" : "Pause all timers"}</button></h1>
    ${ST.paused ? '<div class="tip">The timers are paused (overnight, or while the chargers have no power). <b>Unpause all</b> when charging starts again.</div>' : ""}
    ${ST.batteries.length ? `<div class="bcols">${ORDER.map((k) => `<div class="bcol"><h2>${esc(stateName(k))} <span class="dim">${inState(k).length}</span></h2>
        ${inState(k).sort((a, b) => secs(b) - secs(a)).map((b) => bcard(b, true)).join("") || '<p class="dim small">none</p>'}</div>`).join("")}</div>`
      : `<div class="panel"><p>No batteries yet.</p><p class="dim">${ST.me.admin ? 'Add them in <a href="#settings">Settings</a>, with the same names as the robot dashboard\'s battery picker (2026-A ...).' : "An admin adds them in Settings."}</p></div>`}
    <p class="dim small">Putting a battery <b>In robot</b> moves the one that was there to <b>Used</b>; putting one <b>Next up</b> moves the one before back to <b>Charged</b>.
      Each battery's QR label (<a href="#labels">print them</a>) opens it on any phone.</p>`;
  $("#pause").onclick = async () => { try { await send("/api/pit/timers", { paused: !ST.paused }); await load(); route(); } catch (e) { fail(e); } };
  wireMoves();
}
async function battery(id) {
  let b; try { b = await api(`/api/pit/batteries/${encodeURIComponent(id)}`); } catch (e) { view().innerHTML = `<div class="panel"><h1>No battery ${esc(id)}</h1><p><a href="#batteries">All batteries</a></p></div>`; return; }
  const live = ST.batteries.find((x) => x.id === b.id) || b;
  view().innerHTML = `<p><a href="#batteries">&larr; All batteries</a></p>
    <h1><span class="mono">${esc(b.id)}</span> <span class="dim small">${esc(stateName(b.state))} for ${timeTag(live)}</span></h1>
    <div class="bigstates">${ORDER.map((k) => `<button data-move="${esc(b.id)}" data-to="${k}" class="${k === b.state ? "on primary" : ""}">${esc(stateName(k))}</button>`).join("")}</div>
    <div class="panel"><div class="field"><label for="bnote">Note (shown on its card: "low voltage", "cracked case" ...)</label>
      <div class="row"><input id="bnote" type="text" maxlength="120" value="${esc(b.note)}" class="grow"><button id="savenote">Save</button></div></div>
      <p class="dim small">Into the robot ${b.cycles} time${b.cycles === 1 ? "" : "s"}.</p></div>
    <h2>Recent changes</h2><div class="panel">${b.log.map((l) => `<div>${esc(stateName(l.state))} <span class="dim small">· ${esc(l.by_name)} · ${when(l.at)}</span></div>`).join("") || '<p class="dim">nothing yet</p>'}</div>`;
  $$("[data-move]").forEach((x) => x.onclick = async () => { await move(x.dataset.move, x.dataset.to); });
  $("#savenote").onclick = async () => { try { await send(`/api/pit/batteries/${encodeURIComponent(b.id)}/note`, { note: $("#bnote").value }, "PUT"); await load(); toast("Saved"); } catch (e) { fail(e); } };
}

// ------------------------------------------------------------------------------------------------------------------ checklists
function lists() {
  const [d, n] = checkedCount(), label = (MON && MON.next && MON.next.label) || "";
  view().innerHTML = `<h1>Checklists <span class="dim small">${d} of ${n} checked</span></h1>
    <div class="panel"><b>Archive and reset</b> <span class="dim small">after each match: saves every list and issue, then unchecks everything (open issues stay open)</span>
      <div class="row" style="margin-top:6px;flex-wrap:wrap;gap:6px"><input id="alabel" type="text" maxlength="60" placeholder="Qualification 12" value="${esc(label)}">
        <select id="akind"><option value="match">Match</option><option value="practice">Practice</option><option value="other">Other</option></select>
        <button id="archive" class="primary">Archive and reset</button></div></div>
    ${ST.lists.map((l) => {
      const ld = l.items.filter((it) => it.checked_by).length;
      return `<div class="panel clist"><h2>${esc(l.name)} <span class="dim small">${ld}/${l.items.length}</span>
          <span class="grow"></span><button class="mini" data-lreset="${l.id}">Uncheck all</button><button class="mini" data-lren="${l.id}">Rename</button><button class="mini danger" data-ldel="${l.id}">Delete</button></h2>
        <div class="progress"><i style="width:${l.items.length ? (100 * ld) / l.items.length : 0}%"></i></div>
        ${l.items.map((it) => `<div class="citem ${it.checked_by ? "done" : ""}"><input type="checkbox" data-check="${it.id}" ${it.checked_by ? "checked" : ""} aria-label="${esc(it.text)}">
          <div class="ct"><div>${esc(it.text)}</div>${it.checked_by ? `<div class="by">${esc(it.checked_by)} · ${clock(it.checked_at)}</div>` : ""}
            ${it.issues.map((i) => `<div class="issue ${i.resolved_at ? "res" : ""}"><span class="grow">&#9888; ${esc(i.text)} <span class="dim small">${esc(i.by_name)}, ${when(i.at)}</span></span>
              <button class="mini" data-res="${i.id}" data-reopen="${i.resolved_at ? 1 : 0}">${i.resolved_at ? "Reopen" : "Mark resolved"}</button></div>`).join("")}</div>
          <button class="mini" data-issue="${it.id}" title="Report a problem with this">Issue</button><button class="mini" data-iedit="${it.id}" title="Change or delete">&#8943;</button></div>`).join("")}
        <div class="row" style="margin-top:8px"><input type="text" maxlength="160" placeholder="Add an item" data-addto="${l.id}" class="grow"><button data-add="${l.id}">Add</button></div></div>`;
    }).join("")}
    <div class="row"><input id="newlist" type="text" maxlength="60" placeholder="New list's name"><button id="addlist">Add a list</button></div>`;
  const redo = async () => { await load(); lists(); };
  const act = (fn) => async (...a) => { try { await fn(...a); await redo(); } catch (e) { fail(e); } };
  $("#archive").onclick = act(async () => {
    const lbl = $("#alabel").value.trim(); if (!lbl) throw new Error("Name it first: Qualification 12, Practice 3 ...");
    if (!confirm(`Archive the checklists as "${lbl}" and uncheck everything?`)) return;
    await send("/api/pit/archives", { label: lbl, kind: $("#akind").value }); toast("Archived and reset");
  });
  $$("[data-check]").forEach((c) => c.onchange = act(() => send(`/api/pit/items/${c.dataset.check}`, { checked: c.checked }, "PATCH")));
  $$("[data-issue]").forEach((b) => b.onclick = act(async () => { const t = prompt("What is wrong?"); if (t && t.trim()) await send(`/api/pit/items/${b.dataset.issue}/issues`, { text: t }); }));
  $$("[data-res]").forEach((b) => b.onclick = act(() => send(`/api/pit/issues/${b.dataset.res}/resolve`, { reopen: b.dataset.reopen === "1" })));
  $$("[data-iedit]").forEach((b) => b.onclick = act(async () => {
    const it = ST.lists.flatMap((l) => l.items).find((x) => String(x.id) === b.dataset.iedit);
    const t = prompt("Change the item (empty it to delete it)", it.text); if (t === null) return;
    if (t.trim()) await send(`/api/pit/items/${it.id}`, { text: t }, "PATCH");
    else if (confirm("Delete this item and its issues?")) await api(`/api/pit/items/${it.id}`, { method: "DELETE" });
  }));
  const add = (lid) => act(async () => { const inp = $(`[data-addto="${lid}"]`); if (inp.value.trim()) await send(`/api/pit/lists/${lid}/items`, { text: inp.value }); });
  $$("[data-add]").forEach((b) => b.onclick = add(b.dataset.add));
  $$("[data-addto]").forEach((i) => i.onkeydown = (e) => { if (e.key === "Enter") add(i.dataset.addto)(); });
  $$("[data-lreset]").forEach((b) => b.onclick = act(async () => { if (confirm("Uncheck this whole list? (Nothing is archived.)")) await send(`/api/pit/lists/${b.dataset.lreset}/reset`); }));
  $$("[data-lren]").forEach((b) => b.onclick = act(async () => { const l = ST.lists.find((x) => String(x.id) === b.dataset.lren); const t = prompt("The list's name", l.name); if (t && t.trim()) await send(`/api/pit/lists/${l.id}`, { name: t }, "PUT"); }));
  $$("[data-ldel]").forEach((b) => b.onclick = act(async () => { if (confirm("Delete this list, its items and their issues? Archives keep what they saved.")) await api(`/api/pit/lists/${b.dataset.ldel}`, { method: "DELETE" }); }));
  $("#addlist").onclick = act(async () => { const t = $("#newlist").value.trim(); if (t) await send("/api/pit/lists", { name: t }); });
}

// ------------------------------------------------------------------------------------------------------------------ archives
async function archives() {
  const r = await api("/api/pit/archives");
  view().innerHTML = `<h1>Archives <span class="dim small">a snapshot of the checklists after each match</span></h1>
    ${r.archives.map((a) => `<details class="panel" data-aid="${a.id}"><summary><b>${esc(a.label)}</b> <span class="dim small">${esc(a.kind)}${a.event ? " · " + esc(a.event) : ""} · ${esc(a.by_name)} · ${when(a.at)}</span>
        <span class="small">· ${a.checked}/${a.items} checked${a.issues.new ? ` · <b style="color:var(--red)">${a.issues.new} new issue${a.issues.new > 1 ? "s" : ""}</b>` : ""}${a.issues.open ? ` · ${a.issues.open} still open` : ""}${a.issues.resolved ? ` · ${a.issues.resolved} resolved` : ""}</span></summary><div class="body dim">Loading&hellip;</div></details>`).join("")
      || '<div class="panel dim">No archives yet. Checklists &rarr; <b>Archive and reset</b> after a match makes one.</div>'}`;
  $$("details[data-aid]").forEach((d) => d.addEventListener("toggle", async () => {
    if (!d.open || d.dataset.done) return; d.dataset.done = "1";
    try {
      const a = await api(`/api/pit/archives/${d.dataset.aid}`), s = a.snapshot;
      $(".body", d).className = "body";
      $(".body", d).innerHTML = s.lists.map((l) => `<h2>${esc(l.name)}</h2>${l.items.map((it) => `<div>${it.checked_by ? "&#9745;" : "&#9744;"} ${esc(it.text)} <span class="dim small">${it.checked_by ? esc(it.checked_by) + " · " + clock(it.checked_at) : ""}</span></div>`).join("")}`).join("")
        + (s.issues.length ? `<h2>Issues</h2>${s.issues.map((i) => `<div>[${esc(i.status)}] ${esc(i.list)} &rsaquo; ${esc(i.item)}: <b>${esc(i.text)}</b> <span class="dim small">${esc(i.by)}${i.resolved_by ? ", resolved by " + esc(i.resolved_by) : ""}</span></div>`).join("")}` : "")
        + (s.batteries && s.batteries.length ? `<h2>Batteries</h2><div class="small">${s.batteries.map((b) => `${esc(b.id)}: ${esc(stateName(b.state))}`).join(" · ")}</div>` : "");
    } catch (e) { fail(e); }
  }));
}

// ------------------------------------------------------------------------------------------------------------------ monitor
function monitor() {
  document.body.classList.add("mon");
  const m = MON, nx = m && m.next, robot = inState("robot")[0], next = inState("next")[0], iss = openIssues();
  let status = "", cls = "";
  if (nx) {
    const st = (nx.status || "").toLowerCase();
    if (st === "on field" || st === "on deck" || st === "now queuing") { status = nx.status; cls = "now"; }
    else if (nx.queue_at) { status = `<span data-until="${nx.queue_at}">${dur(nx.queue_at - Date.now() / 1000)}</span><div class="small">until queuing (${clock(nx.queue_at)})</div>`; cls = nx.queue_at - Date.now() / 1000 < 600 ? "soon" : "ok"; }
    else if (nx.away != null) { status = `${nx.away}<div class="small">match${nx.away === 1 ? "" : "es"} away</div>`; cls = nx.away <= 3 ? "soon" : "ok"; }
    else if (nx.start_at) { status = `<span style="font-size:32px">${clock(nx.start_at)}</span><div class="small">scheduled</div>`; cls = "ok"; }
    if (nx.away != null && nx.queue_at && cls !== "now") status += `<div class="small">${nx.away} match${nx.away === 1 ? "" : "es"} away</div>`;
    if (nx.status && cls !== "now") status += `<div class="small">${esc(nx.status)}</div>`;
  }
  const team = String(ST.settings.team), teamSpan = (t) => `<span class="${t === team ? "us" : ""}">${esc(t)}</span>`;
  view().innerHTML = `<div class="row" style="justify-content:space-between;margin-bottom:8px"><h1 style="margin:0">${m && m.event ? esc(m.event) : "Pit monitor"}
        ${m && m.rank ? `<span class="dim">Rank ${m.rank}${m.of ? " of " + m.of : ""} · ${esc(m.record)}</span>` : ""}</h1>
      <div class="row"><span class="dim small">${m && m.queue && m.queue.now_queuing ? "Now queuing: <b>" + esc(m.queue.now_queuing) + "</b>" : ""}</span>
        <button id="fs">Full screen</button></div></div>
    ${m && m.queue ? '<p class="dim small" style="margin:-4px 0 8px">Queue data: <a href="https://frc.nexus" target="_blank" rel="noopener">frc.nexus</a></p>' : ""}
    ${!ST.settings.event ? '<div class="tip">Set the event (its The Blue Alliance key, like 2026cala) in <a href="#settings">Settings</a> to see our matches here.</div>' : ""}
    ${m && m.errors && m.errors.length ? `<div class="tip bad">Could not reach ${esc(m.errors.join("; "))}. Showing what was last known.</div>` : ""}
    <div class="mgrid">
      <div>
        ${nx ? `<div class="row" style="align-items:stretch;gap:14px"><div class="nextbox ${nx.color} grow"><div class="sub">Our next match · ${nx.color === "red" ? "Red" : "Blue"} alliance</div>
            <div class="lbl">${esc(nx.label)}</div>
            <div class="alli"><div class="b">${nx.blue.map(teamSpan).join("")}</div><div class="r">${nx.red.map(teamSpan).join("")}</div></div></div>
          <div class="statusbox ${cls}" style="min-width:230px"><div class="big">${status || "&mdash;"}</div></div></div>`
        : `<div class="panel"><h2 style="margin:0">${m && m.matches && m.matches.length ? "No more matches scheduled for us" : "No matches yet"}</h2></div>`}
        <div class="panel" style="margin-top:14px"><h2 style="margin-top:0">Our matches</h2>
          ${m && m.matches && m.matches.length ? `<table class="mt"><tr><th>Match</th><th></th><th>Blue</th><th>Red</th><th>Score (us&ndash;them)</th></tr>
            ${m.matches.map((x) => `<tr class="${nx && nx.label === x.label ? "next" : ""}"><td>${esc(x.label)}</td>
              <td><span class="flag" style="background:${x.color === "red" ? "#e5484d" : "#3e7bfa"};color:#fff">${x.color}</span></td>
              <td class="mono">${x.blue.map(teamSpan).join(" ")}</td><td class="mono">${x.red.map(teamSpan).join(" ")}</td>
              <td>${x.result ? `<span class="wlt ${x.result.wlt}">${x.result.wlt}</span> ${x.result[x.color]}&ndash;${x.result[x.color === "red" ? "blue" : "red"]}` : x.time ? `<span class="dim">${clock(x.time)}</span>` : ""}</td></tr>`).join("")}</table>`
            : `<p class="dim">${ST.settings.tba ? "The Blue Alliance has no matches for us at this event yet." : "Needs TBA_AUTH_KEY on the server."}</p>`}</div>
      </div>
      <div>
        <div class="mbat">${[["In robot", robot], ["Next up", next]].map(([k, b]) => `<div><div class="dim small">${k}</div>${b ? bcard(b, true) : '<div class="bcard dim">none</div>'}</div>`).join("")}</div>
        <div class="dim small" style="margin:4px 0 12px">${inState("charged").length} charged · ${inState("charging").length} charging · ${inState("used").length} used${ST.paused ? ' · <span class="paused">timers paused</span>' : ""}</div>
        <div class="panel"><h2 style="margin-top:0">Checklists</h2>${ST.lists.map((l) => { const ld = l.items.filter((it) => it.checked_by).length;
          return `<div style="margin-bottom:8px"><div class="row"><span class="grow">${esc(l.name)}</span><b>${ld}/${l.items.length}</b></div><div class="progress"><i style="width:${l.items.length ? (100 * ld) / l.items.length : 0}%"></i></div></div>`; }).join("")}</div>
        <div class="panel"><h2 style="margin-top:0">Open issues <span class="dim">${iss.length}</span></h2>${iss.map((i) => `<div class="small">&#9888; <b>${esc(i.text)}</b> <span class="dim">${esc(i.list)} &rsaquo; ${esc(i.item)}</span></div>`).join("") || '<p class="dim">none</p>'}</div>
      </div>
    </div>`;
  wireMoves();
  $("#fs").onclick = () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()).catch(() => {});
}

// ------------------------------------------------------------------------------------------------------------------ settings, labels
function settings() {
  const s = ST.settings;
  view().innerHTML = `<h1>Settings</h1>
    <div class="panel"><h2 style="margin-top:0">The event</h2>
      <div class="form"><div class="field"><label for="ev">The Blue Alliance event key (our matches, results and rank)</label><input id="ev" type="text" maxlength="24" placeholder="2026cala" value="${esc(s.event)}"></div>
        <div class="field"><label for="nev">Nexus event key (the live queue). Empty: the same as above</label><input id="nev" type="text" maxlength="24" placeholder="2026cala" value="${esc(s.nexus_event)}"></div></div>
      <p><button id="saveev" class="primary">Save</button></p>
      <p class="dim small">The Blue Alliance: ${s.tba ? "connected" : "<b>not set up</b> (TBA_AUTH_KEY in the server's .env)"}. Nexus: ${s.nexus ? "connected" : "<b>not set up</b> (NEXUS_API_KEY in the server's .env)"}.
        Without Nexus the monitor shows the schedule's times, not the live queue.</p></div>
    <div class="panel"><h2 style="margin-top:0">Batteries</h2>
      ${ST.batteries.map((b) => `<div class="row"><span class="mono grow">${esc(b.id)}</span><span class="dim small">${esc(stateName(b.state))}</span>
        <button class="admin-only danger" data-rm="${esc(b.id)}">Remove</button></div>`).join("") || '<p class="dim">none yet</p>'}
      <div class="row admin-only" style="margin-top:8px"><input id="bid" type="text" maxlength="24" placeholder="2026-A"><button id="addb">Add a battery</button>
        <button id="addset" title="2026-A to 2026-I, the dashboard's and Scope2429's default names">Add 2026-A &hellip; I</button></div>
      <p class="dim small">Use the same names as the battery picker on the robot dashboard, so Scope2429's battery report and this page talk about the same battery.
        ${ST.me.admin ? "" : "An admin adds and removes batteries."} <a href="#labels">Print QR labels</a>.</p></div>`;
  $("#saveev").onclick = async () => { try { await send("/api/pit/settings", { event: $("#ev").value, nexus_event: $("#nev").value }, "PUT"); await load(); MON = null; await loadMon(); toast("Saved"); settings(); } catch (e) { fail(e); } };
  const add = async (ids) => { for (const id of ids) { try { await send("/api/pit/batteries", { id }); } catch (e) { if (e.status !== 409) { fail(e); break; } } } await load(); settings(); };
  if ($("#addb")) $("#addb").onclick = () => { const v = $("#bid").value.trim(); if (v) add([v]); };
  if ($("#addset")) $("#addset").onclick = () => add([..."ABCDEFGHI"].map((c) => "2026-" + c));
  $$("[data-rm]").forEach((b) => b.onclick = async () => { if (!confirm(`Remove battery ${b.dataset.rm}? Its history is kept.`)) return;
    try { await api(`/api/pit/batteries/${encodeURIComponent(b.dataset.rm)}`, { method: "DELETE" }); await load(); settings(); } catch (e) { fail(e); } });
}
function labels() {
  const host = location.host;
  view().innerHTML = `<div class="noprint"><h1>Battery labels <button onclick="print()">Print</button></h1>
      <p class="dim">A phone camera on a label opens that battery here, to move it to the charger, the robot ...</p></div>
    <div class="labels">${ST.batteries.map((b) => `<div class="label"><img src="/qr/battery/${encodeURIComponent(b.id)}.svg" alt="">
      <div class="lt"><div class="lbrand"><img src="/static/blockhead-96.png" alt=""><span>Pit<b>2429</b></span></div><div class="lcode">${esc(b.id)}</div>
        <div class="lname">Battery</div><div class="lurl">${esc(host)}</div></div></div>`).join("") || '<p class="dim">No batteries yet: add them in Settings.</p>'}</div>`;
}

// ------------------------------------------------------------------------------------------------------------------ routing
function route() {
  const [page, ...rest] = (location.hash.slice(1) || "overview").split("/");
  document.body.classList.remove("mon");
  $$("#nav a").forEach((a) => a.classList.toggle("on", a.getAttribute("href") === "#" + (page === "battery" ? "batteries" : page === "labels" ? "settings" : page)));
  const chip = $("#who-chip"); chip.hidden = false; chip.textContent = ST.me.name + (ST.me.admin ? " · admin" : "");
  ({ overview, batteries, battery: () => battery(decodeURIComponent(rest.join("/"))), lists, archives, monitor, settings, labels }[page] || overview)();
}
async function refresh() {                              // what others did meanwhile; never while someone is typing
  if (document.visibilityState !== "visible" || (document.activeElement && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName))) return;
  const page = (location.hash.slice(1) || "overview").split("/")[0];
  if (!["overview", "batteries", "lists", "monitor"].includes(page)) return;
  try { await load(); if (page === "overview" || page === "monitor") await loadMon(); route(); } catch (e) { /* offline: keep what is shown */ }
}
async function boot() {
  const t = LS.get("theme", ""); if (t) document.documentElement.dataset.theme = t;
  try { await load(); } catch (e) {
    view().innerHTML = `<div class="panel"><h1>Pit2429</h1><p>${esc(e.message)}</p>
      <p>${e.status === 400 ? 'Open <a href="/#settings">Gear2429 → Settings</a>, type your name, and come back.' : 'Sign in on <a href="/">Gear2429</a> first, then come back.'}</p></div>`;
    return;
  }
  await loadMon();
  addEventListener("hashchange", route);
  document.addEventListener("visibilitychange", refresh);
  setInterval(refresh, 20000);
  route();
}
boot();

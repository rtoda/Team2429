"use strict";
// Gear2429: one page, hash-routed.  #home, #items[/q], #item/<id>, #newitem, #bins, #bin/<code>, #bincheck/<code>, #crate/<code>,
// #wish, #orders[/status], #order/<id>, #request[/<item>], #docs, #check, #robots, #robot/<id>, #pit, #labels[/bin/<code>], #settings.
// A bin's QR label opens /x/<uid> (its permanent id), which the server turns into #bin/<current code>.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const LS = {
  get(k, d) { try { const v = localStorage.getItem("g2429." + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem("g2429." + k, JSON.stringify(v)); } catch (e) { /* private mode: not kept */ } },
};
const money = (x) => (x == null ? "–" : "$" + Number(x).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const when = (t) => (t ? new Date(t * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "");
const day = (t) => (t ? new Date(t * 1000).toLocaleDateString([], { month: "short", day: "numeric" }) : "");
const short = (t) => { if (!t) return ""; const d = new Date(t * 1000), now = new Date();
  return d.toDateString() === now.toDateString() ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : d.toLocaleDateString([], { month: "short", day: "numeric" }); };
const ago = (t) => { if (!t) return "never"; const d = Math.floor((Date.now() / 1000 - t) / 86400); return d < 1 ? "today" : d === 1 ? "yesterday" : `${d} days ago`; };
const today = () => new Date().toISOString().slice(0, 10);
const view = () => $("#view");
const QUICK_LOG = {};   // per bin: what was quick-added during this visit, newest first (with undo)
let CFG = { reasons: {}, order_flow: [], trip_flow: [], levels: {}, doc_kinds: [] }, CATS = [], LEVEL = "", EMAIL = "";
// The name on every change: the one typed in Settings, or (signed in by club e-mail) the part of the address before the @.
let LISTNAME = "", AUTONAME = false;                                    // signed in by e-mail: the team list's name for you (the same on every team site)
const myName = () => LISTNAME || LS.get("name", "") || EMAIL.split("@")[0];
const VENDORS = ["WCP", "REV Robotics", "AndyMark", "CTR Electronics", "VEX Robotics", "VEXpro", "ThriftyBot", "goBILDA", "Swyft Robotics", "McMaster-Carr",
  "DigiKey", "Amazon", "Home Depot", "Harbor Freight", "Grainger"];
// A part number opens the part on its vendor's site: the stored product page, else the vendor's own search for that number
// (a part typed in by hand).  Only http(s) addresses are ever linked.
const VENDOR_SEARCH = [
  [/^wcp\b|west coast/i, "https://wcproducts.com/search?q="], [/^rev\b/i, "https://www.revrobotics.com/search.php?search_query="],
  [/andymark|^am\b/i, "https://www.andymark.com/search?q="], [/thrifty|^ttb\b/i, "https://www.thethriftybot.com/search?q="],
  [/gobilda/i, "https://www.gobilda.com/search.php?search_query="], [/^ctr|ctre|cross the road/i, "https://store.ctr-electronics.com/search?q="],
  [/mcmaster/i, "https://www.mcmaster.com/"], [/^vex|vexpro/i, "https://www.vexrobotics.com/catalogsearch/result/?q="]];
function partUrl(x) {
  if (x && /^https?:\/\//i.test(x.url || "")) return x.url;
  if (!x || !x.sku) return "";
  const hit = VENDOR_SEARCH.find(([re]) => re.test(x.vendor || "") || re.test(x.sku));
  return hit ? hit[1] + encodeURIComponent(x.sku) : "";
}
function skuLink(x) {
  if (!x || !x.sku) return "";
  const u = partUrl(x);
  return u ? `<a class="skulink" href="${esc(u)}" target="_blank" rel="noopener" title="Open on ${esc(x.vendor || "the vendor")}'s site">${esc(x.sku)}&#8599;</a>` : esc(x.sku);
}
const STATUS_TONE = { requested: "", approved: "good", ordered: "good", shipped: "good", received: "good", cancelled: "bad", wish: "", dropped: "bad" };
const LV = { 2: "plenty", 1: "low", 0: "out" };

async function api(path, opts = {}) {
  const headers = { "X-Gear-Code": LS.get("code", ""), "X-Gear-Who": encodeURIComponent(LS.get("name", "")), ...(opts.headers || {}) };
  if (!(opts.body instanceof FormData)) headers["Content-Type"] = "application/json";
  const r = await fetch(path, { ...opts, headers });
  const ct = r.headers.get("content-type") || "";
  const body = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) { const e = new Error((body && body.detail) || `HTTP ${r.status}`); e.status = r.status; e.body = body; throw e; }
  return body;
}
const post = (path, body, method = "POST") => api(path, { method, body: JSON.stringify(body || {}) });
function toast(msg, ms = 2400) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.appendChild(t);
  setTimeout(() => t.remove(), ms);
}
function fail(e) { toast(e.message || String(e), 4500); }
function catSel(selected, name = "category_id", kind = "", blank = "(no category)") {
  const cs = kind ? CATS.filter((c) => c.kind === kind) : CATS;
  return `<select name="${name}"><option value="">${blank}</option>${cs.map((c) =>
    `<option value="${c.id}" ${c.id === selected ? "selected" : ""}>${"   ".repeat(c.depth)}${esc(c.name)}</option>`).join("")}</select>`;
}
const catById = (id) => CATS.find((c) => c.id === id);
const fieldsText = (i) => [i.profile, i.teeth ? i.teeth + "T" : "", i.width, i.bore, i.material].filter(Boolean).join(" · ");
const swatch = (color) => `<span class="swatch" style="background:${esc(color || "#888")}"></span>`;
const statusFlag = (s) => `<span class="flag ${STATUS_TONE[s] || ""}">${esc(s)}</span>`;
const kindPill = (k) => (k === "tool" ? `<span class="pill tool">tool</span>` : "");
const stockText = (i) => (i.track === "level" ? `<span class="flag ${i.total >= 2 ? "good" : i.total === 1 ? "" : "bad"}">${LV[Math.min(2, i.total)]}</span>` : `<b>${i.total}</b>`);
function formData(form) {
  const o = {};
  for (const el of form.elements) {
    if (!el.name || el.type === "file") continue;
    o[el.name] = el.type === "checkbox" ? el.checked : el.value;
  }
  return o;
}
async function download(path, filename) {
  try {
    const r = await fetch(path, { headers: { "X-Gear-Code": LS.get("code", "") } });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = filename; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  } catch (e) { fail(e); }
}
const binList = (bins) => `<datalist id="binlist">${bins.map((b) => `<option value="${esc(b.code)}">${esc(b.name)}</option>`).join("")}</datalist>`;
const vendorList = () => `<datalist id="vendors">${VENDORS.map((v) => `<option value="${esc(v)}">`).join("")}</datalist>`;

// A search box that suggests catalog entries as you type; onPick(item) when one is chosen.
function picker(input, onPick, extra = "") {
  const box = document.createElement("div"); box.className = "suggest"; box.hidden = true; input.after(box);
  let t = null;
  input.addEventListener("input", () => {
    clearTimeout(t);
    t = setTimeout(async () => {
      const q = input.value.trim();
      if (q.length < 2) { box.hidden = true; return; }
      const items = (await api(`/api/items?q=${encodeURIComponent(q)}${extra}&limit=12`)).items;
      box.innerHTML = items.map((i) => `<div data-id="${i.id}">${swatch(i.color)}<b>${esc(i.name)}</b> ${kindPill(i.kind)} <span class="dim small">${esc(i.sku)}
        ${esc(i.vendor)} · ${i.track === "level" ? LV[Math.min(2, i.total)] : i.total + " in stock"}${i.bins.length ? " (" + esc(i.bins.join(", ")) + ")" : ""}</span></div>`).join("")
        || `<div class="dim">nothing in the catalog matches</div>`;
      box.hidden = false;
      $$("div[data-id]", box).forEach((d) => d.onclick = () => { box.hidden = true; onPick(items.find((i) => i.id === +d.dataset.id)); });
    }, 200);
  });
  return box;
}
// What is already in stock, on order or wished for that looks like this (the duplicate guard), as a warning box.
function similarBox(sim) {
  const rows = [...sim.items.map((x) => `<div><b><a href="#item/${x.id}">${esc(x.name)}</a></b> <span class="dim small">${esc(x.vendor)} ${skuLink(x)} · ${esc(x.why)}</span><br>
      <span class="small">${x.track === "level" ? esc(x.level) : x.total + " in stock"}${x.bins.length ? " (" + esc(x.bins.join(", ")) + ")" : ""}${x.on_order ? ` · <b>${x.on_order} on order</b>` : ""}
      ${x.orders.map((o) => ` · <a href="#order/${o.id}">#${o.id}</a> ${esc(o.status)} by ${esc(o.requested_by || "?")} ${day(o.created)}`).join("")}</span></div>`),
    ...sim.lines.map((l) => `<div><b>${esc(l.description)}</b> <span class="dim small">${esc(l.sku)}</span><br><span class="small">${l.qty} on
      <a href="#order/${l.order_id}">order #${l.order_id}</a> (${esc(l.status)}, ${esc(l.vendor)}) by ${esc(l.requested_by || "?")} ${day(l.created)}</span></div>`),
    ...(sim.wishes || []).map((w) => `<div><b>${esc(w.description)}</b> <span class="dim small">${esc(w.sku)}</span><br><span class="small">on the
      <a href="#wish">wish list</a>: ${w.qty} for ${esc(w.purpose || "?")}, needed by ${esc(w.needed_by || w.who)}</span></div>`)];
  return rows.length ? `<div class="tip"><b>Already have or asked for something like this:</b>${rows.join("")}</div>` : "";
}
function levelButtons(cur, attrs) {
  return `<span class="lvl">${[2, 1, 0].map((v) => `<button type="button" class="l${v} ${cur === v ? "on" : ""}" data-lv="${v}" ${attrs}>${LV[v]}</button>`).join("")}</span>`;
}

// ------------------------------------------------------------------------------------------------------------------ home
async function home() {
  const s = await api("/api/summary");
  const b = s.budget, pct = b.amount ? Math.min(100, ((b.spent + b.approved) / b.amount) * 100) : 0;
  const t = s.trip;
  view().innerHTML = `
    <h1>Hello, ${esc(myName())}</h1>
    ${LS.get("seenHelp", false) ? "" : `<div class="tip">New here? <a href="#help" onclick="LS.set('seenHelp', true)">Watch the 3-minute video</a>
      first. <a href="#home" onclick="LS.set('seenHelp', true); home(); return false;" class="dim small">hide</a></div>`}
    <div class="row" style="margin-bottom:12px">
      <input id="q" type="search" class="grow" placeholder="Find a part or tool…" enterkeyhint="search">
      <a href="#wish"><button class="primary">Add to the wish list</button></a></div>
    ${t ? `<div class="tip"><b>${esc(t.name)}</b>: ${esc(t.status)} · ${t.bins.filter((x) => x.packed_at).length}/${t.bins.length} bins packed
      ${t.items.length ? ` · ${t.items.filter((x) => x.packed_at).length}/${t.items.length} tools and parts` : ""} · <a href="#pit">open the pit list</a></div>` : ""}
    ${s.order_now.length ? `<div class="tip bad"><b>Order now</b> (lead time): ${s.order_now.map((w) => `${esc(w.description)} <span class="dim">(by ${esc(w.order_by)})</span>`).join(", ")}
      · <a href="#wish">wish list</a></div>` : ""}
    <div class="tiles">
      <a class="tile" href="#items"><b>${s.items}</b><span>kinds of parts we have</span></a>
      <a class="tile" href="#items/tools"><b>${s.tools}</b><span>tools</span></a>
      <a class="tile" href="#wish"><b>${s.wishes}</b><span>on the wish list</span></a>
      <a class="tile" href="#wish/onorder"><b>${s.orders.requested + s.orders.approved + s.orders.ordered + s.orders.shipped}</b><span>on order</span></a>
      <a class="tile" href="#check"><b>${s.checks.done}/${s.checks.total}</b><span>bins checked (${s.checks.days} days)</span></a>
    </div>
    <div class="grid">
      <div class="panel"><h2 style="margin-top:0">Running low</h2>
        ${s.low.length ? `<table>${s.low.map((i) => `<tr><td><a href="#item/${i.id}">${esc(i.name)}</a><div class="dim small">${esc(i.vendor)} ${skuLink(i)}</div></td>
          <td class="num">${i.track === "level" ? stockText(i) : `${i.total}${i.on_order ? ` <span class="dim">+${i.on_order}</span>` : ""} / ${i.reorder_at}`}</td>
          <td class="num"><a href="#wish/item/${i.id}">wish</a></td></tr>`).join("")}</table>` : `<p class="dim">Nothing running low.</p>`}
      </div>
      <div class="panel admin-only"><h2 style="margin-top:0">Budget ${esc(b.season || "")}</h2>
        ${b.amount ? `<div class="bar"><i style="width:${pct}%" class="${pct >= 100 ? "over" : ""}"></i></div>
          <div class="kv" style="margin-top:8px"><span>Budget</span><b>${money(b.amount)}</b><span>Spent</span><span>${money(b.spent)}</span>
          <span>Approved, not ordered</span><span>${money(b.approved)}</span><span>Requested</span><span>${money(b.requested)}</span>
          <span>On the wish list</span><span>${money(b.wished)}</span><span>Left</span><b class="${b.left < 0 ? "red" : ""}">${money(b.left)}</b></div>` : `<p class="dim">No budget set (Settings, admin).</p>`}
      </div>
      <div class="panel" style="grid-column:1/-1"><h2 style="margin-top:0">Latest changes</h2>${movesTable(s.recent, true)}</div>
    </div>`;
  const q = $("#q");
  q.addEventListener("keydown", (e) => { if (e.key === "Enter") location.hash = "#items/" + encodeURIComponent(q.value.trim()); });
}
function movesTable(ms, withItem) {
  if (!ms.length) return `<p class="dim">Nothing yet.</p>`;
  const amount = (m) => (m.track === "level" ? `→ ${LV[Math.min(2, m.qty_after)] || m.qty_after}` : `${m.delta > 0 ? "+" : ""}${m.delta}`);
  return `<div class="scroll"><table>${ms.map((m) => `<tr><td class="dim small" style="white-space:nowrap" title="${esc(when(m.ts))}">${short(m.ts)}</td><td class="hide-sm">${esc(m.who || "")}</td>
    ${withItem ? `<td><a href="#item/${m.item_id}">${esc(m.item || "?")}</a></td>` : ""}
    <td class="num ${m.delta < 0 ? "red" : ""}">${amount(m)}</td><td><a href="#bin/${esc(m.bin)}">${esc(m.bin || "")}</a></td>
    <td class="dim small"><span class="show-sm">${esc(m.who || "")} · </span>${esc(CFG.reasons[m.reason] || m.reason)}${m.note ? " · " + esc(m.note) : ""}${m.ref ? " · " + esc(m.ref) : ""}</td></tr>`).join("")}</table></div>`;
}

// ------------------------------------------------------------------------------------------------------------------ find
// Find: browse WCP's tree (major > group > type), filter by the part fields, only what we have (or the whole catalog).
async function items(arg = "") {
  const tools = arg === "tools";
  const cat = tools ? (CATS.find((c) => c.name === "Machines & Tools") || {}).id : (/^c\d+$/.test(arg) ? +arg.slice(1) : null);
  const q = !tools && !/^c\d+$/.test(arg) ? arg : "";
  const F = LS.get("findF", {}), stocked = LS.get("findStocked", true);
  const params = new URLSearchParams({ q, limit: 300 });
  if (cat) params.set("category", cat);
  if (stocked) params.set("stocked", "true");
  for (const k of ["profile", "bore", "vendor", "teeth_min", "teeth_max"]) if (F[k]) params.set(k, F[k]);
  const [found, facets] = await Promise.all([api("/api/items?" + params), api("/api/facets" + (cat ? "?category=" + cat : ""))]);
  const list = found.items, total = found.total;     // the server sends the first 300 and says how many match
  const here = cat ? catById(cat) : null;
  const trail = []; for (let c = here; c; c = catById(c.parent_id)) trail.unshift(c);
  const kids = CATS.filter((c) => (c.parent_id || null) === (cat || null));
  const sel = (k, opts, label) => opts.length ? `<select data-f="${k}"><option value="">${label}</option>${opts.map((o) => `<option ${F[k] === o ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>` : "";
  const shown = list;
  view().innerHTML = `
    <h1>${tools ? "Tools" : "Find"} <span class="dim small">${total}${total > list.length ? ` (first ${list.length} shown: search or pick a type to narrow it)` : ""}</span>
      <a href="#newitem"><button>New part</button></a></h1>
    <div class="row" style="margin-bottom:8px"><input id="q" type="search" class="grow" placeholder="name, part number, bore, vendor…" value="${esc(q)}" enterkeyhint="search">
      <label class="small"><input id="stk" type="checkbox" ${stocked ? "checked" : ""}> only what we have</label></div>
    <div class="crumbs"><a href="#items">All</a>${trail.map((c) => ` › <a href="#items/c${c.id}">${esc(c.name)}</a>`).join("")}</div>
    ${kids.length ? `<div class="chips">${kids.map((c) => `<a href="#items/c${c.id}">${swatch(c.color)}${esc(c.name)} <span class="n">${stocked ? c.stocked : c.items}</span></a>`).join("")}</div>` : ""}
    <div class="filters">${sel("profile", facets.profile, "any pitch / type")}${sel("bore", facets.bore, "any bore")}${sel("vendor", facets.vendor, "any vendor")}
      <input type="number" inputmode="numeric" min="0" placeholder="teeth from" data-f="teeth_min" value="${esc(F.teeth_min || "")}" style="width:110px">
      <input type="number" inputmode="numeric" min="0" placeholder="to" data-f="teeth_max" value="${esc(F.teeth_max || "")}" style="width:80px">
      ${Object.values(F).some(Boolean) ? `<button id="clr">clear filters</button>` : ""}</div>
    <div class="panel scroll"><table><tr><th>Part</th><th class="hide-sm">Pitch · teeth · width · bore</th><th class="num">We have</th><th>Where</th></tr>
      ${shown.map((i) => `<tr class="${i.low ? "low" : ""}"><td>${swatch(i.color)}<a href="#item/${i.id}">${esc(i.name)}</a> ${kindPill(i.kind)}
          <div class="dim small">${esc(i.vendor)} ${skuLink(i)}<span class="show-sm"> · ${esc(fieldsText(i))}</span></div></td>
        <td class="hide-sm fields">${esc(fieldsText(i))}</td>
        <td class="num">${i.total || i.on_order ? stockText(i) : `<span class="dim">0</span>`}${i.on_order ? `<div class="small dim">+${i.on_order} ordered</div>` : ""}</td>
        <td class="small">${esc(i.bins.join(", "))}</td></tr>`).join("")
        || `<tr><td colspan="4" class="dim">${stocked ? "We have none of these. Untick <b>only what we have</b> to see the whole catalog (WCP, REV, ThriftyBot, AndyMark)." : "Nothing matches."}</td></tr>`}
    </table></div>`;
  let t = null;
  $("#q").addEventListener("input", (e) => { clearTimeout(t); t = setTimeout(() => { location.hash = "#items/" + encodeURIComponent(e.target.value); }, 450); });
  $("#stk").onchange = (e) => { LS.set("findStocked", e.target.checked); items(arg); };
  $$("[data-f]").forEach((x) => x.onchange = () => { const f = LS.get("findF", {}); f[x.dataset.f] = x.value; LS.set("findF", f); items(arg); });
  if ($("#clr")) $("#clr").onclick = () => { LS.set("findF", {}); items(arg); };
}
function itemForm(it = {}) {
  return `<div class="form">
    <div class="field wide"><label>Name</label><input type="text" name="name" value="${esc(it.name)}" required></div>
    <div class="field"><label>Part or tool</label><select name="kind"><option value="part">part</option><option value="tool" ${it.kind === "tool" ? "selected" : ""}>tool</option></select></div>
    <div class="field"><label>Keep track of</label><select name="track"><option value="count">how many are left</option>
      <option value="level" ${it.track === "level" ? "selected" : ""}>only plenty / low / out</option></select></div>
    <div class="field"><label>Category</label>${catSel(it.category_id)}</div>
    <div class="field"><label>Vendor</label><input type="text" name="vendor" list="vendors" value="${esc(it.vendor)}"></div>
    <div class="field"><label>Part number</label><input type="text" name="sku" value="${esc(it.sku)}"></div>
    <div class="field"><label>Pitch / type</label><input type="text" name="profile" list="profiles" value="${esc(it.profile)}" placeholder="HTD 5mm, 20DP, #25 chain…"></div>
    <div class="field"><label>Teeth</label><input type="number" inputmode="numeric" min="0" name="teeth" value="${it.teeth ?? ""}"></div>
    <div class="field"><label>Width</label><input type="text" name="width" value="${esc(it.width)}" placeholder="9mm, 15mm, 1/2&quot;"></div>
    <div class="field"><label>Bore</label><input type="text" name="bore" list="bores" value="${esc(it.bore)}" placeholder="1/2&quot; hex, MAXSpline…"></div>
    <div class="field"><label>Material</label><input type="text" name="material" value="${esc(it.material)}"></div>
    <div class="field"><label>Unit cost ($)</label><input type="number" inputmode="decimal" step="0.01" min="0" name="unit_cost" value="${it.unit_cost ?? ""}"></div>
    <div class="field"><label>Reorder below (count)</label><input type="number" inputmode="numeric" min="0" name="reorder_at" value="${it.reorder_at ?? 0}"></div>
    <div class="field"><label>Bring to events (how many)</label><input type="number" inputmode="numeric" min="0" name="pit_min" value="${it.pit_min ?? 0}"></div>
    <div class="field wide"><label>Link</label><input type="url" name="url" value="${esc(it.url)}" placeholder="https://"></div>
    <div class="field wide"><label>Notes</label><textarea name="notes">${esc(it.notes)}</textarea></div>
  </div>${vendorList()}<datalist id="profiles">${["GT2 3mm", "HTD 5mm", "RT25", "#25 chain", "#35 chain", "20DP", "32DP", "10DP", "round belt"].map((v) => `<option value="${v}">`).join("")}</datalist>
  <datalist id="bores">${['1/2" hex', '3/8" hex', "MAXSpline", "SplineXS", "SplineXL", "15T spline (NEO/Vortex)", "Kraken spline", "Falcon spline", "8mm key"].map((v) => `<option value='${v}'>`).join("")}</datalist>`;
}
async function newItem() {
  const bins = await api("/api/bins");
  view().innerHTML = `<h1>New part or tool</h1><form id="f" class="panel">${itemForm()}
    <div class="form"><div class="field"><label>Put it in bin</label><input type="text" name="bin" list="binlist" placeholder="B-012" autocapitalize="characters"></div>
      <div class="field"><label>How many</label><input type="number" inputmode="numeric" min="0" name="qty" value="0"></div></div>${binList(bins)}
    <div id="sim"></div><div class="row"><button class="primary">Add</button></div></form>`;
  const f = $("#f");
  f.category_id.onchange = () => { const c = CATS.find((x) => x.id === +f.category_id.value); if (c) { f.kind.value = c.kind; f.track.value = c.track; } };
  let t = null;
  const check = () => { clearTimeout(t); t = setTimeout(async () => {
    const d = formData(f); if (!d.name && !d.sku) return;
    $("#sim").innerHTML = similarBox(await api(`/api/similar?name=${encodeURIComponent(d.name)}&sku=${encodeURIComponent(d.sku)}`)); }, 300); };
  f.name.addEventListener("input", check); f.sku.addEventListener("input", check);
  f.onsubmit = async (e) => {
    e.preventDefault();
    const body = formData(f);
    try { const r = await post("/api/items", body); location.hash = "#item/" + r.id; }
    catch (err) {
      if (err.status !== 409) return fail(err);
      $("#sim").innerHTML = similarBox(err.body) + `<button type="button" id="anyway">It is a different one: add it anyway</button>`;
      $("#anyway").onclick = async () => { try { const r = await post("/api/items", { ...body, confirm: true }); location.hash = "#item/" + r.id; } catch (e2) { fail(e2); } };
    }
  };
}

async function item(id) {
  const [it, bins, robots] = await Promise.all([api("/api/items/" + id), api("/api/bins"), api("/api/robots")]);
  const lvl = it.track === "level";
  view().innerHTML = `
    <h1>${swatch(it.color)}${esc(it.name)} ${kindPill(it.kind)}${it.low ? `<span class="flag">running low</span>` : ""}${it.archived ? `<span class="flag bad">archived</span>` : ""}</h1>
    <div class="grid">
      <div class="panel"><div class="kv">
        <span>${lvl ? "Level" : "In stock"}</span><span>${lvl ? stockText(it) : `<b>${it.total} ${esc(it.unit)}</b>`}</span>
        <span>On order</span><span>${it.on_order || 0}</span>${it.kind === "part" && robots.length ? `<span>On active robots</span><span>${it.on_robots || 0}</span>` : ""}
        <span>Vendor</span><span>${esc(it.vendor)} ${skuLink(it) || (partUrl(it) ? `<a href="${esc(partUrl(it))}" target="_blank" rel="noopener">vendor page&#8599;</a>` : "")}</span>
        ${fieldsText(it) ? `<span>Pitch · teeth · width · bore</span><span>${esc(fieldsText(it))}</span>` : ""}
        <span>Unit cost</span><span>${money(it.unit_cost)}</span><span>Category</span><span>${esc((catById(it.category_id) || {}).path || it.category || "–")}</span>
        ${lvl ? "" : `<span>Reorder below</span><span>${it.reorder_at || "–"}</span>`}<span>Bring to events</span><span>${it.pit_min || "–"}</span>
        ${it.notes ? `<span>Notes</span><span>${esc(it.notes)}</span>` : ""}</div>
        ${it.wishes.length ? `<div class="tip">On the wish list: ${it.wishes.map((w) => `${w.qty} for ${esc(w.purpose || "?")} (${esc(w.state)})`).join(", ")}</div>` : ""}
        <div class="row" style="margin-top:10px"><a href="#wish/item/${it.id}"><button class="primary">Add to the wish list</button></a>
          <a href="#labels/item/${it.id}"><button>Print a label</button></a></div></div>
      <div class="panel"><h2 style="margin-top:0">Where it is</h2>
        <table>${it.stock.map((s) => `<tr><td><a href="#bin/${esc(s.code)}">${esc(s.code)}</a> <span class="dim small">${esc(s.name)}${s.travels ? " · travels" : ""}</span></td>
          <td class="num" style="white-space:nowrap">${lvl ? levelButtons(Math.min(2, s.qty), `data-bin="${esc(s.code)}"`) :
            `<button class="qty" data-bin="${esc(s.code)}" data-d="-1">−</button> <b>${s.qty}</b> <button class="qty" data-bin="${esc(s.code)}" data-d="1">+</button>`}</td></tr>`).join("")
          || `<tr><td class="dim">Not in any bin.</td></tr>`}</table>
        <form id="put" class="row" style="margin-top:8px"><input type="text" name="bin" list="binlist" placeholder="bin" style="width:110px" autocapitalize="characters">
          ${lvl ? `<select name="n"><option value="2">plenty</option><option value="1">low</option><option value="0">out</option></select><input type="hidden" name="mode" value="count">`
            : `<input type="number" inputmode="numeric" name="n" min="0" placeholder="qty" style="width:80px"><select name="mode"><option value="add">add</option><option value="count">counted</option>
          <option value="take">take</option><option value="lost">lost/broken</option></select>`}<button>Save</button></form>
        <form id="mv" class="row" style="margin-top:6px"><span class="small dim">Move</span>${lvl ? "" : `<input type="number" inputmode="numeric" name="n" min="1" placeholder="qty" style="width:70px">`}
          <input type="text" name="from" list="binlist" placeholder="from" style="width:96px" autocapitalize="characters"><input type="text" name="to" list="binlist" placeholder="to" style="width:96px" autocapitalize="characters">
          <button>Move</button></form>${binList(bins)}</div>
      <div class="panel"><h2 style="margin-top:0">Orders</h2>
        ${it.orders.length ? `<table>${it.orders.map((o) => `<tr><td><a href="#order/${o.id}">#${o.id}</a> ${esc(o.vendor)}</td><td>${statusFlag(o.status)}</td>
          <td class="num">${o.received}/${o.qty}</td><td class="dim small">${esc(o.requested_by || "")} ${day(o.created)}</td></tr>`).join("")}</table>` : `<p class="dim">Never ordered here.</p>`}</div>
      ${it.kind === "part" && (robots.length || it.robots.length) ? `<div class="panel"><h2 style="margin-top:0">Used by</h2>
        ${it.robots.length ? `<table>${it.robots.map((r) => `<tr><td><a href="#robot/${r.id}">${esc(r.name)}</a>${r.active ? "" : ` <span class="dim small">retired</span>`}</td>
          <td>${esc(r.subsystem)}</td><td class="num">${r.qty}</td></tr>`).join("")}</table>` : `<p class="dim">No robot lists it.</p>`}
        <form id="bom" class="row"><select name="robot">${robots.map((r) => `<option value="${r.id}">${esc(r.name)}</option>`).join("")}</select>
          <input type="text" name="sub" placeholder="subsystem" style="width:120px"><input type="number" inputmode="numeric" name="n" min="0" placeholder="qty" style="width:70px">
          <button ${robots.length ? "" : "disabled"}>Set</button></form></div>` : ""}
    </div>
    <details class="panel"><summary>Edit</summary><form id="edit">${itemForm(it)}
      <div class="row"><button class="primary">Save</button>${LEVEL === "admin" ? `<button type="button" id="arch" class="danger">${it.archived ? "Restore" : "Archive"}</button>
        <button type="button" id="delit" class="danger">Delete</button>` : ""}</div>
      ${LEVEL === "admin" ? `<p class="dim small">Delete is for a wrong entry. A part that was ordered stays (archive it), and a part from the
        built-in catalog comes back with the next catalog update, so archive those to hide them.</p>` : ""}</form></details>
    <div class="panel"><h2 style="margin-top:0">History</h2>${movesTable(it.moves, false)}</div>`;
  const reload = () => item(id);
  $$("button[data-bin][data-d]").forEach((b) => b.onclick = async () => {
    const d = +b.dataset.d;
    try { await post("/api/stock", { item_id: it.id, bin: b.dataset.bin, delta: d, reason: d < 0 ? "take" : "return" }); reload(); } catch (e) { fail(e); }
  });
  $$("button[data-bin][data-lv]").forEach((b) => b.onclick = async () => {
    try { await post("/api/stock", { item_id: it.id, bin: b.dataset.bin, set: +b.dataset.lv, reason: "count" }); reload(); } catch (e) { fail(e); }
  });
  $("#put").onsubmit = async (e) => {
    e.preventDefault(); const d = formData(e.target); const n = +d.n;
    const body = { item_id: it.id, bin: d.bin, reason: d.mode === "count" ? "count" : d.mode };
    if (d.mode === "count") body.set = n; else body.delta = d.mode === "add" ? n : -n;
    try { await post("/api/stock", body); reload(); } catch (err) { fail(err); }
  };
  $("#mv").onsubmit = async (e) => { e.preventDefault(); const d = formData(e.target);
    const qty = lvl ? (it.stock.find((s) => s.code === d.from.toUpperCase()) || {}).qty || 1 : +d.n;
    try { await post("/api/stock/move", { item_id: it.id, from: d.from, to: d.to, qty }); reload(); } catch (err) { fail(err); } };
  if ($("#bom")) $("#bom").onsubmit = async (e) => { e.preventDefault(); const d = formData(e.target);
    try { await post(`/api/robots/${d.robot}/bom`, { item_id: it.id, qty: +d.n, subsystem: d.sub }); reload(); } catch (err) { fail(err); } };
  $("#edit").onsubmit = async (e) => { e.preventDefault();
    try { await post("/api/items/" + it.id, formData(e.target), "PATCH"); toast("saved"); reload(); } catch (err) { fail(err); } };
  if ($("#delit")) $("#delit").onclick = async () => {
    const where = it.stock.filter((s) => s.qty > 0).map((s) => s.code);
    if (!confirm(`Delete "${it.name}"?` + (where.length ? `\nIts counts in ${where.join(", ")} and its history go too.` : "") + "\nThis cannot be undone.")) return;
    try { await api("/api/items/" + it.id, { method: "DELETE" }); toast("deleted"); location.hash = "#items"; } catch (err) { fail(err); } };
  if ($("#arch")) $("#arch").onclick = async () => { try { await post("/api/items/" + it.id, { archived: !it.archived }, "PATCH"); reload(); } catch (err) { fail(err); } };
}

// ------------------------------------------------------------------------------------------------------------------ bins, crates
async function bins() {
  const [list, crates] = await Promise.all([api("/api/bins"), api("/api/crates")]);
  const by = LS.get("binsBy", "category");
  const key = (b) => (by === "crate" ? (b.crate ? `${b.crate} ${b.crate_name || ""}` : "(stays in the shop)") : by === "spot" ? (b.spot || "(no shelf spot)") : (b.category_path || "(no category)"));
  const groups = {};
  list.forEach((b) => (groups[key(b)] ||= []).push(b));
  const stale = list.filter((b) => b.label_stale).length;
  view().innerHTML = `
    <h1>Bins <span class="dim small">${list.length}</span><a href="#inventory"><button>Full inventory list</button></a><a href="#labels"><button>Labels${stale ? ` (${stale} to reprint)` : ""}</button></a></h1>
    <div class="seg admin-only">${["category", "crate", "spot"].map((g) => `<button class="${by === g ? "primary" : ""}" data-by="${g}">by ${g === "spot" ? "shelf" : g}</button>`).join("")}</div>
    <details class="panel" ${list.length ? "" : "open"}><summary>New bin</summary><form id="nb" class="form" style="margin-top:8px">
      <div class="field"><label>Code (blank: next free)</label><input type="text" name="code" placeholder="B-012" autocapitalize="characters"></div>
      <div class="field"><label>Name</label><input type="text" name="name" placeholder="1/2 hex bearings"></div>
      <div class="field wide"><label>Category (the type this bin holds, e.g. HTD Pulleys)</label>${catSel(null)}</div>
      <div class="field"><label>Shelf spot in the shop</label><input type="text" name="spot" placeholder="rack 2, shelf 3"></div>
      <div class="field admin-only"><label>Travel crate</label><select name="crate"><option value="">(stays in the shop)</option>${crates.map((c) => `<option>${esc(c.code)}</option>`).join("")}</select></div>
      <div class="field admin-only"><label><input type="checkbox" name="travels"> goes to events</label></div>
      <div><button class="primary">Add bin</button></div></form></details>
    <div class="panel admin-only"><h2 style="margin-top:0">Travel crates</h2><div class="row">${crates.map((c) => `<a href="#crate/${esc(c.code)}"><button>${esc(c.code)} ${esc(c.name)} · ${c.bins}</button></a>`).join("")}
      <form id="nc" class="row"><input type="text" name="name" placeholder="new crate: pit cart, tote A…"><button>Add crate</button></form></div></div>
    ${Object.entries(groups).map(([g, bs]) => `<div class="panel bingroup"><div class="bingroup-head">${by === "category" ? swatch(bs[0].color) : ""}${esc(g)}</div><table>
      ${bs.map((b) => `<tr><td>${by === "category" ? "" : swatch(b.color)}<a class="binname" href="#bin/${esc(b.code)}"><span class="bincode">${esc(b.code)}</span>${esc(b.name) || `<span class="dim">(no name)</span>`}</a></td><td class="small dim hide-sm">${esc(by === "spot" ? b.category || "" : b.spot)}</td>
        <td class="small">${b.travels ? `<span class="flag good">travels${b.crate ? " · " + esc(b.crate) : ""}</span>` : ""}${b.away ? `<span class="flag">at ${esc(b.away)}</span>` : ""}${b.label_stale ? `<span class="flag">label</span>` : ""}</td>
        <td class="num small">${b.kinds} kinds</td></tr>`).join("")}</table></div>`).join("") || `<p class="dim">No bins yet.</p>`}`;
  $$("[data-by]").forEach((b) => b.onclick = () => { LS.set("binsBy", b.dataset.by); bins(); });
  $("#nb").onsubmit = async (e) => { e.preventDefault();
    try { const r = await post("/api/bins", formData(e.target)); location.hash = "#bin/" + r.code; } catch (err) { fail(err); } };
  $("#nc").onsubmit = async (e) => { e.preventDefault();
    try { const r = await post("/api/crates", formData(e.target)); toast("crate " + r.code); bins(); } catch (err) { fail(err); } };
}

async function binPage(code) {
  const [b, crates, allBins] = await Promise.all([api("/api/bins/" + encodeURIComponent(code)), api("/api/crates"), api("/api/bins")]);
  if (b.code !== code) history.replaceState(null, "", "#bin/" + b.code);
  const t = b.trip;
  let tripBox = "";
  if (t && t.status === "packing") tripBox = `<div class="tip ${t.packed ? "good" : ""}"><b>${esc(t.name)}</b>: ${t.packed ? "packed ✓" : t.on_list ? "on the packing list" : "not on the packing list"}
    <button id="tripbtn" class="${t.packed ? "" : "primary"}">${t.packed ? "Unpack (undo)" : "Packed into the crate"}</button></div>`;
  else if (t && t.status === "unpacking" && t.packed) tripBox = `<div class="tip ${t.back ? "good" : ""}"><b>${esc(t.name)}</b>: ${t.back ? "back in the shop ✓" : "still to check in"}
    <button id="tripbtn" class="${t.back ? "" : "primary"}">${t.back ? "Undo" : "Back on its shelf"}</button></div>`;
  const others = allBins.filter((x) => x.id !== b.id);
  view().innerHTML = `
    <div class="panel"><div class="band" style="background:${esc(b.color || "#888")}"></div>
      <h1><span class="bigcode">${esc(b.code)}</span> ${esc(b.name)}</h1>
      <div class="kv"><span>Category</span><span>${esc(b.category_path || "–")}</span><span>Shop spot</span><span>${esc(b.spot || "–")}</span>
        <span>Events</span><span>${b.travels ? `travels in <a href="#crate/${esc(b.crate || "")}">${esc(b.crate || "(no crate)")}</a>` : "stays in the shop"}${b.away ? ` · <b>now at ${esc(b.away)}</b>` : ""}</span>
        <span>Last checked</span><span>${ago(b.checked_at)}${b.checked_by ? " by " + esc(b.checked_by) : ""}</span>
        ${b.notes ? `<span>Notes</span><span>${esc(b.notes)}</span>` : ""}</div>
      <div class="row" style="margin-top:10px"><a href="#bincheck/${esc(b.code)}"><button class="primary">Check this bin</button></a>
        ${b.label_stale ? `<a href="#labels/bin/${esc(b.code)}"><button>Reprint label</button></a>` : ""}</div></div>
    ${tripBox}
    <div class="panel quick"><h2 style="margin-top:0">Add parts to this bin</h2>
      <form id="qa" class="qa" autocomplete="off"><input id="qsku" type="text" placeholder="Part no., e.g. 1754" autocapitalize="characters"
          spellcheck="false" enterkeyhint="next"><input id="qn" type="number" inputmode="numeric" min="1" value="1" enterkeyhint="done" aria-label="how many">
        <button class="primary">Add</button></form>
      <div id="qhint" class="small dim">Part number from the bag or invoice (WCP-1754, 1754, REV 21-3024), how many, Add. Then the next one.</div>
      <div id="qlog"></div>
      <details class="small" style="margin-top:8px"><summary>No part number? Search by name</summary>
        <div class="row" style="margin-top:6px"><input id="pick" type="search" class="grow" placeholder="36t hex gear, 9mm HTD belt…"><a href="#newitem"><button>New part</button></a></div></details>
      ${b.category_id ? `<p class="small dim" style="margin:8px 0 0">Filling an empty bin? <a href="#binfill/${esc(b.code)}">See every ${esc(b.category || "catalog")} part as a list</a>.</p>` : ""}</div>
    <div class="panel" id="contents"></div>
    <details class="panel"><summary>Edit or rearrange this bin</summary><form id="eb" class="form" style="margin-top:8px">
      <div class="field"><label>Code (the label keeps working)</label><input type="text" name="code" value="${esc(b.code)}" autocapitalize="characters"></div>
      <div class="field"><label>Name</label><input type="text" name="name" value="${esc(b.name)}"></div>
      <div class="field"><label>Category</label>${catSel(b.category_id)}</div>
      <div class="field"><label>Shop spot</label><input type="text" name="spot" value="${esc(b.spot)}"></div>
      <div class="field admin-only"><label>Travel crate</label><select name="crate"><option value="">(none)</option>${crates.map((c) => `<option ${c.code === b.crate ? "selected" : ""}>${esc(c.code)}</option>`).join("")}</select></div>
      <div class="field admin-only"><label><input type="checkbox" name="travels" ${b.travels ? "checked" : ""}> goes to events</label></div>
      <div class="field wide"><label>Notes</label><input type="text" name="notes" value="${esc(b.notes)}"></div>
      <div class="row"><button class="primary">Save</button><a href="#labels/bin/${esc(b.code)}"><button type="button">Print its label</button></a></div></form>
      ${LEVEL === "admin" ? `<form id="merge" class="row" style="margin-top:12px"><span class="small dim">Merge everything into</span>
        <input type="text" name="into" list="binlist" placeholder="bin" style="width:110px" autocapitalize="characters"><button class="danger">Merge and delete ${esc(b.code)}</button>
        <button type="button" id="del" class="danger">Delete (empty) bin</button></form>` : ""}</details>
    <div class="panel"><h2 style="margin-top:0">History</h2>${movesTable(b.moves, true)}</div>`;
  const reload = () => binPage(b.code);
  // "In this bin" redraws on its own after each quick add, so the part-number box keeps its focus (and the phone its keyboard).
  async function drawContents(fresh) {
    const cur = fresh ? await api("/api/bins/" + encodeURIComponent(b.code)) : b;
    b.contents = cur.contents;
    const box = $("#contents"); if (!box) return;
    box.innerHTML = `<h2 style="margin-top:0">In this bin <span class="dim small">${cur.contents.length} kinds</span></h2>
      ${cur.contents.map((c) => `<div class="checkrow ${c.low ? "diff" : ""}"><div><label><input type="checkbox" data-sel="${c.id}"></label>
        <a href="#item/${c.id}">${esc(c.name)}</a> ${kindPill(c.kind)}<div class="dim small">${esc(c.vendor)} ${skuLink(c)}${c.track === "count" && c.total !== c.qty ? ` · ${c.total} in all bins` : ""}</div></div>
        <div style="white-space:nowrap">${c.track === "level" ? levelButtons(Math.min(2, c.qty), `data-id="${c.id}"`)
          : `<button class="qty" data-id="${c.id}" data-d="-1">−</button> <b>${c.qty}</b> <button class="qty" data-id="${c.id}" data-d="1">+</button>`}</div></div>`).join("")
        || `<p class="dim">Empty.</p>`}
      ${cur.contents.length ? `<form id="mvsel" class="row" style="margin-top:10px"><span class="small dim">Move the ticked ones to</span>
        <input type="text" name="to" list="binlist" placeholder="bin" style="width:110px" autocapitalize="characters"><button>Move</button></form>` : ""}${binList(others)}`;
    $$("button[data-id][data-d]", box).forEach((x) => x.onclick = async () => {
      const d = +x.dataset.d;
      try { await post("/api/stock", { item_id: +x.dataset.id, bin: b.code, delta: d, reason: d < 0 ? "take" : "return" }); drawContents(true); } catch (e) { fail(e); }
    });
    $$("button[data-id][data-lv]", box).forEach((x) => x.onclick = async () => {
      try { await post("/api/stock", { item_id: +x.dataset.id, bin: b.code, set: +x.dataset.lv, reason: "count" }); drawContents(true); } catch (e) { fail(e); }
    });
    if ($("#mvsel")) $("#mvsel").onsubmit = async (e) => {
      e.preventDefault();
      const sel = $$("input[data-sel]:checked").map((c) => +c.dataset.sel);
      if (!sel.length) return toast("tick what to move");
      const items = sel.map((id) => ({ item_id: id, qty: b.contents.find((c) => c.id === id).qty }));
      try { await post("/api/stock/move", { from: b.code, to: e.target.to.value, items }); toast(`moved ${items.length}`); reload(); } catch (err) { fail(err); }
    };
  }
  drawContents(false);

  // The quick add: part number, quantity, Add (or Enter twice), and straight on to the next part.
  const qs = $("#qsku"), qn = $("#qn"), hint = $("#qhint");
  const HINT0 = "Type the part number from the bag or the invoice, the quantity, then Add.";
  let chosen = null, look = null, seq = 0;
  const added = QUICK_LOG[b.code] ||= [];
  const drawLog = () => {
    $("#qlog").innerHTML = added.length ? `<div class="qlog">${added.map((a, k) => `<div><span class="flag good">+${a.track === "level" ? "" : a.qty}</span>
      <b>${esc(a.sku)}</b> ${esc(a.name)} <span class="dim small">${a.track === "level" ? "" : `now ${a.in_bin} here`}</span>
      ${a.undone ? `<span class="dim small">undone</span>` : `<button type="button" class="link" data-undo="${k}">undo</button>`}</div>`).join("")}</div>` : "";
    $$("[data-undo]").forEach((u) => u.onclick = async () => {
      const a = added[+u.dataset.undo];
      try {
        await post("/api/stock", a.track === "level" ? { item_id: a.id, bin: b.code, set: 0, reason: "count", note: "undo" }
                                                     : { item_id: a.id, bin: b.code, delta: -a.qty, reason: "count", note: "undo" });
        a.undone = true; drawLog(); drawContents(true);
      } catch (e) { fail(e); }
    });
  };
  drawLog();
  const showHint = (r) => {
    chosen = r.item;
    if (r.item) hint.innerHTML = `<span class="ok">✓ <b>${esc(r.item.name)}</b></span> <span class="dim">${esc(r.item.vendor)} ${esc(r.item.sku)}${b.contents.some((c) => c.id === r.item.id) ? " · already in this bin" : ""}</span>`;
    else if (r.choices && r.choices.length) hint.innerHTML = `Which one? ${r.choices.map((c) => `<button type="button" class="chip" data-pick="${c.id}">${esc(c.sku)}</button>`).join(" ")}`;
    else hint.innerHTML = `<span class="bad">No part numbered ${esc(qs.value.trim())} in the catalog.</span> Check the number, search by name below, or <a href="#newitem">add it as a new part</a>.`;
    $$("[data-pick]", hint).forEach((x) => x.onclick = () => {
      const c = r.choices.find((y) => y.id === +x.dataset.pick); qs.value = c.sku; showHint({ item: c }); qn.focus(); qn.select();
    });
  };
  qs.addEventListener("input", () => {
    chosen = null; clearTimeout(look);
    const v = qs.value.trim();
    if (v.length < 3) { hint.textContent = HINT0; return; }
    const my = ++seq;
    look = setTimeout(async () => {
      try { const r = await api("/api/sku?code=" + encodeURIComponent(v)); if (my === seq) showHint(r); } catch (e) { /* Add says why */ }
    }, 200);
  });
  qs.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); qn.focus(); qn.select(); } });
  $("#qa").onsubmit = async (e) => {
    e.preventDefault();
    const v = qs.value.trim();
    if (!v && !chosen) { qs.focus(); return; }
    const qty = Math.max(1, Math.floor(+qn.value) || 1);
    seq++; clearTimeout(look);
    try {
      const r = await post(`/api/bins/${encodeURIComponent(b.code)}/add`, chosen ? { item_id: chosen.id, qty } : { sku: v, qty });
      added.unshift({ ...r.item, qty: r.added, in_bin: r.in_bin });
      qs.value = ""; qn.value = 1; chosen = null; hint.textContent = "Added. Next part number?";
      drawLog(); drawContents(true); qs.focus();
    } catch (err) {
      if (err.status === 409 && err.body && err.body.choices) showHint({ item: null, choices: err.body.choices });
      else if (err.status === 404) showHint({ item: null });
      else fail(err);
      qs.focus();
    }
  };
  picker($("#pick"), (i) => { qs.value = i.sku || i.name; showHint({ item: i }); $("#pick").value = ""; qn.focus(); qn.select(); });
  if ($("#tripbtn")) $("#tripbtn").onclick = async () => {
    try { await post(`/api/trips/${t.id}/scan`, { bin: b.code, undo: t.status === "packing" ? t.packed : t.back }); reload(); } catch (e) { fail(e); }
  };
  $("#eb").onsubmit = async (e) => { e.preventDefault();
    try { const r = await post("/api/bins/" + encodeURIComponent(b.code), formData(e.target), "PATCH"); toast("saved"); location.hash = "#bin/" + r.code; reload(); } catch (err) { fail(err); } };
  if ($("#merge")) $("#merge").onsubmit = async (e) => { e.preventDefault(); const into = e.target.into.value.trim();
    if (!into || !confirm(`Move everything from ${b.code} into ${into} and delete ${b.code}?`)) return;
    try { const r = await post(`/api/bins/${encodeURIComponent(b.code)}/merge`, { into }); location.hash = "#bin/" + r.code; } catch (err) { fail(err); } };
  if ($("#del")) $("#del").onclick = async () => { if (!confirm(`Delete bin ${b.code}?`)) return;
    try { await api("/api/bins/" + encodeURIComponent(b.code), { method: "DELETE" }); location.hash = "#bins"; } catch (e) { fail(e); } };
}

// The complete inventory: everything in every bin, bin by bin, with a search box, Print and a spreadsheet download.
async function inventory() {
  const rows = await api("/api/inventory");
  let q = "";
  const qtyText = (r) => (r.track === "level" ? LV[Math.min(2, r.qty)] : r.qty);
  function draw() {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const shown = rows.filter((r) => words.every((w) => `${r.bin} ${r.bin_name} ${r.spot} ${r.name} ${r.sku} ${r.vendor} ${r.category || ""}`.toLowerCase().includes(w)));
    const groups = {};
    shown.forEach((r) => (groups[r.bin] ||= []).push(r));
    const pieces = shown.filter((r) => r.track === "count").reduce((s, r) => s + r.qty, 0);
    const value = shown.filter((r) => r.track === "count").reduce((s, r) => s + r.qty * (r.unit_cost || 0), 0);
    $("#invbody").innerHTML = `<p class="small dim">${Object.keys(groups).length} bins · ${shown.length} lines · ${pieces} pieces${value ? ` · about ${money(value)} at catalog prices` : ""}
        · ${new Date().toLocaleDateString()}</p>
      ${Object.entries(groups).map(([code, rs]) => `<h2><a href="#bin/${esc(code)}">${esc(code)}</a> ${esc(rs[0].bin_name)}
          <span class="dim small">${esc([rs[0].bin_category, rs[0].spot].filter(Boolean).join(" · "))}</span></h2>
        <table><tr><th>Part no.</th><th>Part</th><th class="num">Qty</th></tr>
        ${rs.map((r) => `<tr><td class="sku">${skuLink(r) || "–"}</td><td><a href="#item/${r.item_id}">${esc(r.name)}</a> <span class="dim small">${esc(r.vendor)}</span></td>
          <td class="num"><b>${esc(qtyText(r))}</b></td></tr>`).join("")}</table>`).join("") || `<p class="dim">${rows.length ? "Nothing matches." : "The bins are empty."}</p>`}`;
  }
  view().innerHTML = `<div class="panel inv"><h1>Inventory<span class="row noprint"><button id="invcsv">Spreadsheet</button><button class="primary" id="invprint">Print</button></span></h1>
    <input id="invq" type="search" class="noprint" style="width:100%" placeholder="narrow it: a bin, a part number, HTD, 1/2 hex…"><div id="invbody"></div></div>`;
  $("#invq").addEventListener("input", (e) => { q = e.target.value; draw(); });
  $("#invprint").onclick = () => window.print();
  $("#invcsv").onclick = () => download("/api/export/inventory.csv", `gear2429_inventory_${today()}.csv`);
  draw();
}

// Filling a bin: the catalog's parts of the bin's type (and below it), each with how many are in the bin; only changed rows are saved.
async function binFill(code) {
  const b = await api("/api/bins/" + encodeURIComponent(code));
  const list = (await api(`/api/items?category=${b.category_id}&limit=5000`)).items;
  const inBin = Object.fromEntries(b.contents.map((c) => [c.id, c.qty]));
  const val = {};
  let filter = "";
  function draw() {
    const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
    const rows = list.filter((i) => words.every((w) => `${i.name} ${i.sku} ${i.vendor} ${fieldsText(i)}`.toLowerCase().includes(w)));
    const changed = Object.keys(val).filter((k) => val[k] !== (inBin[k] || 0)).length;
    view().innerHTML = `<div class="panel"><div class="band" style="background:${esc(b.color || "#888")}"></div>
      <h1>Fill <span class="bigcode">${esc(b.code)}</span> ${esc(b.name)}</h1>
      <p class="small dim">${esc(b.category_path)}: ${list.length} parts in the catalog. Type how many of each are in this bin (leave the others empty).
      Not listed? <a href="#newitem">Add a new part</a>.</p>
      <input id="ff" type="search" style="width:100%" placeholder="narrow it: 36t, 1/2 hex, REV, 15mm…" value="${esc(filter)}">
      <div style="margin-top:8px">${rows.slice(0, 250).map((i) => `<div class="fillrow ${val[i.id] ? "set" : ""}"><div><b>${esc(i.name)}</b>
          <div class="small dim">${esc(i.vendor)} ${skuLink(i)} · ${esc(fieldsText(i))}</div></div>
        <input type="number" inputmode="numeric" min="0" data-i="${i.id}" value="${val[i.id] ?? (inBin[i.id] || "")}" placeholder="0"></div>`).join("")
        || `<p class="dim">Nothing matches.</p>`}</div>
      <div class="row stick" style="margin-top:10px"><button id="save" class="primary">Save ${changed} change${changed === 1 ? "" : "s"}</button>
        <a href="#bin/${esc(b.code)}"><button>Back to the bin</button></a></div></div>`;
    const ff = $("#ff"); ff.addEventListener("input", () => { filter = ff.value; const pos = ff.selectionStart; draw(); const n = $("#ff"); n.focus(); n.setSelectionRange(pos, pos); });
    $$("[data-i]").forEach((x) => x.onchange = () => { val[x.dataset.i] = Math.max(0, +x.value || 0); draw(); });
    $("#save").onclick = async () => {
      const items = Object.keys(val).filter((k) => val[k] !== (inBin[k] || 0)).map((k) => ({ item_id: +k, qty: val[k] }));
      if (!items.length) return toast("nothing changed");
      try { await post(`/api/bins/${encodeURIComponent(b.code)}/fill`, { items }); toast(`saved ${items.length}`); location.hash = "#bin/" + b.code; } catch (e) { fail(e); }
    };
  }
  draw();
}

// The inventory check: what the records say is in the bin, confirmed or corrected one row at a time.
async function binCheck(code) {
  const b = await api("/api/bins/" + encodeURIComponent(code));
  const rows = b.contents.map((c) => ({ id: c.id, name: c.name, track: c.track, kind: c.kind, expected: c.qty, qty: c.qty, seen: false }));
  function draw() {
    const diffs = rows.filter((r) => r.qty !== r.expected).length, seen = rows.filter((r) => r.seen).length;
    view().innerHTML = `<div class="panel"><div class="band" style="background:${esc(b.color || "#888")}"></div>
      <h1>Check <span class="bigcode">${esc(b.code)}</span> ${esc(b.name)}</h1>
      <p class="dim small">Look in the bin. Tap ✓ when a row is right, or fix the number. Something here that is not listed: add it below.
      Last checked ${ago(b.checked_at)}${b.checked_by ? " by " + esc(b.checked_by) : ""}.</p>
      ${rows.map((r, k) => `<div class="checkrow ${r.qty !== r.expected ? "diff" : ""}"><div><b>${esc(r.name)}</b> ${kindPill(r.kind)}
        <div class="dim small">${r.expected === null ? "not on the list: found here" : "the records say " + (r.track === "level" ? LV[Math.min(2, r.expected)] : r.expected)}</div></div>
        <div class="row" style="justify-content:flex-end">${r.track === "level" ? levelButtons(Math.min(2, r.qty), `data-k="${k}"`)
          : `<button class="qty" data-k="${k}" data-d="-1">−</button><input type="number" inputmode="numeric" min="0" value="${r.qty}" data-k="${k}" style="width:64px">
             <button class="qty" data-k="${k}" data-d="1">+</button>`}
          <button data-ok="${k}" class="${r.seen ? "primary" : ""}" title="looked at it">✓</button></div></div>`).join("") || `<p class="dim">The records say this bin is empty.</p>`}
      <h2>Found something else in here</h2><input id="found" type="search" style="width:100%" placeholder="search the catalog">
      <div class="field"><label>Note (optional)</label><input id="note" type="text" placeholder="e.g. lid cracked, moved the bearings to B-014"></div>
      <div class="row" style="margin-top:10px"><button id="save" class="primary">${diffs ? `Save: ${diffs} correction${diffs > 1 ? "s" : ""}` : "All correct: mark checked"}</button>
        <span class="dim small">${seen}/${rows.length} looked at</span><a href="#bin/${esc(b.code)}"><button>Cancel</button></a></div></div>`;
    $$("button[data-d]").forEach((x) => x.onclick = () => { const r = rows[+x.dataset.k]; r.qty = Math.max(0, r.qty + +x.dataset.d); r.seen = true; draw(); });
    $$("input[data-k]").forEach((x) => x.onchange = () => { const r = rows[+x.dataset.k]; r.qty = Math.max(0, +x.value || 0); r.seen = true; draw(); });
    $$("button[data-lv]").forEach((x) => x.onclick = () => { const r = rows[+x.dataset.k]; r.qty = +x.dataset.lv; r.seen = true; draw(); });
    $$("button[data-ok]").forEach((x) => x.onclick = () => { const r = rows[+x.dataset.ok]; r.seen = !r.seen; draw(); });
    picker($("#found"), (i) => {
      if (rows.some((r) => r.id === i.id)) return toast("already on the list");
      rows.push({ id: i.id, name: i.name, track: i.track, kind: i.kind, expected: null, qty: i.track === "level" ? 2 : 1, seen: true }); draw();
    });
    $("#save").onclick = async () => {
      const unseen = rows.filter((r) => !r.seen && r.qty === r.expected).length;
      if (unseen && !confirm(`${unseen} row(s) not ticked. Count them as right?`)) return;
      try {
        const res = await post(`/api/bins/${encodeURIComponent(b.code)}/check`, { found: rows.filter((r) => r.qty > 0).map((r) => ({ item_id: r.id, qty: r.qty })), note: $("#note").value });
        toast(res.ok ? "checked: all correct" : `checked: ${res.changes.length} corrected`); location.hash = "#bin/" + b.code;
      } catch (e) { fail(e); }
    };
  }
  rows.forEach((r) => { if (r.expected === null) r.expected = 0; });
  draw();
}

async function cratePage(code) {
  const c = await api("/api/crates/" + encodeURIComponent(code));
  view().innerHTML = `<div class="panel crate"><h1><span class="bigcode">${esc(c.code)}</span> ${esc(c.name)}</h1>
    <p class="dim">${esc(c.notes || "A travel crate: the bins below are packed into it for events.")}</p>
    <table>${c.bins.map((b) => `<tr><td>${swatch(b.color)}<a href="#bin/${esc(b.code)}"><b>${esc(b.code)}</b></a> ${esc(b.name)}</td>
      <td class="num">${b.kinds} kinds</td></tr>`).join("") || `<tr><td class="dim">No bins assigned (edit a bin to put it in this crate).</td></tr>`}</table>
    <div class="row" style="margin-top:10px"><a href="#labels/crate/${esc(c.code)}"><button>Print its label</button></a></div></div>`;
}

// ------------------------------------------------------------------------------------------------------------------ inventory check
async function checks() {
  const s = await api("/api/checks");
  const due = s.bins.filter((b) => b.due);
  view().innerHTML = `<h1>Inventory check</h1>
    <div class="panel"><div class="row"><b>${s.done} of ${s.total} bins</b> checked in the last ${s.days} days</div>
      <div class="bar" style="margin-top:8px"><i style="width:${s.total ? (s.done / s.total) * 100 : 0}%"></i></div>
      <p class="dim small">Pick a bin below (or scan its label), look inside, and confirm or fix what it holds. Differences are corrected in the stock and logged.</p>
      ${LEVEL === "admin" ? `<form id="days" class="row"><span class="small dim">Check every</span><input type="number" inputmode="numeric" name="days" min="1" value="${s.days}" style="width:70px">
        <span class="small dim">days</span><button>Set</button></form>` : ""}</div>
    <div class="panel"><h2 style="margin-top:0">Due (${due.length})</h2>
      ${due.map((b) => `<div class="checkrow"><div>${swatch(b.color)}<a href="#bincheck/${esc(b.code)}"><b>${esc(b.code)}</b> ${esc(b.name)}</a>
        <div class="dim small">${esc(b.spot || b.category || "")} · last checked ${ago(b.checked_at)}</div></div>
        <a href="#bincheck/${esc(b.code)}"><button class="primary">Check</button></a></div>`).join("") || `<p class="dim">Every bin is up to date.</p>`}</div>
    <div class="panel"><h2 style="margin-top:0">Latest checks</h2><table>${s.recent.map((a) => `<tr><td class="dim small">${short(a.ts)}</td><td>${esc(a.who)}</td>
      <td><a href="#bin/${esc(a.code)}">${esc(a.code)}</a></td><td>${a.ok ? `<span class="flag good">all correct</span>` :
        a.changes.map((c) => `${esc(c.name)} ${c.was}→${c.now}`).join(", ")}${a.note ? ` <span class="dim small">${esc(a.note)}</span>` : ""}</td></tr>`).join("") || `<tr><td class="dim">None yet.</td></tr>`}</table></div>`;
  if ($("#days")) $("#days").onsubmit = async (e) => { e.preventDefault(); try { await post("/api/checks", formData(e.target), "PUT"); checks(); } catch (err) { fail(err); } };
}

// ------------------------------------------------------------------------------------------------------------------ wish list
async function wishes(arg = "") {
  if (arg === "onorder" || arg === "past") return wishOrders(arg);
  if (arg === "bought") return bought();
  const [list, robots] = await Promise.all([api("/api/wishes"), api("/api/robots")]);
  const show = LS.get("wishShow", "open");
  const sort = LS.get("wishSort", "date");
  const pre = arg.startsWith("item/") ? await api("/api/items/" + arg.slice(5)) : null;
  const shown = list.filter((w) => show === "all" || (show === "open" ? !w.order_id && !w.dropped : !!w.order_id));
  const sel = new Set();
  const late = (w) => w.order_by && w.order_by <= today() && !w.order_id;
  const pickable = (w) => !w.order_id && !w.dropped && LEVEL === "admin";
  const card = (w) => `<div class="card" data-w="${w.id}"><div class="row">
        ${pickable(w) ? `<input type="checkbox" data-pick="${w.id}" style="width:22px;height:22px">` : ""}
        <div class="grow"><span class="t">${esc(w.description)}</span> ${w.priority === "high" ? `<span class="flag bad">high</span>` : ""}
          ${statusFlag(w.ordered ? "ordered" : w.state)}${late(w) ? `<span class="flag bad">order now</span>` : ""}
          <div class="small">${w.qty} × ${money(w.unit_price)} = <b>${money(w.total)}</b>${w.sku ? ` · ${skuLink(w)}` : ""}${w.vendor ? ` · ${esc(w.vendor)}` : ""}</div>
          <div class="small dim">for ${esc(w.purpose || "?")} · needed by ${esc(w.needed_by || w.who)}${w.need_date ? ` on ${esc(w.need_date)}` : ""}
          ${w.lead_days ? ` · lead ${w.lead_days} days${w.order_by ? `, order by ${esc(w.order_by)}` : ""}` : ""}
          ${w.order_id ? ` · <a href="#order/${w.order_id}">order #${w.order_id}</a>` : ""}</div></div>
        <button data-edit="${w.id}">Edit</button></div></div>`;
  // By vendor or by who asked: one group each (spelling and case ignored), A to Z, the blank one last, each with its count and
  // total. By vendor the mentor also gets a button that picks every open wish of that vendor for one order.
  const groups = [];
  if (sort === "vendor" || sort === "who") {
    const by = new Map();
    for (const w of shown) {
      const v = (sort === "vendor" ? w.vendor || w.order_vendor || "" : w.needed_by || w.who || "").trim(), k = v.toLowerCase();
      if (!by.has(k)) { by.set(k, { name: v, ws: [] }); groups.push(by.get(k)); }
      by.get(k).ws.push(w);
    }
    groups.sort((a, b) => !a.name - !b.name || a.name.localeCompare(b.name, undefined, { sensitivity: "base" }));
  }
  const listHtml = !groups.length ? shown.map(card).join("") : groups.map((g, i) => {
    const open = g.ws.filter(pickable);
    return `<h2 class="row"><span class="grow">${esc(g.name || (sort === "vendor" ? "No vendor" : "Nobody named"))} <span class="dim small">${g.ws.length} · ${money(g.ws.reduce((a, w) => a + w.total, 0))}</span></span>
      ${sort === "vendor" && open.length && g.name ? `<button data-pickall="${i}">Pick all ${open.length}</button>` : ""}</h2>${g.ws.map(card).join("")}`;
  }).join("");
  const canOrder = shown.some(pickable);
  // The mentor's steps from a wish to an order, on the page itself (folded away once read; the page remembers).
  const howTo = LEVEL !== "admin" ? "" : `<details class="tip" id="howto" ${LS.get("wishHowTo", true) ? "open" : ""}><summary><b>Mentor: how a wish becomes an order</b></summary>
      <ol style="margin:6px 0 0;padding-left:20px">
        <li>Tick the wishes to buy from one vendor. Quicker: <b>Sort: vendor</b>, then <b>Pick all</b> on that vendor.</li>
        <li>Press <b>Make these one order</b> in the bar at the bottom. The wishes leave <b>open</b> and show under <b>on an order</b>
          and <a href="#wish/onorder">On order</a>, as <i>requested</i>.</li>
        <li>On the order page: <b>Mark approved</b>, buy it from the vendor, then <b>Mark ordered</b> (and add the vendor's order number).</li>
        <li>When the box comes: <b>It arrived…</b> puts each part into a bin and the stock goes up.</li></ol></details>`;
  view().innerHTML = `<h1>Wish list <span class="dim small">${list.filter((w) => !w.order_id && !w.dropped).length} open</span>
      <button id="csv" class="desk admin-only">Export CSV</button></h1>${wishTabs("")}
    <details class="panel" ${pre || !list.length ? "open" : ""}><summary><b>Add a wish</b></summary>
      <form id="nw" class="form" style="margin-top:8px">
        <div class="field wide"><label>What is needed</label><input type="text" name="description" value="${esc(pre ? pre.name : "")}" placeholder="Kraken X60 with Talon FX" required></div>
        <div class="field wide"><label>What it is for</label><input type="text" name="purpose" list="robotlist" placeholder="2027 swerve, spare for CAGLE…"></div>
        <div class="field"><label>Quantity</label><input type="number" inputmode="numeric" name="qty" min="1" value="1"></div>
        <div class="field"><label>Price each ($)</label><input type="number" inputmode="decimal" name="unit_price" min="0" step="0.01" value="${pre ? pre.unit_cost || "" : ""}"></div>
        <div class="field"><label>Part number</label><input type="text" name="sku" value="${esc(pre ? pre.sku : "")}"></div>
        <div class="field"><label>Vendor</label><input type="text" name="vendor" list="vendors" value="${esc(pre ? pre.vendor : "")}"></div>
        <div class="field"><label>Lead time (days)</label><input type="number" inputmode="numeric" name="lead_days" min="0" value="0"></div>
        <div class="field"><label>Needed by (date)</label><input type="date" name="need_date"></div>
        <div class="field"><label>Who needs it</label><input type="text" name="needed_by" value="${esc(myName())}"></div>
        <div class="field"><label>Priority</label><select name="priority"><option>normal</option><option>high</option><option>low</option></select></div>
        <div class="field wide"><label>Link</label><input type="url" name="url" value="${esc(pre ? pre.url : "")}" placeholder="https://"></div>
        <input type="hidden" name="item_id" value="${pre ? pre.id : ""}">
        <div id="sim" class="wide"></div><div class="wide"><button class="primary">Add to the wish list</button></div></form>
      ${vendorList()}<datalist id="robotlist">${robots.map((r) => `<option value="${esc(r.name)}">`).join("")}</datalist></details>
    ${howTo}
    <div class="seg">${["open", "ordered", "all"].map((x) => `<button class="${show === x ? "primary" : ""}" data-show="${x}">${x === "ordered" ? "on an order" : x}</button>`).join("")}</div>
    <div class="seg"><span class="dim small" style="align-self:center">Sort:</span>${[["date", "date needed"], ["who", "who asked"], ["vendor", "vendor"]].map(([k, l]) =>
      `<button class="${sort === k ? "primary" : ""}" data-sort="${k}">${l}</button>`).join("")}</div>
    <div id="wl">${listHtml || `<p class="dim">Nothing here.</p>`}</div>
    <div class="panel orderbar" id="orderbar" ${canOrder ? "" : "hidden"}><div class="row"><b id="selinfo" class="grow">Tick wishes to order them</b>
      <input id="ovendor" type="text" list="vendors" placeholder="vendor" style="width:140px">
      <button id="mkorder" class="primary" disabled>Make these one order</button></div></div>`;
  if ($("#howto")) $("#howto").ontoggle = () => LS.set("wishHowTo", $("#howto").open);
  $$("[data-show]").forEach((x) => x.onclick = () => { LS.set("wishShow", x.dataset.show); wishes(); });
  $$("[data-sort]").forEach((x) => x.onclick = () => { LS.set("wishSort", x.dataset.sort); wishes(); });
  $("#csv").onclick = () => download("/api/export/wishes.csv", "gear2429_wishlist.csv");
  const f = $("#nw");
  let t = null;
  const check = () => { clearTimeout(t); t = setTimeout(async () => {
    const d = formData(f); if (!d.description && !d.sku) return;
    $("#sim").innerHTML = similarBox(await api(`/api/similar?name=${encodeURIComponent(d.description)}&sku=${encodeURIComponent(d.sku)}`)); }, 300); };
  f.description.addEventListener("input", check); f.sku.addEventListener("input", check); if (pre) check();
  f.onsubmit = async (e) => { e.preventDefault(); try { await post("/api/wishes", formData(f)); toast("on the wish list"); location.hash = "#wish"; wishes(); } catch (err) { fail(err); } };
  const picked = () => {
    const ws = list.filter((w) => sel.has(w.id)); $("#mkorder").disabled = !ws.length;
    $("#selinfo").textContent = ws.length ? `${ws.length} picked · ${money(ws.reduce((a, w) => a + w.total, 0))}` : "Tick wishes to order them";
    if (!ws.length) $("#ovendor").value = "";
    else if (!$("#ovendor").value) $("#ovendor").value = (ws.find((w) => w.vendor) || {}).vendor || "";
  };
  $$("[data-pick]").forEach((c) => c.onchange = () => { c.checked ? sel.add(+c.dataset.pick) : sel.delete(+c.dataset.pick); picked(); });
  $$("[data-pickall]").forEach((b) => b.onclick = () => {   // one vendor's open wishes, and only those: an order is for one vendor
    const g = groups[+b.dataset.pickall];
    sel.clear(); $$("[data-pick]").forEach((c) => { c.checked = false; });
    for (const w of g.ws.filter(pickable)) { sel.add(w.id); $(`[data-pick="${w.id}"]`).checked = true; }
    $("#ovendor").value = g.name; picked(); $("#orderbar").scrollIntoView({ block: "nearest", behavior: "smooth" });
  });
  $("#mkorder").onclick = async () => {
    try { const r = await post("/api/wishes/order", { ids: [...sel], vendor: $("#ovendor").value }); location.hash = "#order/" + r.id; } catch (e) { fail(e); }
  };
  $$("[data-edit]").forEach((x) => x.onclick = () => editWish(list.find((w) => w.id === +x.dataset.edit)));
}

function wishTabs(cur) {
  return `<div class="seg">${[["", "Wishes"], ["onorder", "On order"], ["past", "Past orders & invoices"], ["bought", "Purchased items"]].map(([k, l]) =>
    `<a href="#wish${k ? "/" + k : ""}"><button class="${cur === k ? "primary" : ""}">${l}</button></a>`).join("")}</div>`;
}
// On order: requested > approved > ordered > shipped.  Past orders: received or cancelled, with their invoices; receipts with no order.
async function wishOrders(which) {
  const [all, docs] = await Promise.all([api("/api/orders"), which === "past" ? api(`/api/docs?q=${encodeURIComponent(LS.get("docQ", ""))}`) : Promise.resolve([])]);
  const open = ["requested", "approved", "ordered", "shipped"];
  const list = all.filter((o) => (which === "past") !== open.includes(o.status));
  const q = LS.get("docQ", "").toLowerCase();
  const shown = which === "past" && q ? list.filter((o) => `${o.vendor} ${o.reason} ${o.order_no} #${o.id}`.toLowerCase().includes(q)) : list;
  const loose = docs.filter((d) => !d.order_id);
  view().innerHTML = `<h1>Wish list</h1>${wishTabs(which)}
    ${which === "past" ? `<details class="panel admin-only addrec" ${LS.get("addRecOpen", false) ? "open" : ""}><summary><b>Add receipts or invoices</b>
      <span class="small dim">PDFs or photos; several at once is fine</span></summary>${uploadForm()}</details>` : ""}
    ${which === "past" ? `<div class="row" style="margin-bottom:10px"><input id="dq" type="search" class="grow" placeholder="vendor, order #, what it was…" value="${esc(LS.get("docQ", ""))}">
      <button id="exo" class="admin-only">Orders CSV</button></div>` : ""}
    ${shown.map((o) => `<a class="card" href="#order/${o.id}" style="display:block;color:inherit"><div class="row"><span class="t">#${o.id} ${esc(o.vendor)}</span>${statusFlag(o.status)}
      <b style="margin-left:auto">${money(o.total)}</b></div><div class="small dim">${o.lines} line${o.lines === 1 ? "" : "s"} · ${esc(o.reason || o.robot || "")} ·
      ${esc(o.requested_by || "")} ${day(o.created)}${o.docs ? ` · 📎 ${o.docs} invoice${o.docs === 1 ? "" : "s"}` : ""}</div></a>`).join("")
      || `<p class="dim">${which === "past" ? "No past orders yet." : "Nothing on order. The mentor turns wishes into orders."}</p>`}
    ${which === "past" ? `<h2>Receipts with no order</h2><div class="panel">${loose.map(docRow).join("") || `<p class="dim">None.</p>`}</div>` : ""}`;
  if ($("details.addrec")) $("details.addrec").addEventListener("toggle", (e) => LS.set("addRecOpen", e.target.open));
  if ($("#dq")) { let t = null; $("#dq").addEventListener("input", (e) => { clearTimeout(t); t = setTimeout(() => { LS.set("docQ", e.target.value); wishOrders(which); }, 400); }); }
  if ($("#exo")) $("#exo").onclick = () => download("/api/export/orders.csv", "gear2429_orders.csv");
  if ($("form.upl")) hookUpload($("form.upl"), () => wishOrders(which));
}
function editWish(w) {
  const card = $(`[data-w="${w.id}"]`);
  card.innerHTML = `<form class="form">
    <div class="field wide"><label>What</label><input type="text" name="description" value="${esc(w.description)}"></div>
    <div class="field wide"><label>For</label><input type="text" name="purpose" value="${esc(w.purpose)}"></div>
    <div class="field"><label>Qty</label><input type="number" inputmode="numeric" name="qty" min="1" value="${w.qty}"></div>
    <div class="field"><label>Price each</label><input type="number" inputmode="decimal" name="unit_price" step="0.01" min="0" value="${w.unit_price}"></div>
    <div class="field"><label>Part number</label><input type="text" name="sku" value="${esc(w.sku)}"></div>
    <div class="field"><label>Vendor</label><input type="text" name="vendor" list="vendors" value="${esc(w.vendor)}"></div>
    <div class="field"><label>Lead (days)</label><input type="number" inputmode="numeric" name="lead_days" min="0" value="${w.lead_days}"></div>
    <div class="field"><label>Needed by</label><input type="date" name="need_date" value="${esc(w.need_date)}"></div>
    <div class="field"><label>Who needs it</label><input type="text" name="needed_by" value="${esc(w.needed_by)}"></div>
    <div class="field"><label>Priority</label><select name="priority">${["normal", "high", "low"].map((p) => `<option ${p === w.priority ? "selected" : ""}>${p}</option>`).join("")}</select></div>
    <div class="row wide"><button class="primary">Save</button><button type="button" data-drop>${w.dropped ? "Bring back" : "Not needed any more"}</button>
      <button type="button" data-del class="danger">Delete</button><button type="button" data-cancel>Cancel</button></div></form>`;
  const f = $("form", card);
  f.onsubmit = async (e) => { e.preventDefault(); try { await post("/api/wishes/" + w.id, formData(f), "PATCH"); wishes(); } catch (err) { fail(err); } };
  $("[data-drop]", f).onclick = async () => { try { await post("/api/wishes/" + w.id, { dropped: !w.dropped }, "PATCH"); wishes(); } catch (err) { fail(err); } };
  $("[data-del]", f).onclick = async () => { if (!confirm("Delete this wish?")) return; try { await api("/api/wishes/" + w.id, { method: "DELETE" }); wishes(); } catch (err) { fail(err); } };
  $("[data-cancel]", f).onclick = () => wishes();
}

// ------------------------------------------------------------------------------------------------------------------ orders
function uploadForm(orderId = "", vendor = "") {
  return `<form class="upl form" style="margin-top:8px">
    <div class="field wide"><label>Files (PDFs, or photos of receipts)</label><input type="file" name="file" accept="application/pdf,image/*" multiple required></div>
    <p class="small dim wide" style="margin:0">Leave vendor, date and amount blank: they are read from each file, with every item on it
      (see <a href="#wish/bought">Purchased items</a>). Fill them in only to override.</p>
    <div class="field"><label>Kind</label><select name="kind">${CFG.doc_kinds.map((k) => `<option ${k === (orderId ? "invoice" : "receipt") ? "selected" : ""}>${k}</option>`).join("")}</select></div>
    <div class="field"><label>Vendor</label><input type="text" name="vendor" list="vendors" value="${esc(vendor)}" placeholder="read from the file"></div>
    <div class="field"><label>Date</label><input type="date" name="doc_date"></div>
    <div class="field"><label>Amount ($)</label><input type="number" inputmode="decimal" step="0.01" min="0" name="amount" placeholder="read from the file"></div>
    <div class="field wide"><label>What it is</label><input type="text" name="title" placeholder="zip ties and tape for CAGLE"></div>
    <input type="hidden" name="order_id" value="${orderId}">
    <div class="wide"><button class="primary">Upload</button></div></form>${vendorList()}`;
}
function hookUpload(form, done) {
  form.onsubmit = async (e) => {
    e.preventDefault();
    const files = [...form.file.files]; if (!files.length) return toast("pick a file");
    const big = files.filter((f) => f.size > CFG.max_upload_mb * 1024 * 1024);
    if (big.length) return toast(`over ${CFG.max_upload_mb} MB: ${big.map((f) => f.name).join(", ")}`, 5000);
    const btn = form.querySelector("button.primary"); btn.disabled = true;
    let ok = 0;
    for (const f of files) {
      const fd = new FormData(form); fd.set("file", f);
      btn.textContent = `Uploading ${ok + 1} of ${files.length}…`;
      try { await api("/api/docs", { method: "POST", body: fd }); ok++; } catch (err) { fail(new Error(`${f.name}: ${err.message}`)); }
    }
    btn.disabled = false; btn.textContent = "Upload";
    if (ok) { toast(`saved ${ok}; reading the items off ${ok === 1 ? "it" : "them"}…`, 3500); done(); }
  };
}
const READ_FLAG = { queued: ["", "reading…"], check: ["", "check the items"], none: ["bad", "no items found"], failed: ["bad", "could not read"] };
const readFlag = (d) => d.read_status === "done" || d.read_status === "edited"
  ? `<a href="#doc/${d.id}" class="small">${d.lines} item${d.lines === 1 ? "" : "s"}</a>`
  : READ_FLAG[d.read_status] ? `<a href="#doc/${d.id}"><span class="flag ${READ_FLAG[d.read_status][0]}">${READ_FLAG[d.read_status][1]}</span></a>` : "";
const docRow = (d) => `<div class="checkrow"><div><a href="#doc/${d.id}"><b>${esc(d.title || d.filename)}</b></a> ${readFlag(d)}
  <div class="small dim">${esc(d.kind)} · ${esc(d.vendor || d.order_vendor || "")} · ${esc(d.doc_date || day(d.ts))}${d.amount ? ` · ${money(d.amount)}` : ""}
  ${d.order_id ? ` · <a href="#order/${d.order_id}">order #${d.order_id}</a>` : ""} · ${esc(d.buyer || d.who)}</div></div>
  <a href="${esc(d.link)}" target="_blank" rel="noopener"><button>Open</button></a></div>`;

// Purchased items: every line read off every invoice and receipt, searchable.
async function bought() {
  const [rows0, st] = await Promise.all([api(`/api/purchases?q=${encodeURIComponent(LS.get("boughtQ", ""))}`), api("/api/docs/reading")]);
  let rows = rows0;
  const draw = () => {
    const sum = rows.reduce((s, r) => s + (r.total || 0), 0);
    $("#bbody").innerHTML = `<p class="small dim">${rows.length} line${rows.length === 1 ? "" : "s"} · ${money(sum)}</p>
      <div class="scrollx"><table class="bought"><tr><th>Date</th><th>Vendor</th><th>Part no.</th><th>What</th><th class="num">Qty</th><th class="num">Each</th>
        <th class="num">Total</th><th>Bought by</th></tr>
      ${rows.map((r) => `<tr><td class="nowrap">${esc(r.date)}</td><td>${esc(r.vendor)}</td><td class="sku">${r.item_id ? `<a href="#item/${r.item_id}">${esc(r.sku)}</a>` : esc(r.sku)}</td>
        <td><a href="#doc/${r.doc_id}">${esc(r.description)}</a></td><td class="num">${esc(+r.qty)}</td><td class="num">${money(r.unit_price)}</td>
        <td class="num">${money(r.total)}</td><td>${esc(r.buyer)}</td></tr>`).join("")}</table></div>
      ${rows.length ? "" : `<p class="dim">${LS.get("boughtQ", "") ? "Nothing matches." : "Nothing read yet. Upload receipts and invoices under Past orders & invoices."}</p>`}`;
  };
  view().innerHTML = `<h1>Wish list</h1>${wishTabs("bought")}
    <div class="row" style="margin-bottom:6px"><input id="bq" type="search" class="grow" placeholder="part number, item, vendor, who, 2026-03…" value="${esc(LS.get("boughtQ", ""))}">
      <button id="bcsv">Spreadsheet</button><button id="ball" class="admin-only">Read all documents</button></div>
    <p class="small dim" id="bwait">${st.waiting ? `Reading ${st.waiting} document${st.waiting === 1 ? "" : "s"}… (photos take a few seconds each)` : ""}</p>
    <div id="bbody"></div>`;
  draw();
  let tm = null;
  $("#bq").addEventListener("input", (e) => { clearTimeout(tm); tm = setTimeout(async () => { LS.set("boughtQ", e.target.value);
    rows = await api(`/api/purchases?q=${encodeURIComponent(e.target.value)}`); draw(); }, 300); });
  $("#bcsv").onclick = () => download(`/api/export/purchases.csv?q=${encodeURIComponent(LS.get("boughtQ", ""))}`, `gear2429_purchased_${today()}.csv`);
  $("#ball").onclick = async () => {
    try { const r = await post("/api/docs/read-all", {}); toast(r.queued ? `reading ${r.queued} document${r.queued === 1 ? "" : "s"}` : "every document is read already"); bought(); }
    catch (e) { fail(e); }
  };
  if (st.waiting) setTimeout(() => { if (location.hash === "#wish/bought") bought(); }, 4000);
}

// One invoice or receipt: what was read off it, which the mentor can correct (then it is never overwritten by a new reading).
async function docPage(id) {
  const r = await api(`/api/docs/${id}/lines`);
  const d = r.doc, admin = LEVEL === "admin";
  let lines = r.lines.map((l) => ({ ...l }));
  const status = { queued: "Reading it now…", done: "Read automatically.", check: d.read_note, none: "No items were found on it.",
    failed: d.read_note, edited: "Corrected by hand.", "": "Not read yet." }[d.read_status] ?? "";
  function draw() {
    const sum = lines.reduce((s, l) => s + (+l.total || (+l.qty || 0) * (+l.unit_price || 0)), 0);
    view().innerHTML = `<div class="panel"><h1 style="margin-bottom:4px">${esc(d.title || d.filename)}</h1>
      <div class="kv"><span>Vendor</span><span>${esc(d.vendor || "–")}</span><span>Date</span><span>${esc(d.doc_date || day(d.ts))}</span>
        <span>Order no.</span><span>${esc(d.order_no || "–")}${d.order_id ? ` · <a href="#order/${d.order_id}">our order #${d.order_id}</a>` : ""}</span>
        <span>Amount</span><span>${d.amount ? money(d.amount) : "–"}</span><span>Bought by</span><span>${admin ? `<input id="buyer" type="text" value="${esc(d.buyer || d.who)}" style="width:180px">` : esc(d.buyer || d.who)}</span>
        <span>File</span><span><a href="${esc(d.link)}" target="_blank" rel="noopener">${esc(d.filename)}</a> <span class="dim small">${esc(d.kind)}</span></span></div>
      <p class="small ${d.read_status === "check" || d.read_status === "failed" || d.read_status === "none" ? "warnt" : "dim"}">${esc(status)}${d.read_how === "ocr" ? " (read from the picture: check the numbers)" : ""}</p></div>
      <div class="panel"><h2 style="margin-top:0">Items <span class="dim small">${lines.length} · ${money(sum)}</span></h2>
      ${admin ? `<div class="scrollx"><table class="lines"><tr><th>Part no.</th><th>What</th><th class="num">Qty</th><th class="num">Each</th><th class="num">Total</th><th></th></tr>
        ${lines.map((l, k) => `<tr><td><input data-k="${k}" data-f="sku" value="${esc(l.sku)}" style="width:120px"></td>
          <td><input data-k="${k}" data-f="description" value="${esc(l.description)}" style="width:100%;min-width:200px"></td>
          <td><input data-k="${k}" data-f="qty" type="number" step="any" min="0" value="${esc(+l.qty)}" style="width:70px"></td>
          <td><input data-k="${k}" data-f="unit_price" type="number" step="0.01" min="0" value="${esc(+l.unit_price)}" style="width:90px"></td>
          <td><input data-k="${k}" data-f="total" type="number" step="0.01" min="0" value="${esc(+l.total)}" style="width:90px"></td>
          <td><button class="link" data-del="${k}" title="remove">✕</button></td></tr>`).join("")}</table></div>
        <div class="row" style="margin-top:10px"><button id="addl">Add a line</button><button id="savel" class="primary">Save</button>
          <button id="again">Read it again</button></div>`
      : `<table><tr><th>Part no.</th><th>What</th><th class="num">Qty</th><th class="num">Each</th><th class="num">Total</th></tr>
        ${lines.map((l) => `<tr><td class="sku">${esc(l.sku)}</td><td>${esc(l.description)}</td><td class="num">${esc(+l.qty)}</td>
          <td class="num">${money(l.unit_price)}</td><td class="num">${money(l.total)}</td></tr>`).join("") || `<tr><td colspan="5" class="dim">None.</td></tr>`}</table>`}</div>`;
    if (!admin) return;
    $$("input[data-k]").forEach((x) => x.onchange = () => {
      const l = lines[+x.dataset.k], f = x.dataset.f;
      l[f] = f === "sku" || f === "description" ? x.value : +x.value;
      if (f === "qty" || f === "unit_price") l.total = Math.round((+l.qty || 0) * (+l.unit_price || 0) * 100) / 100;
      draw();
    });
    $$("[data-del]").forEach((x) => x.onclick = () => { lines.splice(+x.dataset.del, 1); draw(); });
    $("#addl").onclick = () => { lines.push({ sku: "", description: "", qty: 1, unit_price: 0, total: 0 }); draw(); };
    $("#savel").onclick = async () => {
      try { await api(`/api/docs/${id}/lines`, { method: "PUT", body: JSON.stringify({ lines, buyer: $("#buyer").value }) }); toast("saved"); docPage(id); }
      catch (e) { fail(e); }
    };
    $("#again").onclick = async () => {
      if (d.read_status === "edited" && !confirm("Read it again? Your corrections to its items are replaced.")) return;
      try { await post(`/api/docs/${id}/read`, {}); toast("reading…"); setTimeout(() => docPage(id), 2500); } catch (e) { fail(e); }
    };
  }
  draw();
  if (d.read_status === "queued") setTimeout(() => { if (location.hash === "#doc/" + id) docPage(id); }, 3000);
}

async function orderPage(id) {
  const [o, bins] = await Promise.all([api("/api/orders/" + id), api("/api/bins")]);
  const flow = CFG.order_flow, at = flow.indexOf(o.status), me = myName();
  const step = (s, i) => `<span class="${o.status === "cancelled" ? "" : i < at ? "done" : i === at ? "now" : ""}">${s}</span>`;
  const can = (s) => (s === "approved" || s === "ordered" ? LEVEL === "admin" : true);
  const next = { requested: ["approved"], approved: ["ordered"], ordered: ["shipped"], shipped: [] }[o.status] || [];
  const left = o.items.reduce((a, l) => a + l.qty - l.received, 0);
  view().innerHTML = `
    <p class="small"><a href="#wish/${["received", "cancelled"].includes(o.status) ? "past" : "onorder"}">‹ Wish list</a></p>
    <h1>Order #${o.id} · ${esc(o.vendor)} ${statusFlag(o.status)}</h1>
    <div class="steps">${flow.map(step).join("")}${o.status === "cancelled" ? `<span class="now">cancelled</span>` : ""}</div>
    <div class="grid"><div class="panel"><div class="kv">
      <span>Asked by</span><span>${esc(o.requested_by || "?")} · ${when(o.created)}</span><span>For</span><span>${esc(o.robot || "general / spares")}</span>
      <span>Why</span><span>${esc(o.reason || "–")}</span>${o.wishes.length ? `<span>Wishes</span><span>${o.wishes.map((w) => esc(w.who)).join(", ")}</span>` : ""}
      <span>Vendor order no.</span><span>${esc(o.order_no || "–")}</span><span>Tracking</span><span>${esc(o.tracking || "–")}</span>
      <span>Lines</span><span>${money(o.subtotal)}</span><span>Shipping + tax</span><span>${money(o.shipping + o.tax)}</span><span>Total</span><b>${money(o.total)}</b></div>
      <div class="row" style="margin-top:10px">
        ${next.map((s) => `<button class="primary" data-st="${s}" ${can(s) ? "" : "disabled title='needs the admin code'"}>Mark ${s}</button>`).join("")}
        ${["requested", "approved"].includes(o.status) && (LEVEL === "admin" || o.requested_by === me) ? `<button class="danger" data-st="cancelled">Cancel</button>` : ""}
        ${o.status === "ordered" || o.status === "shipped" ? `<button id="rcvbtn" class="primary">It arrived…</button>` : ""}</div></div>
      <div class="panel"><form id="meta" class="form">
        <div class="field"><label>Tracking number</label><input type="text" name="tracking" value="${esc(o.tracking)}"></div>
        <div class="field"><label>Why</label><input type="text" name="reason" value="${esc(o.reason)}"></div>
        ${LEVEL === "admin" ? `<div class="field"><label>Vendor order no.</label><input type="text" name="order_no" value="${esc(o.order_no)}"></div>
          <div class="field"><label>Shipping ($)</label><input type="number" inputmode="decimal" step="0.01" min="0" name="shipping" value="${o.shipping}"></div>
          <div class="field"><label>Tax ($)</label><input type="number" inputmode="decimal" step="0.01" min="0" name="tax" value="${o.tax}"></div>` : ""}
        <div><button>Save</button></div></form></div></div>
    <div class="panel scroll"><table><tr><th>What</th><th class="num">Qty</th><th class="num">Arrived</th><th class="num">Each</th><th class="num hide-sm">Line</th><th></th></tr>
      ${o.items.map((l) => `<tr><td>${l.item_id ? `<a href="#item/${l.item_id}">${esc(l.description)}</a>` : esc(l.description)}
        <div class="dim small">${skuLink({ ...l, vendor: l.vendor || o.vendor }) || (partUrl(l) ? `<a href="${esc(partUrl(l))}" target="_blank" rel="noopener">vendor page&#8599;</a>` : "")}${l.item_id ? "" : " · joins the catalog when it arrives"}</div></td>
        <td class="num">${l.qty}</td><td class="num">${l.received || ""}</td><td class="num">${money(l.unit_price)}</td><td class="num hide-sm">${money(l.qty * l.unit_price)}</td>
        <td>${["requested", "approved"].includes(o.status) ? `<button data-dl="${l.id}">✕</button>` : ""}</td></tr>`).join("")}</table>
      ${["requested", "approved"].includes(o.status) ? `<div class="row" style="margin-top:8px"><input id="addl" type="search" class="grow" placeholder="add from the catalog…"></div>` : ""}</div>
    <form id="rcv" class="panel" hidden><h2 style="margin-top:0">What arrived, and which bin it went into</h2>
      ${o.items.filter((l) => l.qty > l.received).map((l) => `<div class="row" style="margin:6px 0"><span class="grow">${esc(l.description)}</span>
        <input type="number" inputmode="numeric" min="0" max="${l.qty - l.received}" value="${l.qty - l.received}" data-line="${l.id}" style="width:70px">
        <input type="text" list="binlist" placeholder="bin" data-bin="${l.id}" style="width:110px" autocapitalize="characters"></div>`).join("")}
      ${binList(bins)}<button class="primary">Put them away (${left} still to come)</button></form>
    <div class="panel"><h2 style="margin-top:0">Invoices, receipts, packing slips</h2>${o.documents.map(docRow).join("") || `<p class="dim">None yet.</p>`}
      <details class="admin-only"><summary>Attach one</summary>${uploadForm(o.id, o.vendor)}</details></div>
    <div class="panel"><h2 style="margin-top:0">History</h2><table>${o.history.slice().reverse().map((h) => `<tr><td class="dim small">${when(h.ts)}</td><td>${esc(h.who)}</td><td>${esc(h.what)}</td></tr>`).join("")}</table>
      ${LEVEL === "admin" ? `<button id="delo" class="danger" style="margin-top:8px">Delete this order</button>` : ""}</div>`;
  const reload = () => orderPage(id);
  $$("button[data-st]").forEach((b) => b.onclick = async () => { try { await post(`/api/orders/${o.id}/status`, { status: b.dataset.st }); reload(); } catch (e) { fail(e); } });
  $("#meta").onsubmit = async (e) => { e.preventDefault(); try { await post("/api/orders/" + o.id, formData(e.target), "PATCH"); toast("saved"); reload(); } catch (err) { fail(err); } };
  $$("button[data-dl]").forEach((b) => b.onclick = async () => { try { await api(`/api/orders/${o.id}/lines/${b.dataset.dl}`, { method: "DELETE" }); reload(); } catch (e) { fail(e); } });
  if ($("#addl")) picker($("#addl"), async (i) => {
    try { await post(`/api/orders/${o.id}/lines`, { item_id: i.id, qty: 1 }); reload(); }
    catch (e) { if (e.status === 409 && confirm(e.message + "\n\nAdd it anyway?")) { await post(`/api/orders/${o.id}/lines`, { item_id: i.id, qty: 1, confirm: true }); reload(); } else if (e.status !== 409) fail(e); }
  });
  if ($("#rcvbtn")) $("#rcvbtn").onclick = async () => {
    const form = $("#rcv"); form.hidden = false; form.scrollIntoView({ behavior: "smooth" });
    for (const l of o.items.filter((x) => x.item_id && x.qty > x.received)) {          // suggest the bin it already lives in
      const it = await api("/api/items/" + l.item_id); const where = it.stock.find((s) => s.qty > 0) || it.stock[0];
      const inp = $(`[data-bin="${l.id}"]`); if (where && inp && !inp.value) inp.value = where.code;
    }
  };
  $("#rcv").onsubmit = async (e) => {
    e.preventDefault();
    const got = $$("[data-line]").map((inp) => ({ line_id: +inp.dataset.line, qty: +inp.value, bin: $(`[data-bin="${inp.dataset.line}"]`).value.trim() })).filter((g) => g.qty > 0);
    if (got.some((g) => !g.bin)) return toast("give every arrived line a bin");
    try { const r = await post(`/api/orders/${o.id}/receive`, { lines: got }); toast(r.status === "received" ? "all in: received" : "put away"); reload(); } catch (err) { fail(err); }
  };
  if ($("form.upl")) hookUpload($("form.upl"), reload);
  if ($("#delo")) $("#delo").onclick = async () => { if (!confirm("Delete order #" + o.id + "?")) return;
    try { await api("/api/orders/" + o.id, { method: "DELETE" }); location.hash = "#wish/onorder"; } catch (e) { fail(e); } };
}

// ------------------------------------------------------------------------------------------------------------------ invoices & receipts
// ------------------------------------------------------------------------------------------------------------------ robots
async function robots() {
  const list = await api("/api/robots");
  view().innerHTML = `<h1>Robots</h1>
    <p class="dim">Optional, for build season. Add a robot, then on each part's page say how many the robot carries (and in which
      subsystem). The part's page then shows what is on a robot, not spare; a robot marked retired stops counting.</p>
    <div class="panel"><table>${list.map((r) => `<tr><td><a href="#robot/${r.id}"><b>${esc(r.name)}</b></a> <span class="dim small">${esc(r.season)}</span>
      ${r.active ? "" : `<span class="flag">retired</span>`}</td><td class="num">${r.lines} parts</td><td class="num">${money(r.value)}</td></tr>`).join("") || `<tr><td class="dim">No robots yet.</td></tr>`}</table>
    <form id="nr" class="row" style="margin-top:10px"><input type="text" name="name" placeholder="2026 comp bot (SystemCore)" class="grow">
      <input type="text" name="season" placeholder="season" style="width:90px"><button>Add robot</button></form></div>`;
  $("#nr").onsubmit = async (e) => { e.preventDefault(); try { const r = await post("/api/robots", formData(e.target)); location.hash = "#robot/" + r.id; } catch (err) { fail(err); } };
}
async function robotPage(id) {
  const r = await api("/api/robots/" + id);
  const subs = {};
  r.bom.forEach((l) => (subs[l.subsystem || "(general)"] ||= []).push(l));
  view().innerHTML = `<h1>${esc(r.name)} <span class="dim small">${esc(r.season)}</span>${r.active ? "" : `<span class="flag">retired</span>`}</h1>
    <p class="dim small">What this robot uses. Spares = how many more are in stock beyond what is on the robot.</p>
    ${Object.entries(subs).map(([s, ls]) => `<div class="panel"><h2 style="margin-top:0">${esc(s)}</h2><table><tr><th>Part</th><th class="num">On robot</th><th class="num">Spares</th><th class="num hide-sm">On order</th><th></th></tr>
      ${ls.map((l) => `<tr class="${l.total === 0 ? "low" : ""}"><td>${swatch(l.color)}<a href="#item/${l.id}">${esc(l.name)}</a> <span class="dim small">${skuLink(l)}</span></td>
        <td class="num">${l.used}</td><td class="num">${stockText(l)}</td><td class="num hide-sm">${l.on_order || ""}</td>
        <td><button data-rm="${l.id}" data-sub="${esc(l.subsystem)}">✕</button></td></tr>`).join("")}</table></div>`).join("") || `<p class="dim">No parts listed yet.</p>`}
    <div class="panel"><h2 style="margin-top:0">Add a part</h2><div class="row"><input id="pick" type="search" class="grow" placeholder="search the catalog">
      <input id="sub" type="text" placeholder="subsystem" style="width:140px"><input id="n" type="number" inputmode="numeric" min="1" value="1" style="width:70px"></div>
      <div class="row" style="margin-top:10px"><label class="small"><input id="act" type="checkbox" ${r.active ? "checked" : ""}> active (its parts count as in use)</label></div></div>`;
  const reload = () => robotPage(id);
  picker($("#pick"), async (i) => { try { await post(`/api/robots/${id}/bom`, { item_id: i.id, qty: +$("#n").value || 1, subsystem: $("#sub").value }); reload(); } catch (e) { fail(e); } }, "&kind=part");
  $$("button[data-rm]").forEach((b) => b.onclick = async () => { try { await post(`/api/robots/${id}/bom`, { item_id: +b.dataset.rm, qty: 0, subsystem: b.dataset.sub }); reload(); } catch (e) { fail(e); } });
  $("#act").onchange = async (e) => { try { await post("/api/robots/" + id, { active: e.target.checked }, "PATCH"); reload(); } catch (err) { fail(err); } };
}

// ------------------------------------------------------------------------------------------------------------------ pit
let TRIP = null;
async function pit() {
  const { trips, active } = await api("/api/trips");
  TRIP = active ? await api("/api/trips/" + active.id) : null;
  if (!TRIP) {
    const travel = (await api("/api/bins")).filter((b) => b.travels);
    view().innerHTML = `<h1>Pit</h1><div class="panel">
      <p>Going to an event: start a trip. Its packing list is every bin marked <b>goes to events</b> (${travel.length} now), grouped by travel crate,
      plus the tools and parts marked <b>bring to events</b> that are not in one of those bins.</p>
      <form id="nt" class="row"><input type="text" name="name" class="grow" placeholder="2026 CAGLE"><button class="primary">Start packing</button></form></div>
      ${trips.length ? `<div class="panel"><h2 style="margin-top:0">Past trips</h2><table>${trips.map((t) => `<tr><td>${esc(t.name)}</td><td class="dim small">${day(t.created)}</td>
        <td class="num">${t.packed} packed · ${t.back} back</td></tr>`).join("")}</table></div>` : ""}`;
    $("#nt").onsubmit = async (e) => { e.preventDefault(); try { await post("/api/trips", formData(e.target)); pit(); } catch (err) { fail(err); } };
    return;
  }
  const t = TRIP, flow = CFG.trip_flow, at = flow.indexOf(t.status), unp = t.status === "unpacking";
  const crates = {};
  t.bins.forEach((b) => (crates[b.crate ? `${b.crate} ${b.crate_name || ""}` : "(no crate)"] ||= []).push(b));
  const done = (x) => (unp ? x.back_at : x.packed_at);
  const packed = t.bins.filter((b) => b.packed_at).length + t.items.filter((i) => i.packed_at).length;
  const back = t.bins.filter((b) => b.back_at).length + t.items.filter((i) => i.back_at).length;
  const all = t.bins.length + t.items.length;
  const active2 = ["packing", "unpacking"].includes(t.status);
  const nextBtn = { packing: ["away", "Everything is packed: leave"], away: ["unpacking", "Home again: unpack"], unpacking: ["closed", "All put away: close"] }[t.status];
  const tog = (attr, x) => (active2 && (!unp || x.packed_at) ? `<button ${attr}>${done(x) ? "undo" : "✓"}</button>` : "");
  view().innerHTML = `<h1>${esc(t.name)}</h1>
    <div class="steps">${flow.map((s, i) => `<span class="${i < at ? "done" : i === at ? "now" : ""}">${s}</span>`).join("")}</div>
    <div class="panel"><div class="row"><b>${unp ? `${back} / ${packed} back` : `${packed} / ${all} packed`}</b>
      ${active2 ? `<button class="primary" id="scanall">Scan bins</button>` : ""}${nextBtn ? `<button id="nextst" style="margin-left:auto">${nextBtn[1]}</button>` : ""}</div>
      <div class="bar" style="margin-top:8px"><i style="width:${unp ? (packed ? (back / packed) * 100 : 0) : (all ? (packed / all) * 100 : 0)}%"></i></div>
      <p class="dim small">${t.status === "packing" ? "Scan each bin's label as it goes into its crate (a bin not on the list joins it). Tick tools and loose parts below."
        : t.status === "away" ? "At the event: take things from the pit bins as usual (open a bin by its label)."
        : unp ? "Scan each bin back onto its shelf and tick each tool. What is left unticked has not come back." : ""}</p></div>
    ${t.items.length ? `<div class="panel crate"><h2 style="margin-top:0">Tools &amp; loose parts <span class="dim small">${t.items.filter(done).length}/${unp ? t.items.filter((i) => i.packed_at).length : t.items.length}</span></h2>
      ${t.items.map((i) => `<div class="checkrow"><div><span class="check">${done(i) ? "✅" : unp && !i.packed_at ? "–" : "○"}</span>
        ${swatch(i.color)}<a href="#item/${i.id}">${esc(i.name)}</a> ${kindPill(i.kind)}
        <div class="dim small">${i.track === "level" ? "bring some" : `bring ${i.short}${i.in_bins ? ` more (${i.in_bins} in packed bins)` : ""}`}${i.where_now ? ` · now in ${esc(i.where_now)}` : ""}
        ${done(i) ? " · " + esc((unp ? i.back_by : i.packed_by) || "") : ""}</div></div>${tog(`data-item="${i.id}"`, i)}</div>`).join("")}</div>` : ""}
    ${Object.entries(crates).map(([c, bs]) => `<div class="panel crate"><h2 style="margin-top:0">${esc(c)} <span class="dim small">${bs.filter(done).length}/${bs.length}</span></h2>
      ${bs.map((b) => `<div class="checkrow"><div><span class="check">${done(b) ? "✅" : unp && !b.packed_at ? "–" : "○"}</span>
        ${swatch(b.color)}<a href="#bin/${esc(b.code)}"><b>${esc(b.code)}</b></a> ${esc(b.name)}
        <div class="dim small">${esc(b.category || "")}${done(b) ? " · " + esc((unp ? b.back_by : b.packed_by) || "") : ""}</div></div>
        <div>${tog(`data-tog="${esc(b.code)}"`, b)}${t.status === "packing" && !b.packed_at ? `<button data-drop="${esc(b.code)}" title="not this time">✕</button>` : ""}</div></div>`).join("")}</div>`).join("")}`;
  $$("button[data-tog]").forEach((b) => b.onclick = async () => {
    const row = t.bins.find((x) => x.code === b.dataset.tog);
    try { await post(`/api/trips/${t.id}/scan`, { bin: b.dataset.tog, undo: !!done(row) }); pit(); } catch (e) { fail(e); }
  });
  $$("button[data-item]").forEach((b) => b.onclick = async () => {
    const row = t.items.find((x) => x.id === +b.dataset.item);
    try { await post(`/api/trips/${t.id}/item`, { item_id: row.id, undo: !!done(row) }); pit(); } catch (e) { fail(e); }
  });
  $$("button[data-drop]").forEach((b) => b.onclick = async () => { try { await api(`/api/trips/${t.id}/bins/${encodeURIComponent(b.dataset.drop)}`, { method: "DELETE" }); pit(); } catch (e) { fail(e); } });
  if ($("#nextst")) $("#nextst").onclick = async () => {
    const missing = t.status === "packing" ? all - packed : unp ? packed - back : 0;
    if (missing && !confirm(`${missing} not ticked yet. Go on anyway?`)) return;
    try { await post(`/api/trips/${t.id}/status`, { status: nextBtn[0] }); pit(); } catch (e) { fail(e); }
  };
  if ($("#scanall")) $("#scanall").onclick = () => openScanner(true);
}

// ------------------------------------------------------------------------------------------------------------------ labels
async function labels(kind, code) {
  const [bs, cs] = await Promise.all([api("/api/bins"), api("/api/crates")]);
  let pick = LS.get("labelPick", null);
  if (kind === "bin" || kind === "crate") pick = { [kind + ":" + code.toUpperCase()]: true };
  else if (!pick) pick = Object.fromEntries(bs.filter((b) => b.label_stale).map((b) => ["bin:" + b.code, true]));
  const extraItem = kind === "item" ? await api("/api/items/" + code) : null;
  const host = (CFG.public_url || location.origin).replace(/^https?:\/\//, "").replace(/\/$/, "");
  const label = (k, key, big, name, cat, color, meta) => `<div class="label"><img src="/qr/${k}/${encodeURIComponent(key)}.svg" alt="">
    <div class="lt"><div class="lbrand"><img src="/static/blockhead-96.png" alt=""><span>Gear<b>2429</b></span></div><div class="lcode">${esc(big)}</div><div class="lname">${esc(name)}</div>
    ${cat ? `<span class="lcat" style="background:${esc(color || "#555")}">${esc(cat)}</span>` : ""}<div class="lmeta">${esc(meta)}</div><div class="lurl">${esc(host)}</div></div></div>`;
  const chosenBins = () => bs.filter((b) => pick["bin:" + b.code]);
  function sheet() {
    const out = [];
    chosenBins().forEach((b) => out.push(label("bin", b.uid, b.code, b.name, b.category, b.color, [b.spot, b.travels ? "travels" + (b.crate ? " · " + b.crate : "") : ""].filter(Boolean).join(" · "))));
    cs.filter((c) => pick["crate:" + c.code]).forEach((c) => out.push(label("crate", c.code, c.code, c.name || "travel crate", "travel crate", "#1f6feb", `${c.bins} bins`)));
    if (extraItem) out.push(label("item", String(extraItem.id), extraItem.kind === "tool" ? "TOOL" : "PART", extraItem.name, extraItem.category, extraItem.color, `${extraItem.vendor} ${extraItem.sku}`));
    return out.join("") || `<p class="dim">Tick what to print.</p>`;
  }
  const stale = bs.filter((b) => b.label_stale);
  view().innerHTML = `<div class="noprint"><h1>Labels<span class="row"><button id="ptouch" title="Pictures for the Brother PT-D600 (24 mm tape)">Label maker pictures</button><button class="primary" id="print">Print</button></span></h1>
    <p class="dim small">A bin's QR holds its permanent id, so renaming, re-coding or moving a bin never breaks the label already on it: reprint only to update the
    printed text. Print 2 across (about 4 × 2 in) on label stock or plain paper. For the Brother PT-D600, <b>Label maker pictures</b> downloads the labels as pictures for 24 mm tape (up to 8 in a row, with cut marks): open one in P-touch Editor and print. ${CFG.public_url ? "" : "<b>Set PUBLIC_URL on the server</b>, or the QR codes point at the address this page was opened from."}</p>
    <div class="seg"><button id="stale">Out of date (${stale.length})</button><button id="all">All bins</button><button id="none">None</button></div>
    <details class="panel"><summary>Choose (<span id="cnt"></span> picked)</summary>
      ${bs.map((b) => `<label class="small" style="display:inline-block;width:250px;padding:4px 0"><input type="checkbox" data-k="bin:${esc(b.code)}" ${pick["bin:" + b.code] ? "checked" : ""}> ${esc(b.code)} ${esc(b.name)}${b.label_stale ? " ⚠" : ""}</label>`).join("")}
      <hr>${cs.map((c) => `<label class="small" style="display:inline-block;width:250px;padding:4px 0"><input type="checkbox" data-k="crate:${esc(c.code)}" ${pick["crate:" + c.code] ? "checked" : ""}> crate ${esc(c.code)} ${esc(c.name)}</label>`).join("")}
    </details></div><div class="labels" id="sheet">${sheet()}</div>`;
  const redraw = () => { LS.set("labelPick", pick); $("#sheet").innerHTML = sheet(); $("#cnt").textContent = Object.values(pick).filter(Boolean).length + (extraItem ? 1 : 0);
    $$("input[data-k]").forEach((c) => c.checked = !!pick[c.dataset.k]); };
  $$("input[data-k]").forEach((c) => c.onchange = () => { pick[c.dataset.k] = c.checked; redraw(); });
  $("#stale").onclick = () => { pick = Object.fromEntries(stale.map((b) => ["bin:" + b.code, true])); redraw(); };
  $("#all").onclick = () => { pick = Object.fromEntries(bs.map((b) => ["bin:" + b.code, true])); redraw(); };
  $("#none").onclick = () => { pick = {}; redraw(); };
  const markPrinted = async () => {
    const codes = chosenBins().map((b) => b.code);
    if (codes.length) { try { await post("/api/labels/printed", { bins: codes }); } catch (e) { /* printing still works */ } }
  };
  $("#print").onclick = async () => { await markPrinted(); window.print(); };
  // Brother PT-D600 (24 mm tape): the labels drawn as black-and-white pictures, several side by side with cut marks, ready to
  // drop into P-touch Editor and print as they are.
  $("#ptouch").onclick = async () => {
    const host = (CFG.public_url || location.origin).replace(/^https?:\/\//, "").replace(/\/$/, "");
    const list = [];
    chosenBins().forEach((b) => list.push({ qr: `/qr/bin/${b.uid}.svg`, big: b.code, name: b.name || b.category || "" }));
    cs.filter((c) => pick["crate:" + c.code]).forEach((c) => list.push({ qr: `/qr/crate/${c.code}.svg`, big: c.code, name: c.name || "travel crate" }));
    if (extraItem) list.push({ qr: `/qr/item/${extraItem.id}.svg`, big: extraItem.kind === "tool" ? "TOOL" : "PART", name: extraItem.name });
    if (!list.length) return toast("Tick what to print first");
    try {
      const files = await tapeImages(list, host);
      files.forEach((blob, k) => {
        const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob),
          download: `gear2429_tape_${today()}${files.length > 1 ? "_" + (k + 1) : ""}.png` });
        document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      });
      toast(`${list.length} label${list.length === 1 ? "" : "s"} in ${files.length} picture${files.length === 1 ? "" : "s"}`);
      await markPrinted();
    } catch (e) { fail(e); }
  };
  redraw();
}

// ------------------------------------------------------------------------------------------------------------------ tape labels
// One label: QR | logo Gear2429 / CODE / name / gear.frc2429.org, 18 mm tall (the printable height of 24 mm tape) and 64 mm long,
// drawn at 360 dpi in pure black and white (a thermal printer has no grey), with the dpi written into the PNG so P-touch Editor
// places it at its real size.
const TAPE = { dpi: 360, h: 18, w: 64, perImage: 8 };
const loadImg = (src) => new Promise((ok, bad) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => bad(new Error("could not load " + src)); i.src = src; });
async function tapeImages(list, host) {
  const mm = (v) => Math.round(v * TAPE.dpi / 25.4);
  const H = mm(TAPE.h), W = mm(TAPE.w), logo = await loadImg("/static/label-logo.png");
  const out = [];
  for (let s = 0; s < list.length; s += TAPE.perImage) {
    const part = list.slice(s, s + TAPE.perImage);
    const cv = Object.assign(document.createElement("canvas"), { width: W * part.length, height: H });
    const g = cv.getContext("2d");
    g.fillStyle = "#fff"; g.fillRect(0, 0, cv.width, cv.height); g.fillStyle = "#000"; g.textBaseline = "top";
    for (let k = 0; k < part.length; k++) {
      const L = part[k], x0 = k * W;
      g.imageSmoothingEnabled = false;
      g.drawImage(await loadImg(L.qr), x0 + mm(2), 0, H, H);
      g.imageSmoothingEnabled = true;
      const tx = x0 + mm(2) + H + mm(2.2), tw = W - (tx - x0) - mm(1.5);
      const fit = (text, weight, size, min) => {     // shrink to fit the width, then cut with …
        let px = mm(size); g.font = `${weight} ${px}px Arial, Helvetica, sans-serif`;
        while (g.measureText(text).width > tw && px > mm(min)) { px--; g.font = `${weight} ${px}px Arial, Helvetica, sans-serif`; }
        let s2 = text; while (g.measureText(s2).width > tw && s2.length > 1) s2 = s2.slice(0, -2) + "…";
        return s2;
      };
      // one small top line: logo, Gear2429, gear.frc2429.org; then the bin code; then the name, as big as fits
      g.drawImage(logo, tx, mm(0.3), mm(3.6), mm(3.6));
      g.textBaseline = "alphabetic";
      g.font = `bold ${mm(3.1)}px Arial, Helvetica, sans-serif`; g.fillText("Gear2429", tx + mm(4.5), mm(3.6));
      const bx = tx + mm(4.5) + g.measureText("Gear2429").width + mm(1.6);
      g.font = `normal ${mm(2.6)}px Arial, Helvetica, sans-serif`; g.fillText(host, bx, mm(3.6));
      g.textBaseline = "top";
      g.fillText(fit(L.big, "bold", 5.0, 3.6), tx, mm(4.9));
      g.fillText(fit(L.name || "", "normal", 6.2, 3.0), tx, mm(10.6));
      if (k < part.length - 1) for (let y = 0; y < H; y += mm(1.6)) g.fillRect(x0 + W - 1, y, 2, mm(0.8));   // cut here
    }
    const img = g.getImageData(0, 0, cv.width, cv.height), d = img.data;
    for (let i = 0; i < d.length; i += 4) { const v = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2] < 150 ? 0 : 255; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; }
    g.putImageData(img, 0, 0);
    const blob = await new Promise((ok) => cv.toBlob(ok, "image/png"));
    out.push(await pngWithDpi(blob, TAPE.dpi));
  }
  return out;
}
// A PNG with its pHYs chunk (pixels per metre) after IHDR, so programs know its printed size.
let CRC_T = null;
function crc32(bytes) {
  CRC_T ||= Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
  let c = 0xffffffff; for (const b of bytes) c = CRC_T[(c ^ b) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0;
}
async function pngWithDpi(blob, dpi) {
  const src = new Uint8Array(await blob.arrayBuffer()), ppm = Math.round(dpi / 0.0254);
  const chunk = new Uint8Array(21), dv = new DataView(chunk.buffer);
  dv.setUint32(0, 9); chunk.set([0x70, 0x48, 0x59, 0x73], 4); dv.setUint32(8, ppm); dv.setUint32(12, ppm); chunk[16] = 1;
  dv.setUint32(17, crc32(chunk.subarray(4, 17)));
  const at = 8 + 25;   // signature + IHDR (13 bytes of data + length, type, crc)
  return new Blob([src.subarray(0, at), chunk, src.subarray(at)], { type: "image/png" });
}

// ------------------------------------------------------------------------------------------------------------------ help
function help() {
  view().innerHTML = `<h1>Help</h1>
    <div class="panel"><h2 style="margin-top:0">How to use Gear2429 <span class="dim small">(3½ min)</span></h2>
      <video class="tutorial" controls playsinline preload="metadata" src="/guide/tutorial.mp4">
        <track kind="captions" src="/guide/tutorial.vtt" srclang="en" label="English" default></video>
      <p class="small dim">Signing in, scanning a bin, the first count, checking every 60 days, finding parts, and the wish list.
        Captions: the <b>CC</b> button in the player.</p></div>
    <div class="panel"><h2 style="margin-top:0">One-page guides</h2>
      <p><a href="/guide/student-guide.pdf" target="_blank" rel="noopener">Student guide (PDF)</a></p>
      <p class="admin-only"><a href="/guide/mentor-guide.pdf" target="_blank" rel="noopener">Mentor guide (PDF)</a></p></div>
    <div class="panel"><h2 style="margin-top:0">Signing in</h2>
      <p>Open <b>gear.frc2429.org</b> (or <b>team.frc2429.org</b> for every team site), type your
        <b>@lacanadaengineeringclub.org</b> e-mail, and type the 6-digit code Cloudflare sends to it. You stay signed in for a month.
        Never share the code. Trouble signing in? Ask a mentor.</p></div>`;
}

// ------------------------------------------------------------------------------------------------------------------ settings
async function settings() {
  const theme = LS.get("theme", "");
  view().innerHTML = `<h1>Settings</h1>
    <form id="me" class="panel"><div class="form">
      ${CFG.sso ? `<div class="field"><label>Your name (the same on every team site)</label>
        ${LISTNAME && !AUTONAME && LEVEL !== "admin"
          ? `<div><b>${esc(LISTNAME)}</b> <span class="dim small">· a mentor can change it</span></div><input type="hidden" name="name" value="">`
          : `<input type="text" name="name" value="${esc(AUTONAME ? "" : LISTNAME)}" placeholder="first name, last initial: Ana R" autocomplete="name">
             <span class="dim small">${LEVEL === "admin" ? "" : "You set it once; after that a mentor changes it."}</span>`}</div>`
      : `<div class="field"><label>Your name (on every change you make)</label><input type="text" name="name" value="${esc(LS.get("name", ""))}" required autocomplete="name"></div>`}
      ${CFG.sso ? `<div class="field"><label>Signed in</label><div style="overflow-wrap:anywhere">${EMAIL ? esc(EMAIL) : "not signed in"}${LEVEL === "admin" ? " · admin" : ""}
        · <a href="/cdn-cgi/access/logout">sign out of this device</a></div></div>`
      : `<div class="field"><label>Code (team code; the mentor's admin code works too)</label><input type="password" name="code" value="${esc(LS.get("code", ""))}" autocomplete="current-password"></div>`}
      <div class="field"><label>Theme</label><select name="theme"><option value="">like the phone</option><option value="light" ${theme === "light" ? "selected" : ""}>light</option>
        <option value="dark" ${theme === "dark" ? "selected" : ""}>dark</option></select></div></div>
      <div class="row"><button class="primary">Save</button><span class="dim">${LEVEL ? "signed in as " + LEVEL : ""}</span></div>
      <p class="small dim">On an iPhone: Share → <b>Add to Home Screen</b> opens Gear2429 like an app.</p></form>
    <div class="panel admin-only"><h2 style="margin-top:0">Categories</h2><p class="dim small">WCP's tree: major category › group › type. Bins and parts are
      filed under a type. The colour is the bin lid and label colour; a new type takes its parent's.</p>
      <table>${CATS.map((c) => `<tr><td style="padding-left:${8 + 18 * c.depth}px"><input type="color" value="${esc(c.color)}" data-cat="${c.id}"> ${c.depth ? "" : "<b>"}${esc(c.name)}${c.depth ? "" : "</b>"}</td>
        <td class="small dim">${c.track === "level" ? "level only" : ""}${c.kind === "tool" ? " tools" : ""}</td><td class="num dim small">${c.stocked} stocked / ${c.items} · ${c.bins} bins</td></tr>`).join("")}</table>
      <form id="nc" class="row" style="margin-top:8px"><span class="small dim">Add</span><input type="text" name="name" placeholder="e.g. MAXPlanetary" class="grow">
        <span class="small dim">under</span>${catSel(null, "parent_id", "", "(a new major category)")}<button>Add</button></form></div>
    <div class="panel admin-only"><h2 style="margin-top:0">Export everything</h2>
      <p class="dim small">One zip for your own records: the whole database as JSON (parts, bins, stock, history, wishes, orders, checks), CSV copies,
      and every stored invoice and receipt file.</p>
      <div class="row"><button id="exall" class="primary">Download the export (zip)</button><button id="exi">Parts &amp; tools (CSV)</button></div></div>
    <div class="panel admin-only"><h2 style="margin-top:0">Robot parts lists</h2><p class="dim small">Optional, for build season: list what each robot
      carries (16 swerve bearings on the comp bot...), so a part's page shows what is on a robot and not spare. Not in the menu until it is needed.</p>
      <a href="#robots"><button>Robots</button></a></div>
    <div class="panel admin-only"><h2 style="margin-top:0">Catalog</h2><p class="dim small">The built-in catalog: every product of WCP, REV, AndyMark
      and ThriftyBot (REV's tube lengths, plate sizes... each with its own part number), with part numbers and prices. A changed catalog
      loads by itself when the server restarts; this button does the same now. It only adds missing parts and fills empty fields.</p>
      <button id="cat">Load the built-in catalog</button><span id="catres" class="small dim"></span></div>
    ${LEVEL === "admin" ? `<form id="bud" class="panel"><h2 style="margin-top:0">Budget (admin)</h2><div class="row">
        <input type="text" name="season" placeholder="2026-27" style="width:110px"><input type="number" inputmode="decimal" name="amount" min="0" step="1" placeholder="$"><button>Set</button></div></form>
      <form id="imp" class="panel"><h2 style="margin-top:0">Import from a spreadsheet (admin)</h2>
        <p class="dim small">CSV with a header row: <code>name, kind, track, sku, vendor, category, bin, qty, unit, unit_cost, reorder_at, pit_min, url, notes</code> (only name is required).
        Bins and categories that do not exist yet are made. The export has exactly these columns.</p>
        <input type="file" name="file" accept=".csv,text/csv"><button>Import</button><pre id="impres" class="small"></pre></form>` : ""}`;
  $("#me").onsubmit = async (e) => {
    e.preventDefault(); const d = formData(e.target);
    if (CFG.sso) {
      const nm = (d.name || "").trim();
      if (nm && nm !== LISTNAME) try { await api("/api/skills/me", { method: "PUT", body: JSON.stringify({ name: nm }) }); } catch (err) { fail(err); return; }
    } else { LS.set("name", d.name.trim()); LS.set("code", d.code); }
    LS.set("theme", d.theme); applyTheme(); showWho();
    // showWho() again once the server has said who this is: it is what shows Pit and Robots to an admin (before, the
    // menu kept the old level until the page was reloaded)
    try { const r = await post("/api/check", {}); LEVEL = r.level; EMAIL = r.email || ""; LISTNAME = r.name || ""; AUTONAME = !!r.auto; showWho(); await loadCats(); toast(`saved: ${LEVEL}`); settings(); }
    catch (err) { LEVEL = ""; showWho(); fail(err); }
  };
  $$("input[data-cat]").forEach((c) => c.onchange = async () => { try { await post("/api/categories/" + c.dataset.cat, { color: c.value }, "PATCH"); await loadCats(); } catch (e) { fail(e); } });
  $("#nc").onsubmit = async (e) => { e.preventDefault(); try { await post("/api/categories", formData(e.target)); await loadCats(); settings(); } catch (err) { fail(err); } };
  $("#exi").onclick = () => download("/api/export/items.csv", "gear2429_items.csv");
  $("#exall").onclick = () => { toast("preparing the zip…"); download("/api/export/all.zip", `gear2429_export_${today()}.zip`); };
  $("#cat").onclick = async () => { try { const r = await post("/api/catalog/load", {}); $("#catres").textContent = ` ${r.added} added, ${r.filled} filled in`; await loadCats(); } catch (e) { fail(e); } };
  if ($("#bud")) $("#bud").onsubmit = async (e) => { e.preventDefault(); try { await post("/api/budget", formData(e.target), "PUT"); toast("budget set"); } catch (err) { fail(err); } };
  if ($("#imp")) $("#imp").onsubmit = async (e) => {
    e.preventDefault(); const f = e.target.file.files[0]; if (!f) return toast("pick a CSV file");
    try { const r = await post("/api/import/items", { csv: await f.text() });
      $("#impres").textContent = `${r.new_items} new, ${r.existing_items} already in the catalog, ${r.stocked} stocked.\n${r.problems.join("\n")}`; await loadCats(); }
    catch (err) { fail(err); }
  };
}

// ------------------------------------------------------------------------------------------------------------------ scanner
// BarcodeDetector where the browser has one (Chrome on Android / laptops); everywhere else (iPhone Safari) the bundled jsQR reads the
// camera frames.  The phone's own camera app also works: the label opens the bin's page.
let STREAM = null, SCAN_TRIP = false, LAST = "", DETECTOR = null;
function parseCode(text) {
  const m = String(text).match(/\/(x|b|c|i)\/([^/?#\s]+)/i);
  if (m) return { kind: { x: "bin", b: "bin", c: "crate", i: "item" }[m[1].toLowerCase()], code: decodeURIComponent(m[2]) };
  const t = String(text).trim().toUpperCase();
  if (/^C-/.test(t)) return { kind: "crate", code: t };
  return t ? { kind: "bin", code: t } : null;
}
async function handleScan(text) {
  const c = parseCode(text);
  if (!c || text === LAST) return;
  LAST = text; setTimeout(() => { LAST = ""; }, 2500);
  if (SCAN_TRIP && TRIP && c.kind === "bin") {
    try { TRIP = await post(`/api/trips/${TRIP.id}/scan`, { bin: c.code }); $("#scanmsg").innerHTML = `<b>✓ ${esc(c.code)}</b> ${TRIP.status === "unpacking" ? "back" : "packed"}`;
      if (navigator.vibrate) navigator.vibrate(60); } catch (e) { $("#scanmsg").textContent = `${c.code}: ${e.message}`; }
    return;
  }
  closeScanner();
  location.hash = c.kind === "item" ? `#item/${c.code}` : `#${c.kind}/${encodeURIComponent(c.code)}`;
}
async function openScanner(trip = false) {
  SCAN_TRIP = trip; $("#scanner").hidden = false; $("#scancode").value = "";
  const v = $("#scanvideo");
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    v.hidden = true; $("#scanmsg").textContent = "No camera here: point the phone's camera app at the label (it opens the bin), or type the code."; return;
  }
  v.hidden = false;
  $("#scanmsg").textContent = trip ? "Point at each bin label in turn: each is ticked as it is seen." : "Point at a label.";
  try {
    STREAM = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
    v.srcObject = STREAM; await v.play();
    DETECTOR = "BarcodeDetector" in window ? new BarcodeDetector({ formats: ["qr_code"] }) : null;
    const cv = $("#scancanvas"), ctx = cv.getContext("2d", { willReadFrequently: true });
    const tick = async () => {
      if (!STREAM) return;
      try {
        let text = null;
        if (DETECTOR) { const codes = await DETECTOR.detect(v); if (codes.length) text = codes[0].rawValue; }
        else if (window.jsQR && v.videoWidth) {
          const w = Math.min(640, v.videoWidth), h = Math.round(v.videoHeight * w / v.videoWidth);
          cv.width = w; cv.height = h; ctx.drawImage(v, 0, 0, w, h);
          const r = window.jsQR(ctx.getImageData(0, 0, w, h).data, w, h, { inversionAttempts: "dontInvert" });
          if (r) text = r.data;
        }
        if (text) await handleScan(text);
      } catch (e) { /* a frame it could not read */ }
      if (STREAM) setTimeout(tick, 200);
    };
    tick();
  } catch (e) { v.hidden = true; $("#scanmsg").textContent = "No camera access (" + e.message + "): allow the camera, or type the code."; }
}
function closeScanner() {
  if (STREAM) STREAM.getTracks().forEach((t) => t.stop());
  STREAM = null; $("#scanner").hidden = true;
  if (SCAN_TRIP && location.hash.startsWith("#pit")) pit();
}

// ------------------------------------------------------------------------------------------------------------------ shell
function applyTheme() { const t = LS.get("theme", ""); if (t) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme; }
function showWho() {
  const c = $("#who-chip"), n = myName(); c.hidden = !n; c.textContent = n + (LEVEL === "admin" ? " · admin" : "");
  document.body.classList.toggle("admin", LEVEL === "admin");       // Pit, Robots, ordering, budget, exports: the mentor's
}
async function loadCats() { CATS = await api("/api/categories"); }
async function route() {
  const [page, ...rest] = (location.hash.slice(1) || "home").split("/");
  const arg = decodeURIComponent(rest.join("/"));
  $$("#nav a").forEach((a) => a.classList.toggle("on", a.getAttribute("href") === "#" + page));
  $$("#tabs a").forEach((a) => a.classList.toggle("on", a.dataset.tab === page || (a.dataset.tab === "items" && ["item", "newitem"].includes(page))
    || (a.dataset.tab === "wish" && page === "order")));
  $("#more").hidden = true;
  if (page !== "settings" && (CFG.sso ? !LEVEL : (!LS.get("name", "") || (CFG.team_code && !LEVEL)))) {
    view().innerHTML = CFG.sso
      ? `<div class="panel"><h1>Not signed in</h1><p>${EMAIL ? `<b>${esc(EMAIL)}</b> is not on the team list. ` : ""}Gear2429 is for
        <b>@lacanadaengineeringclub.org</b> addresses (and mentors the admins added). <a href="/cdn-cgi/access/logout">Sign in with another address</a>.</p></div>`
      : `<div class="panel"><h1>Welcome to Gear2429</h1><p>Type your name${CFG.team_code ? " and the team code" : ""} in
      <a href="#settings">Settings</a> first: everything taken, checked or ordered says who did it.</p></div>`;
    if (page !== "home") location.hash = "#settings";
    return;
  }
  try {
    switch (page) {
      case "home": return await home();
      case "items": return await items(arg);
      case "newitem": return await newItem();
      case "item": return await item(+arg);
      case "bins": return await bins();
      case "bin": return await binPage(arg);
      case "bincheck": return await binCheck(arg);
      case "binfill": return await binFill(arg);
      case "doc": return await docPage(+arg);
      case "inventory": return await inventory();
      case "crate": return await cratePage(arg);
      case "check": return await checks();
      case "wish": return await wishes(arg);
      case "orders": location.hash = "#wish/" + (["received", "cancelled"].includes(arg) ? "past" : "onorder"); return;
      case "order": return await orderPage(+arg);
      case "request": location.hash = arg ? "#wish/item/" + arg : "#wish"; return;
      case "docs": location.hash = "#wish/past"; return;
      case "robots": return LEVEL === "admin" ? await robots() : (location.hash = "#home");
      case "robot": return await robotPage(+arg);
      case "pit": return LEVEL === "admin" ? await pit() : (location.hash = "#home");
      case "labels": return await labels(rest[0] || "", decodeURIComponent(rest.slice(1).join("/")));
      case "settings": return await settings();
      case "help": return help();
      case "gone": view().innerHTML = `<div class="panel"><h1>This label's bin is gone</h1><p>It was merged into another bin or deleted. Peel the label off,
        or <a href="#bins">find the bin it went into</a>.</p></div>`; return;
      default: location.hash = "#home";
    }
  } catch (e) {
    view().innerHTML = `<div class="panel"><h1>Could not load this</h1><p>${esc(e.message)}</p>${e.status === 403 ? `<p><a href="#settings">Check the code in Settings.</a></p>` : ""}</div>`;
  }
}
async function tripChip() {
  try { const { active } = await api("/api/trips"); const c = $("#trip-chip"); c.hidden = !active; if (active) c.textContent = `${active.name}: ${active.status}`; } catch (e) { /* not signed in yet */ }
}
// A page left open (or a phone's home-screen app) never reloads by itself: after an update, offer it.
let LAST_CHECK = Date.now();
async function checkUpdate() {
  if (Date.now() - LAST_CHECK < 60000 || $("#updated")) return;
  LAST_CHECK = Date.now();
  try {
    const c = await (await fetch("/api/config", { cache: "no-store" })).json();
    if (CFG.build && c.build && c.build !== CFG.build) {
      const bar = Object.assign(document.createElement("div"), { id: "updated", className: "updated" });
      bar.innerHTML = `Gear2429 was updated. <button class="primary">Reload</button>`;
      bar.querySelector("button").onclick = () => location.reload();
      document.body.append(bar);
    }
  } catch (e) { /* offline: try again later */ }
}

async function boot() {
  applyTheme();
  CFG = await api("/api/config");
  if (CFG.sso || (LS.get("name", "") && (!CFG.team_code || LS.get("code", "")))) {
    try { const r = await post("/api/check", {}); LEVEL = r.level; EMAIL = r.email || ""; LISTNAME = r.name || ""; AUTONAME = !!r.auto; } catch (e) { LEVEL = ""; }
  }
  if (!CFG.sso && !CFG.team_code && !LEVEL) LEVEL = "team";
  showWho();
  try { await loadCats(); } catch (e) { /* not signed in yet */ }
  $("#who-chip").onclick = () => { location.hash = "#settings"; };
  const scan = () => openScanner(location.hash.startsWith("#pit") && TRIP && ["packing", "unpacking"].includes(TRIP.status));
  $("#scan-fab").onclick = scan; $("#scan-tab").onclick = scan;
  $("#more-tab").onclick = () => { $("#more").hidden = false; };
  $("#more-close").onclick = () => { $("#more").hidden = true; };
  $("#more").onclick = (e) => { if (e.target.id === "more") $("#more").hidden = true; };
  $("#scanclose").onclick = closeScanner;
  $("#scango").onclick = () => handleScan($("#scancode").value);
  $("#scancode").addEventListener("keydown", (e) => { if (e.key === "Enter") handleScan(e.target.value); });
  window.addEventListener("hashchange", () => { route(); tripChip(); window.scrollTo(0, 0); checkUpdate(); });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") checkUpdate(); });
  route(); tripChip();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
}
boot();

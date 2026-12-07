"use strict";
// Match odds from match13.com (stored by the server in m.match13): used by the archive table (a short cell) and the match page (a card).
const oEsc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (p) => (p === null || p === undefined ? "?" : Math.round(p * 100) + "%");
const pts = (x) => (x === null || x === undefined ? "?" : Math.round(x));

function oddsCell(m) {
  const o = m.match13 || {};
  if (o.status !== "ready") return '<span class="dim">&mdash;</span>';
  const us = o.ours || "red", them = us === "red" ? "blue" : "red";
  const win = o[us].win;
  const cls = win === null || win === undefined || win === 0.5 ? "" : win > 0.5 ? "ok" : "bad";      // green: forecast to win, red: forecast to lose (the Result column uses the same two colours)
  return `<span class="pill ${cls}" title="match13 forecast: ${oEsc(us)} ${pts(o[us].score)} - ${pts(o[them].score)} ${oEsc(them)}">${pct(win)} win</span>`;
}

// the final score from our side: "520-339 W" (green) / "L" (red)
function resultCell(m) {
  const o = m.match13 || {};
  if (o.status !== "ready" || !o.result) return '<span class="dim">&mdash;</span>';
  const us = o.red.teams.includes("2429") ? "red" : o.blue.teams.includes("2429") ? "blue" : (o.ours || "red"), them = us === "red" ? "blue" : "red";
  const a = o.result[us], b = o.result[them], cls = a > b ? "ok" : a < b ? "bad" : "";
  return `<span class="final ${cls}" title="final score, us - them">${a}&ndash;${b} ${a > b ? "W" : a < b ? "L" : "T"}</span>`;
}

// "With 4141 3473 / vs 294 9696 6658": our partners and the opponents (needs the alliances from The Blue Alliance)
function teamsCell(m) {
  const o = m.match13 || {};
  if (o.status !== "ready" || !o.alliances_known) return '<span class="dim">&mdash;</span>';
  const us = o.red.teams.includes("2429") ? "red" : o.blue.teams.includes("2429") ? "blue" : (o.ours || "red"), them = us === "red" ? "blue" : "red";
  const list = (c, skip) => o[c].teams.filter((t) => t !== skip).map(oEsc).join(" ");
  return `<div class="${us === "red" ? "r" : "b"}" title="our alliance">with ${list(us, "2429")}</div><div class="${them === "red" ? "r" : "b"}" title="opponents">vs ${list(them)}</div>`;
}

function teamList(o, color) {
  const teams = o[color].teams;
  return teams.length ? teams.map((t) => `<b${t === "2429" ? ' class="us"' : ""}>${oEsc(t)}</b>`).join(" ") : '<span class="dim">unknown</span>';
}

function oddsBar(o) {
  const r = Math.max(0, Math.min(1, o.red.win ?? 0.5)) * 100;
  return `<svg class="oddsbar" viewBox="0 0 100 8" preserveAspectRatio="none" role="img" aria-label="red ${pct(o.red.win)}, blue ${pct(o.blue.win)}">`
    + `<rect class="red" x="0" y="0" width="${r}" height="8"/><rect class="blue" x="${r}" y="0" width="${100 - r}" height="8"/></svg>`;
}

function oddsCard(m) {
  const o = m.match13 || {};
  if (o.status === "failed" || o.status === "none") return `<div class="dim">${oEsc(o.message || "No forecast for this match.")}</div>`;
  if (o.status !== "ready") return '<div class="dim">No forecast yet.</div>';
  const rps = o.rp_names || [];
  const rpRow = (i) => `<tr><td>${oEsc(rps[i] || "RP " + (i + 1))}</td><td class="r">${pct(o.red.rp[i])}</td><td class="b">${pct(o.blue.rp[i])}</td></tr>`;
  const xpRow = (t, color) => {
    const x = o.xp[t] || {};
    return `<tr><td class="${color === "red" ? "r" : "b"}">${oEsc(t)}</td><td>${pts(x.xp)}</td><td>${pts(x.auto)}</td><td>${pts(x.tele)}</td><td>${pts(x.end)}</td></tr>`;
  };
  const known = [...o.red.teams, ...o.blue.teams];
  const unlisted = Object.keys(o.xp).filter((t) => !known.includes(t));
  return `<table class="odds">
      <tr><th></th><th class="r">Red${o.red.teams.includes("2429") ? " (us)" : ""}</th><th class="b">Blue${o.blue.teams.includes("2429") ? " (us)" : ""}</th></tr>
      <tr><td>Teams</td><td>${teamList(o, "red")}</td><td>${teamList(o, "blue")}</td></tr>
      <tr><td>Predicted score</td><td class="r">${pts(o.red.score)}</td><td class="b">${pts(o.blue.score)}</td></tr>
      ${o.result ? `<tr><td>Final score</td><td class="r"><b>${o.result.red}</b></td><td class="b"><b>${o.result.blue}</b></td></tr>` : ""}
      <tr><td>Win chance</td><td class="r">${pct(o.red.win)}</td><td class="b">${pct(o.blue.win)}</td></tr>
      ${[0, 1, 2].map(rpRow).join("")}
    </table>
    ${oddsBar(o)}
    <table class="odds xp"><tr><th>Team</th><th>xP</th><th>Auto</th><th>Teleop</th><th>End</th></tr>
      ${o.red.teams.map((t) => xpRow(t, "red")).join("")}${o.blue.teams.map((t) => xpRow(t, "blue")).join("")}${unlisted.map((t) => xpRow(t, "")).join("")}
    </table>
    <div class="dim">Forecast from <a href="https://www.match13.com/match/${oEsc(o.key)}" target="_blank" rel="noopener">match13.com</a> (xP = expected points the robot adds).</div>`;
}

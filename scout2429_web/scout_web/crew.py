"""
Running a scouting crew: who watches what in each match, and how much to trust each scouter.

ROTATION.  With N scouters every qualification match in the window gets
    red      one super-scouter on the red alliance (ranks its three robots + a few taps each)
    blue     one on the blue alliance                    -> together: every robot, every match
    target   N-3 people following ONE robot each (the full single-robot form): strong robots, and robots we meet soon
    break    one person off, so nobody scouts for six hours straight (quality drops long before then)
and the slots rotate one step every `block` matches.  With 4 people and blocks of 4 a scouter does red, blue, target, break, red...:
three blocks on, one off, and their habits are spread over both colours and every team instead of always landing on the same robots.
Every `overlap_every`-th match the target scouter instead DOUBLES one alliance ("check"), so two people rate the same robots and their
agreement can be measured.

TRUST.  TBA reports each robot's climb per match (2026: endGameTower / autoTower per robot), which is ground truth for two of the things
a scouter taps.  Each scouter's hit rate there, shrunk toward 80% while they have few checks, becomes a weight (0.25-1.0) applied to all of
their entries in the averages and the super-scout rankings.  A climb is not the whole job, but someone who mis-taps climbs that a whole
stadium saw is not watching closely, and it is the one thing that can be checked automatically.
"""
from __future__ import annotations

import math
from itertools import combinations

PRIOR_RATE, PRIOR_N = 0.8, 4           # a new scouter is assumed to be 80% accurate, as if from 4 checks


def slots_for(n: int) -> list[str]:
    if n <= 0:
        return []
    if n <= 2:
        return ["red", "blue"][:n]
    if n == 3:
        return ["red", "blue", "break"]
    return ["red", "blue"] + ["target"] * (n - 3) + ["break"]


def window(matches: list[dict], roster: dict) -> list[dict]:
    """The qualification matches the crew covers, in order."""
    quals = sorted((m for m in matches if m.get("comp_level") == "qm"), key=lambda m: m["match_number"])
    if not quals:
        return []
    start = roster.get("start") or 1
    end = roster.get("end") or math.ceil(0.8 * len(quals))
    return [m for m in quals if start <= m["match_number"] <= end]


def rotation(matches: list[dict], roster: dict, profiles: dict, scout_rows: list[dict], team: int) -> list[dict]:
    """[{match, number, name, time, status, red, blue, assign: {scouter: {"slot", "color"?, "team"?}}}] for the crew's window."""
    names = [n for n in roster.get("names", []) if n]
    block = max(1, int(roster.get("block") or 4))
    overlap = int(roster.get("overlap_every") or 0)
    slots = slots_for(len(names))
    if not names:
        return []
    # targets: a robot followed by its own scouter is worth more when it is strong, when we meet it soon, and when nobody has followed it yet
    followed: dict = {}
    for r in scout_rows:
        if r["data"].get("mode") == "robot":
            followed[r["team"]] = followed.get(r["team"], 0) + 1
    soon = set()
    for m in sorted((m for m in matches if m["status"] != "Completed"), key=lambda m: m.get("match_number", 0)):
        if team in m["alliances"]["red"]["team_keys"] + m["alliances"]["blue"]["team_keys"]:
            soon |= set(m["alliances"]["red"]["team_keys"] + m["alliances"]["blue"]["team_keys"])
            if len(soon) >= 18:                                       # about our next three matches
                break

    def value(t):
        base = 25 + (profiles[t]["overall"] if t in profiles else 0)
        return base * (2.0 if t in soon else 1.0) / (1 + followed.get(t, 0)) ** 1.5

    out = []
    for i, m in enumerate(window(matches, roster)):
        b = i // block
        teams = [t for c in ("red", "blue") for t in m["alliances"][c]["team_keys"] if t != team]
        assign, taken = {}, set()
        for k, name in enumerate(names):
            slot = slots[(k + b) % len(slots)] if len(slots) > 1 else ("red" if b % 2 == 0 else "blue")
            a = {"slot": slot}
            if slot in ("red", "blue"):
                a["color"] = slot
            elif slot == "target":
                if overlap and (i + 1) % overlap == 0 and "check" not in {x["slot"] for x in assign.values()}:
                    a = {"slot": "check", "color": "red" if (i // overlap) % 2 == 0 else "blue"}
                else:
                    pick = max((t for t in teams if t not in taken), key=value, default=None)
                    if pick is not None:
                        a["team"] = pick
                        taken.add(pick)
                        followed[pick] = followed.get(pick, 0) + 1    # so the next matches spread their targets
                        a["color"] = "red" if pick in m["alliances"]["red"]["team_keys"] else "blue"
            assign[name] = a
        out.append({"match": m["key"], "number": m["match_number"], "name": m.get("match_name"), "status": m["status"],
                    "time": m.get("predicted_time") or m.get("time"),
                    "red": m["alliances"]["red"]["team_keys"], "blue": m["alliances"]["blue"]["team_keys"], "assign": assign})
    return out


def next_for(rot: list[dict], name: str, scout_rows: list[dict], count: int = 4) -> list[dict]:
    """A scouter's next assignments: from the first unplayed match of the window, skipping matches they already submitted.  When the whole
    window is played (practising on an old event) it starts after the last match they submitted, so past breaks do not pile up."""
    done = {r["match_key"] for r in scout_rows if r["scouter"] == name}
    start = next((i for i, x in enumerate(rot) if x["status"] != "Completed"), None)
    if start is None:
        start = 1 + max((i for i, x in enumerate(rot) if x["match"] in done), default=-1)
    out = []
    for x in rot[start:]:
        if name in x["assign"] and x["match"] not in done:
            out.append({"match": x["match"], "name": x["name"], "number": x["number"], "time": x["time"], **x["assign"][name],
                        "teams": x[x["assign"][name]["color"]] if x["assign"][name].get("color") else []})
        if sum(a["slot"] != "break" for a in out) >= count:           # a break block must not hide where to go after it
            break
    return out


# ------------------------------------------------------------------------------------------------------------------------------- trust
def _climb(v):
    return v if v in (0, 1, 2, 3) else 0 if v == 4 else None          # "Tried, failed" is no climb


def accuracy(scout_rows: list[dict], truth: dict) -> tuple[dict, list[dict]]:
    """({scouter: {checks, ok, rate, weight, climb: [ok, n], auto: [ok, n]}}, the latest mismatches).  Only what the scouter actually
    tapped is checked: an untouched yes/no is not a "no"."""
    stats: dict = {}
    misses = []
    for r in scout_rows:
        tr = truth.get((r["match_key"], r["team"]))
        if not tr:
            continue
        s = stats.setdefault(r["scouter"], {"climb": [0, 0], "auto": [0, 0]})
        d = r["data"]
        if "climb" in tr and _climb(d.get("climb")) is not None:
            ok = _climb(d["climb"]) == tr["climb"]
            s["climb"][0] += ok
            s["climb"][1] += 1
            if not ok:
                misses.append({"scouter": r["scouter"], "match": r["match_key"], "team": r["team"], "what": "climb",
                               "scouted": d["climb"], "tba": tr["climb"], "ts": r["ts"]})
        if "auto_climb" in tr and isinstance(d.get("auto_climb"), bool):
            ok = d["auto_climb"] == tr["auto_climb"]
            s["auto"][0] += ok
            s["auto"][1] += 1
            if not ok:
                misses.append({"scouter": r["scouter"], "match": r["match_key"], "team": r["team"], "what": "auto climb",
                               "scouted": d["auto_climb"], "tba": tr["auto_climb"], "ts": r["ts"]})
    for s in stats.values():
        ok, n = s["climb"][0] + s["auto"][0], s["climb"][1] + s["auto"][1]
        s["checks"], s["ok"] = n, ok
        s["rate"] = round(ok / n, 3) if n else None
        s["weight"] = weight_of(ok, n)
    misses.sort(key=lambda x: -x["ts"])
    return stats, misses[:20]


def weight_of(ok: int, n: int) -> float:
    """Shrunk hit rate -> a weight: 90%+ counts fully, 80% counts 0.75, 70% half, 60% and below a quarter."""
    shrunk = (ok + PRIOR_RATE * PRIOR_N) / (n + PRIOR_N)
    return round(min(1.0, max(0.25, (shrunk - 0.5) / 0.4)), 3)


def agreement(scout_rows: list[dict]) -> dict:
    """How often two scouters who watched the same robot in the same match agreed: role, climb, and the order they ranked robots in."""
    by: dict = {}
    for r in scout_rows:
        by.setdefault((r["match_key"], r["team"]), []).append(r)
    pairs: dict = {}
    for (mk, _t), rows in by.items():
        for a, b in combinations(sorted(rows, key=lambda r: r["scouter"]), 2):
            if a["scouter"] == b["scouter"]:
                continue
            p = pairs.setdefault((a["scouter"], b["scouter"]), [0, 0])
            for key in ("role", "climb"):
                va, vb = a["data"].get(key), b["data"].get(key)
                if va is not None and vb is not None:
                    p[0] += (_climb(va) == _climb(vb)) if key == "climb" else va == vb
                    p[1] += 1
            ra, rb = a["data"].get("ranks") or {}, b["data"].get("ranks") or {}
            for cat in set(ra) & set(rb):
                p[0] += ra[cat] == rb[cat]
                p[1] += 1
    per: dict = {}
    for (a, b), (ok, n) in pairs.items():
        for s in (a, b):
            q = per.setdefault(s, [0, 0])
            q[0] += ok
            q[1] += n
    return {"pairs": [{"a": a, "b": b, "agree": round(ok / n, 2), "n": n} for (a, b), (ok, n) in sorted(pairs.items()) if n],
            "by_scouter": {s: {"agree": round(ok / n, 2), "n": n} for s, (ok, n) in per.items() if n}}

"""
The plan for one match, to talk through with our partners in the queue: who shoots, who feeds, who defends, which autos to run and who
climbs.

ROLES.  Every way to split our three robots into Shoot / Feed / Defend (19 of the 27: someone has to shoot) is scored with a small
points model built only from numbers the site already has, and the best few are shown with their predicted score so the drive teams can
weigh them.  The model, per robot (teleop fuel = Statbotics' teleop fuel EPA, which includes endgame fuel):
    shoot    scores its teleop fuel
    feed     scores FEEDER_OWN of its own fuel, and adds up to FEED_BOOST of the shooters' fuel, scaled by its feed score (0-100)
    defend   scores DEFENDER_OWN of its own fuel, and takes DEF_BASE..DEF_BASE+DEF_SKILL of its target's teleop fuel, scaled by its
             defense score; the data-only defense impact (points it has actually taken off opponents) is averaged in when known.
             The first defender takes the opponents' top scorer, a second one the next at 70%.
The opponents are assumed to all shoot, unless one of them is a clear defender (defense >= 70, offense <= 40): then it is assumed to
defend our top shooter in every plan.  Auto and tower points are the same in every plan (a defender can still climb).
The constants are judgement, not measurement: the point is to compare plans on the same footing, and the page says so.

AUTO.  Statbotics stores every team's pre-match auto EPA with each match, so a robot's auto in a played match can be estimated as its
alliance's auto points minus its partners' expected auto.  Over a dozen matches that shows how reliable its auto is.  When the video
worker has tracked a robot, the same estimates grouped by starting lane show which of its autos works best, and two partners who both
want the same lane are flagged.

ENDGAME.  TBA's per-robot tower result in every match it has played gives each robot's real climb record ("L3 in 7 of 9"); a robot
whose endgame fuel is worth more than its tower points is told to keep scoring.
"""
from __future__ import annotations

from itertools import product
from statistics import mean, pstdev

from . import pitplan

FEED_BOOST, FEEDER_OWN = 0.25, 0.35
DEFENDER_OWN = 0.2
DEF_BASE, DEF_SKILL = 0.15, 0.30
UNKNOWN_SKILL = 30.0                # a role nobody has seen a robot do counts as the 30th percentile, not the median
ROLE = {"S": "Shoot", "F": "Feed", "D": "Defend"}
LANES = ["left", "centre", "right"]


def _bd(p, key, default=0.0):
    v = (p.get("breakdown") or {}).get(key)
    return default if v is None else float(v)


def robot(p: dict) -> dict:
    """What the plan needs about one robot."""
    tele = _bd(p, "teleop_fuel", None) if (p.get("breakdown") or {}).get("teleop_fuel") is not None \
        else max(0.0, _bd(p, "total_fuel") - _bd(p, "auto_fuel"))
    return {"team": p["team"], "name": p["name"], "epa": p["epa"], "tele": max(0.0, tele), "auto": max(0.0, _bd(p, "auto_points")),
            "auto_fuel": max(0.0, _bd(p, "auto_fuel")), "tower": max(0.0, _bd(p, "endgame_tower")),
            "endgame_fuel": max(0.0, _bd(p, "endgame_fuel")), "roles": p["roles"],
            "impact": (p.get("impact") or {}).get("pts"), "flags": p["flags"],
            "notes": [n["text"] for n in (p["scout"].get("notes") or [])][-2:],
            "pit": p.get("pit") or {}, "pit_check": [c["text"] for c in p.get("pit_check", [])], "photo": p.get("photo", False)}


ROLE_PIT = {"S": 0, "F": 1, "D": 2}           # index of each role in the pit form's "What can the robot do?" answer


def unwilling(ours: list[dict], roles: str) -> list[str]:
    """Roles in this plan that a partner told our pit scouts it can't do (only when they answered the question)."""
    out = []
    for b, r in zip(ours, roles):
        can = b["pit"].get("roles")
        if isinstance(can, list) and can and ROLE_PIT[r] not in can:
            out.append(f"{b['team']} told our pit scouts it doesn't {ROLE[r].lower()}")
    return out


def _skill(b, key):
    v = b["roles"].get(key)
    return (UNKNOWN_SKILL if v is None else v) / 100.0


def their_defender(theirs: list[dict]):
    """The opponent most likely to play defense on us, or None."""
    cands = [b for b in theirs if (b["roles"].get("defense") or 0) >= 70 and (b["roles"].get("offense") or 0) <= 40]
    return max(cands, key=lambda b: b["roles"]["defense"], default=None)


def score_plan(ours: list[dict], theirs: list[dict], roles: str) -> dict:
    """Predicted points for one role split (e.g. "SFD" = first robot shoots, second feeds, third defends)."""
    opp_def = their_defender(theirs)
    shooters = [b for b, r in zip(ours, roles) if r == "S"]
    base = sum(b["tele"] for b in shooters)
    ours_t, why = base, []
    for b, r in zip(ours, roles):
        if r == "F":
            boost = _skill(b, "feed") * FEED_BOOST * base
            ours_t += FEEDER_OWN * b["tele"] + boost
            why.append(f"{b['team']} feeding: +{boost:.0f} to the shooters, keeps {FEEDER_OWN * b['tele']:.0f} of its own")
        elif r == "D":
            ours_t += DEFENDER_OWN * b["tele"]
    their_shooters = sorted((b for b in theirs if b is not opp_def), key=lambda b: -b["tele"])
    theirs_t = sum(b["tele"] for b in their_shooters) + (DEFENDER_OWN * opp_def["tele"] if opp_def else 0.0)
    for k, d in enumerate(b for b, r in zip(ours, roles) if r == "D"):
        if k >= len(their_shooters):
            break
        tgt = their_shooters[k]
        cut = (DEF_BASE + DEF_SKILL * _skill(d, "defense")) * tgt["tele"] * (1.0 if k == 0 else 0.7)
        if d["impact"] is not None:
            cut = (cut + min(max(d["impact"], 0.0), 0.6 * tgt["tele"])) / 2
        theirs_t -= cut
        why.append(f"{d['team']} defending {tgt['team']}: about -{cut:.0f} for them, costs {(1 - DEFENDER_OWN) * d['tele']:.0f} of its own")
    if opp_def and shooters:
        top = max(shooters, key=lambda b: b["tele"])
        cut = (DEF_BASE + DEF_SKILL * _skill(opp_def, "defense")) * top["tele"]
        ours_t -= cut
        why.append(f"expect {opp_def['team']} to defend {top['team']}: about -{cut:.0f}")
    fixed_us = sum(b["auto"] + b["tower"] for b in ours)
    fixed_them = sum(b["auto"] + b["tower"] for b in theirs)
    us, them = fixed_us + ours_t, fixed_them + theirs_t
    return {"roles": roles, "us": round(us), "them": round(them), "margin": round(us - them), "why": why}


def auto_history(team: int, matches: list[dict]) -> list[dict]:
    """This robot's estimated auto points in each played match: alliance auto points minus its partners' pre-match auto EPA."""
    out = []
    for m in matches:
        res, pre = m.get("result") or {}, m.get("pre_epas") or {}
        if m.get("status") != "Completed" or not res:
            continue
        for c in ("red", "blue"):
            ts = m["alliances"][c]["team_keys"]
            if team not in ts or res.get(f"{c}_auto_points") is None:
                continue
            partners = [(pre.get(str(t)) or {}).get("auto_epa") for t in ts if t != team]
            if None in partners:
                continue
            out.append({"match": m["key"], "pts": round(res[f"{c}_auto_points"] - sum(partners), 1), "number": m.get("match_number")})
    return out


def auto_plan(ours: list[dict], matches: list[dict], video_rows: list[dict], truth: dict) -> dict:
    robots = []
    for b in ours:
        hist = auto_history(b["team"], matches)
        pts = [h["pts"] for h in hist]
        lanes: dict = {}
        by_match = {h["match"]: h["pts"] for h in hist}
        neutral = []
        for r in video_rows:
            if r["team"] != b["team"]:
                continue
            ln = r["data"].get("auto_lane")
            if isinstance(ln, (int, float)) and 0 <= ln <= 2:
                lanes.setdefault(LANES[int(ln)], []).append(by_match.get(r["match_key"]))
            if isinstance(r["data"].get("auto_neutral"), (int, float)):
                neutral.append(r["data"]["auto_neutral"] >= 0.15)
        lane_perf = {ln: {"n": len(v), "avg": round(mean([x for x in v if x is not None]), 1) if any(x is not None for x in v) else None}
                     for ln, v in lanes.items()}
        climbs = [v.get("auto_climb") for (mk, t), v in truth.items() if t == b["team"] and "auto_climb" in v]
        robots.append({"team": b["team"], "epa_auto": round(b["auto"], 1), "epa_auto_fuel": round(b["auto_fuel"], 1),
                       "history": hist[-12:], "avg": round(mean(pts), 1) if pts else None, "sd": round(pstdev(pts), 1) if len(pts) > 1 else None,
                       "works": sum(p >= max(3.0, 0.5 * b["auto"]) for p in pts), "played": len(pts),
                       "auto_climb": [sum(climbs), len(climbs)] if climbs else None,
                       "lanes": lane_perf, "best_lane": max(lane_perf, key=lambda k: (lane_perf[k]["avg"] or -99, lane_perf[k]["n"]), default=None),
                       "goes_middle": round(mean(neutral), 2) if neutral else None})
    # without video, the starting spots the pit said it has autos from (best first)
    for r, b in zip(robots, ours):
        r["pit_lanes"] = pitplan.lanes_from_pit(b.get("pit"))
    # lanes: the robot with the most auto points keeps its best lane; a partner who wants the same lane moves to its next-best one
    taken, notes = {}, []
    for r in sorted(robots, key=lambda r: -(r["avg"] if r["avg"] is not None else r["epa_auto"])):
        prefs = sorted(r["lanes"], key=lambda k: -(r["lanes"][k]["avg"] or -99)) or r["pit_lanes"]
        free = [ln for ln in prefs if ln not in taken]
        if not prefs:
            r["plan_lane"] = None
            continue
        r["plan_lane"] = free[0] if free else None
        if r["plan_lane"]:
            taken[r["plan_lane"]] = r["team"]
        if prefs[0] != r["plan_lane"]:
            notes.append(f"{r['team']} and {taken.get(prefs[0])} both start {prefs[0]}: "
                         + (f"{r['team']} runs its {r['plan_lane']} auto instead" if r["plan_lane"] else f"{r['team']} needs another auto (ask them)"))
    if sum(1 for r in robots if (r["goes_middle"] or 0) >= 0.5) >= 2:
        both = [r["team"] for r in robots if (r["goes_middle"] or 0) >= 0.5]
        notes.append(f"{' and '.join(map(str, both))} both drive to the neutral zone in auto: agree who takes which side")
    have_video = any(r["lanes"] for r in robots)
    return {"robots": robots, "notes": notes, "video": have_video, "pit": any(r["pit_lanes"] for r in robots)}


def endgame_plan(ours: list[dict], truth: dict) -> list[dict]:
    out = []
    for b in ours:
        lv = [v["climb"] for (mk, t), v in truth.items() if t == b["team"] and "climb" in v]
        counts = {k: sum(x == k for x in lv) for k in (0, 1, 2, 3)}
        best, advice = None, ""
        for k in (3, 2, 1):
            got = sum(counts[j] for j in range(k, 4))
            if lv and got / len(lv) >= 0.6 and counts[k] > 0:
                best = k
                break
        if lv and best:
            advice = f"climb L{best} (reached L{best}+ in {sum(counts[j] for j in range(best, 4))} of {len(lv)})"
        elif lv and any(lv):
            top = max(lv)
            advice = f"climbing is a gamble (L{top} in {counts[top]} of {len(lv)}): decide on the clock"
        elif lv:
            advice = "has not climbed this event"
        if b["endgame_fuel"] > b["tower"] + 3:
            if b["tower"] < 2 and not any(lv):                          # not a climber at all: say so plainly
                advice = f"doesn't climb: keep scoring to the end (endgame fuel {b['endgame_fuel']:.0f})"
            else:
                advice += ("; " if advice else "") + (f"its endgame fuel ({b['endgame_fuel']:.0f}) beats its tower points "
                                                      f"({b['tower']:.0f}): keep scoring late")
        out.append({"team": b["team"], "levels": counts, "matches": len(lv), "best": best, "tower_epa": round(b["tower"], 1),
                    "endgame_fuel": round(b["endgame_fuel"], 1), "advice": advice or "no official climb data yet (needs TBA)"})
    return out


def match_plan(profiles: dict, m: dict, team: int, matches: list[dict], video_rows: list[dict], truth: dict, odds: dict | None) -> dict:
    color = "red" if team in m["alliances"]["red"]["team_keys"] else "blue"
    other = "blue" if color == "red" else "red"
    ours = [robot(profiles[t]) for t in m["alliances"][color]["team_keys"] if t in profiles]
    theirs = [robot(profiles[t]) for t in m["alliances"][other]["team_keys"] if t in profiles]
    plans = {"".join(r): score_plan(ours, theirs, "".join(r)) for r in product("SFD", repeat=len(ours)) if "S" in r}
    for k, p in plans.items():
        p["unwilling"] = unwilling(ours, k)
    ranked = sorted(plans.values(), key=lambda p: (bool(p["unwilling"]), -p["margin"]))     # plans partners said they can do first
    best = ranked[0] if ranked else None
    base = plans.get("S" * len(ours))
    opp_def = their_defender(theirs)
    threats = []
    if theirs:
        star = max(theirs, key=lambda b: b["tele"])
        threats.append(f"{star['team']} is their main scorer ({star['tele']:.0f} teleop fuel)")
        if opp_def:
            threats.append(f"{opp_def['team']} plays defense (defense {opp_def['roles']['defense']:.0f}): expect it on our top shooter")
        climbers = [b["team"] for b in theirs if b["tower"] >= 5]
        if climbers:
            threats.append(f"their climbers: {', '.join(map(str, climbers))}")
    pred = m.get("pred") or {}
    talk = []
    for b, r in zip(ours, best["roles"] if best else ""):
        reason = next((w for w in best["why"] if w.startswith(f"{b['team']} ")), None) if r != "S" else None
        talk.append(f"{b['team']}: {ROLE[r].lower()}" + (f" ({reason.split(': ', 1)[1]})" if reason else ""))
    red_win = pred.get("red_win_prob")
    return {"match": m["key"], "name": m.get("match_name"), "time": m.get("predicted_time") or m.get("time"), "status": m["status"],
            "ours": color, "us": ours, "them": theirs, "plans": plans, "ranked": [p["roles"] for p in ranked[:4]], "best": best,
            "baseline": base, "their_defender": opp_def["team"] if opp_def else None, "threats": threats, "talk": talk,
            "auto": auto_plan(ours, matches, video_rows, truth), "endgame": endgame_plan(ours, truth),
            "statbotics": {"win": None if red_win is None else (red_win if color == "red" else 1 - red_win),
                           "us": pred.get(f"{color}_score"), "them": pred.get(f"{other}_score"),
                           "rp": [pred.get(f"{color}_rp_{i}") for i in (1, 2, 3)]},
            "match13": odds, "result": m.get("result"),
            "model": {"feed_boost": FEED_BOOST, "feeder_own": FEEDER_OWN, "defender_own": DEFENDER_OWN, "def_base": DEF_BASE, "def_skill": DEF_SKILL}}

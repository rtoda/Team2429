"""
Turns raw sources into what a strategist asks: who is good at offense / auto / climb / feeding / defense / driving, who should we pick and
will they still be there, and which robots are worth a scouter's eyes next.

The design assumes FEW scouters, so humans only record what numbers cannot see:
  * Fuel counts come from Statbotics' EPA breakdown (and later the video worker), never from a scouter.
  * Defense comes partly from the data: when opponents score less than their pre-match EPAs said they would, the shortfall is shared out
    among the robots they played against (a ridge regression, `defense_impact`).  Scouts confirm it, they do not have to find it.
  * One scouter watches a whole ALLIANCE (super-scouting) and only ranks its three robots 1-2-3 on driving, defense and feeding, plus a few
    taps per robot.  The rankings from many matches and scouters become ratings with a Bradley-Terry model (`bradley_terry`).

Every role score is 0-100, a percentile among the teams at the event, blended from whatever evidence exists for that team.  Each score
lists the sources behind it, so a 90 from one noisy number is not mistaken for a 90 from three.

THE GAME-SPECIFIC PART IS THE TOP OF THIS FILE (fields, ROLE_SOURCES).  A new season edits those lists; the forms are generated from them.
Written for 2026 REBUILT (fuel, hub shifts, tower).
"""
from __future__ import annotations

import math
import random
from statistics import mean, pstdev

from . import pitplan

# --------------------------------------------------------------------------------------------------------------------------------------
# Forms.  type: choice (stored as the option's index), bool, text.  `alliance: True` fields are also asked per robot in super-scout mode.
SCOUT_FIELDS = [
    {"key": "role", "label": "Mostly did", "type": "choice", "alliance": True,
     "options": ["Shooter", "Feeder / passer", "Defense", "Mixed", "Dead / inactive"]},
    {"key": "climb", "label": "Endgame climb", "type": "choice", "alliance": True, "options": ["None", "L1", "L2", "L3", "Failed"]},
    {"key": "auto_climb", "label": "Climbed in auto", "type": "bool", "alliance": True},
    {"key": "broke_down", "label": "Broke / tipped / no comms", "type": "bool", "alliance": True},
    {"key": "defense", "label": "Defense played", "type": "choice", "options": ["None", "Some", "Effective", "Shut a robot down"]},
    {"key": "output", "label": "Fuel output (rough)", "type": "choice", "options": ["None", "Low", "Medium", "High", "Elite"]},
    {"key": "accuracy", "label": "Accuracy", "type": "choice", "options": ["Sprays", "OK", "Accurate"]},
    {"key": "auto_fuel", "label": "Auto fuel", "type": "choice", "options": ["None", "A few", "Some", "Lots"]},
    {"key": "notes", "label": "Notes", "type": "text", "alliance": True},
]
# Super-scout: the three robots of one alliance put in order (1st = best) for each of these.
RANK_CATEGORIES = [{"key": "driving", "label": "Driving / agility"}, {"key": "defense", "label": "Defense"},
                   {"key": "feed", "label": "Feeding partners"}]
# Pit interview, in the order a younger scout asks it; `help` is a hint shown under the question.  "multi" = tap all that apply (stored as
# a list of option indexes).  autos / auto_best / roles feed the Strategy page; climb_max / auto_climb / status are checked against the field.
PIT_FIELDS = [
    {"key": "roles", "label": "What can the robot do in a match? (tap all)", "type": "multi", "options": ["Shoot", "Feed / pass", "Defend"],
     "help": "Feed = moving fuel to partners instead of shooting it."},
    {"key": "autos", "label": "Which starting spots have an auto? (tap all)", "type": "multi", "options": ["Left", "Centre", "Right"],
     "help": "Left / right as their drivers see the field from behind the glass."},
    {"key": "auto_best", "label": "Which auto scores the most?", "type": "choice", "options": ["Left", "Centre", "Right"]},
    {"key": "auto_climb", "label": "Can it climb during auto?", "type": "bool"},
    {"key": "climb_max", "label": "Highest climb", "type": "choice", "options": ["None", "L1", "L2", "L3"]},
    {"key": "climb_secs", "label": "How long does the climb take?", "type": "choice", "options": ["Under 5 s", "5-10 s", "Over 10 s"]},
    {"key": "shoot_from", "label": "Where does it shoot from?", "type": "choice", "options": ["Close to the hub", "Anywhere in its zone", "While moving"]},
    {"key": "intake", "label": "Where does it pick up fuel?", "type": "choice", "options": ["Floor", "Outpost / human player", "Both"]},
    {"key": "capacity", "label": "How much fuel does it hold?", "type": "choice", "options": ["Unknown", "1-10", "11-30", "31+"]},
    {"key": "drivetrain", "label": "Drivetrain", "type": "choice", "options": ["Swerve", "Tank / West coast", "Other"],
     "help": "Swerve = every wheel turns, so it can drive sideways."},
    {"key": "shooter", "label": "Shooter", "type": "choice", "options": ["None", "Fixed", "Turret", "Adjustable hood", "Turret + hood"]},
    {"key": "status", "label": "Has anything broken or changed since the event started?", "type": "choice",
     "options": ["No", "Was broken, fixed now", "Still broken", "Changed / upgraded"]},
    {"key": "notes", "label": "Anything else they told you", "type": "text"},
]
CLIMB_FAILED = 4

ROLES = ["offense", "auto", "climb", "feed", "defense", "driving"]
# (source, weight, field).  epa: Statbotics breakdown.  scout: our match scouting summary.  bt: super-scout rating.  impact: the data-only
# defense regression.  video: the GPU worker.  pit: the pit interview.  official: TBA's per-robot fields (when TBA has them).
ROLE_SOURCES = {
    "offense": [("epa", 1.0, "total_fuel"), ("scout", 0.5, "output"), ("video", 1.0, "shoot_share")],
    "auto":    [("epa", 1.0, "auto_points"), ("scout", 0.5, "auto_fuel"), ("video", 1.0, "auto_fuel_est")],
    "climb":   [("epa", 1.0, "total_tower"), ("official", 1.5, "climb"), ("scout", 1.0, "climb"), ("pit", 0.5, "climb_max"),
                ("video", 1.0, "climb_level")],
    "feed":    [("bt", 1.5, "feed"), ("scout", 1.0, "feeder_rate"), ("pit", 0.3, "can_feed"), ("video", 1.0, "feed_share")],
    "defense": [("impact", 1.0, "defense"), ("bt", 1.5, "defense"), ("scout", 1.0, "defense"), ("video", 1.0, "defense_share")],
    "driving": [("bt", 1.5, "driving"), ("video", 1.0, "speed")],
}


# -------------------------------------------------------------------------------------------------------------------------------- maths
# (source, field) -> at or below this a team scores 0 for that source, instead of a percentile.
#   EPA tower: regression noise, not ability (at 2026cagle 33 of 37 teams were within +-1.2 of 0 and only four really climbed).
#   Climb levels: "never climbed" is 0 for everyone who never did; as a tie it would get the middle rank (~45) and a non-climber read as average.
FLOORS = {("epa", "total_tower"): 2.0, ("epa", "auto_tower"): 1.5, ("official", "climb"): 0.0, ("scout", "climb"): 0.0,
          ("pit", "climb_max"): 0.0, ("video", "climb_level"): 0.0}


def percentile(values: dict, floor: float | None = None) -> dict:
    """0-100 rank of each value among the others (ties share their average rank); a lone value is 50.  Values at or below `floor`
    score 0 (and still count as below everyone else)."""
    items = {k: v for k, v in values.items() if v is not None}
    if len(items) < 2:
        return {k: 50.0 for k in items}
    ordered = sorted(items.values())
    out = {}
    for k, v in items.items():
        if floor is not None and v <= floor:
            out[k] = 0.0
            continue
        below, equal = sum(x < v for x in ordered), sum(x == v for x in ordered)
        out[k] = 100.0 * (below + (equal - 1) / 2) / (len(ordered) - 1)
    return out


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting (a is small and, with the ridge term, never singular)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        for r in range(c + 1, n):
            f = m[r][c] / m[c][c]
            if f:
                for k in range(c, n + 1):
                    m[r][k] -= f * m[c][k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][k] * x[k] for k in range(r + 1, n))) / m[r][r]
    return x


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


# ----------------------------------------------------------------------------------------------------------------- data-only defense
def defense_impact(matches: list[dict], ridge: float = 3.0) -> dict:
    """{team: {"pts": points per match the opponents fell short of their EPAs, "n": matches}}.

    For every played match and each alliance A, the other alliance B's shortfall is  sum(B's pre-match EPAs) - B's score without fouls,
    centred on the event's average shortfall (EPA is biased a few points at every event).  Model: shortfall = sum of A's three robots'
    defense values.  Ridge regression keeps a team with few matches near 0.  A positive number = opponents score less against this robot."""
    rows = []
    for m in matches:
        res, pre = m.get("result") or {}, m.get("pre_epas") or {}
        if m.get("status") != "Completed" or not res:
            continue
        for a, b in (("red", "blue"), ("blue", "red")):
            bt = m["alliances"][b]["team_keys"]
            exp = [(pre.get(str(t)) or {}).get("epa") for t in bt]
            got = res.get(f"{b}_no_foul")
            if None in exp or got is None:
                continue
            rows.append((m["alliances"][a]["team_keys"], sum(exp) - got))
    if not rows:
        return {}
    bias = mean(y for _x, y in rows)
    teams = sorted({t for x, _y in rows for t in x})
    ix = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    ata = [[0.0] * n for _ in range(n)]
    aty = [0.0] * n
    count = [0] * n
    for x, y in rows:
        idx = [ix[t] for t in x]
        for i in idx:
            aty[i] += y - bias
            count[i] += 1
            for j in idx:
                ata[i][j] += 1.0
    for i in range(n):
        ata[i][i] += ridge
    beta = _solve(ata, aty)
    return {t: {"pts": round(beta[ix[t]], 1), "n": count[ix[t]]} for t in teams}


# --------------------------------------------------------------------------------------------------------------- super-scout rankings
def bradley_terry(rankings: list[list[int]], iters: int = 200, weights: list[float] | None = None) -> dict:
    """Ratings from many 1st/2nd/3rd orderings (each list = teams best first).  Every ordering gives pairwise wins; MM iterations
    (Hunter 2004) with one virtual win and loss per team against an average opponent, so a team seen once is not 100 or 0.
    `weights` (one per ordering) count a trusted scouter's orderings more.  Returns {team: log-strength} (0 = average)."""
    wins: dict = {}
    pairs: dict = {}
    for order, wt in zip(rankings, weights or [1.0] * len(rankings)):
        for i, w in enumerate(order):
            for loser in order[i + 1:]:
                wins[w] = wins.get(w, 0) + wt
                key = (min(w, loser), max(w, loser))
                pairs[key] = pairs.get(key, 0) + wt
    teams = {t for o in rankings for t in o}
    if not teams:
        return {}
    met: dict = {t: [] for t in teams}
    for (a, b), n in pairs.items():
        met[a].append((b, n))
        met[b].append((a, n))
    p = {t: 1.0 for t in teams}
    for _ in range(iters):
        new = {}
        for t in teams:
            denom = 2.0 / (p[t] + 1.0) + sum(n / (p[t] + p[o]) for o, n in met[t])   # first term: the virtual opponent of strength 1
            new[t] = (wins.get(t, 0) + 1.0) / denom
        g = math.exp(mean(math.log(v) for v in new.values()))
        p = {t: v / g for t, v in new.items()}
    return {t: round(math.log(v), 3) for t, v in p.items()}


def super_scout_ratings(scout_rows: list[dict], trust: dict | None = None) -> dict:
    """{category: {team: rating}} from the `ranks` stored with alliance-mode entries; `trust` = {scouter: weight}."""
    orders: dict = {c["key"]: {} for c in RANK_CATEGORIES}
    for r in scout_rows:
        for cat, pos in (r["data"].get("ranks") or {}).items():
            if cat in orders and isinstance(pos, int):
                orders[cat].setdefault((r["match_key"], r["scouter"]), []).append((pos, r["team"]))
    out = {}
    for cat, groups in orders.items():
        keep = [(k, v) for k, v in groups.items() if len(v) >= 2]
        out[cat] = bradley_terry([[t for _p, t in sorted(v)] for _k, v in keep], weights=[(trust or {}).get(k[1], 1.0) for k, _v in keep])
    return out


# ---------------------------------------------------------------------------------------------------------------------- summaries
def _wmean(pairs: list) -> float | None:
    """Weighted mean of (value, weight) pairs, None when there are none."""
    tw = sum(w for _v, w in pairs)
    return sum(v * w for v, w in pairs) / tw if pairs and tw else None


def scout_summary(rows: list[dict], trust: dict | None = None) -> dict:
    """One team's match-scouting entries -> the per-field averages the role scores use, each entry counted by its scouter's weight."""
    if not rows:
        return {"n": 0}
    trust = trust or {}
    wd = [(r["data"], trust.get(r["scouter"], 1.0)) for r in rows]
    d = [x for x, _w in wd]
    climbs = [x.get("climb") for x in d if x.get("climb") is not None]
    ok = [c for c in climbs if c in (1, 2, 3)]

    def avg(key, f=lambda v: v):
        m = _wmean([(f(x.get(key)), w) for x, w in wd if x.get(key) is not None and _num(f(x.get(key))) is not None])
        return None if m is None else round(m, 2)

    return {"n": len(d), "matches": len({r["match_key"] for r in rows}),
            "output": avg("output"), "accuracy": avg("accuracy"), "auto_fuel": avg("auto_fuel"), "defense": avg("defense"),
            "auto_climb_rate": round(_wmean([(float(bool(x.get("auto_climb"))), w) for x, w in wd]), 2),
            "feeder_rate": avg("role", lambda r: float(r == 1)),
            "defender_rate": avg("role", lambda r: float(r == 2)),
            "climb": avg("climb", lambda c: c if c in (1, 2, 3) else 0),
            "climb_rate": round(len(ok) / len(climbs), 2) if climbs else None,
            "climb_best": max(ok) if ok else 0,
            "climb_fails": sum(c == CLIMB_FAILED for c in climbs),
            "breakdown_rate": round(_wmean([(float(bool(x.get("broke_down"))), w) for x, w in wd]), 2),
            "broken_in": [{"match": r["match_key"], "scouter": r["scouter"]} for r in rows if r["data"].get("broke_down")],
            "notes": [{"match": r["match_key"], "scouter": r["scouter"], "text": r["data"]["notes"]}
                      for r in rows[-8:] if r["data"].get("notes")]}


def video_summary(rows: list[dict]) -> dict:
    """The worker's per-match metrics -> per-metric averages (see worker/README.md for the metric names)."""
    if not rows:
        return {"n": 0}
    keys = {k for r in rows for k, v in r["data"].items() if _num(v) is not None}
    out = {k: round(mean(r["data"][k] for r in rows if _num(r["data"].get(k)) is not None), 3) for k in keys}
    out["n"] = len(rows)
    return out


def build_profiles(team_events: list[dict], matches: list[dict], oprs: dict, scout_rows: list[dict], pit_rows: list[dict],
                   video_rows: list[dict], official: dict | None = None, trust: dict | None = None, photos: set | None = None) -> dict:
    """{team: profile} for every team at the event.  `official` = {team: {"climb": mean level}} from TBA per-robot fields, if any;
    `trust` = {scouter: weight} from crew.accuracy (missing = 1)."""
    def by_team(rows):
        out: dict = {}
        for r in rows:
            out.setdefault(r["team"], []).append(r)
        return out

    scouts, videos = by_team(scout_rows), by_team(video_rows)
    pits = {r["team"]: r["data"] for r in pit_rows}
    impact = defense_impact(matches)
    bt = super_scout_ratings(scout_rows, trust)
    official = official or {}
    prof = {}
    for te in team_events:
        t = te["team"]
        epa = te.get("epa") or {}
        bd = epa.get("breakdown") or {}
        st = epa.get("stats") or {}
        qual = (te.get("record") or {}).get("qual") or {}
        played = [m for m in matches if m.get("status") == "Completed" and m.get("comp_level") == "qm"
                  and any(t in m["alliances"][c]["team_keys"] for c in ("red", "blue"))]
        prof[t] = {"team": t, "name": te.get("team_name", ""), "epa": epa.get("total_points"), "breakdown": bd,
                   "trend": None if st.get("start") is None or epa.get("total_points") is None else round(epa["total_points"] - st["start"], 1),
                   "rank": qual.get("rank"), "record": f"{qual.get('wins', 0)}-{qual.get('losses', 0)}-{qual.get('ties', 0)}",
                   "rps": qual.get("rps"), "played": len(played), "opr": oprs.get("opr", {}).get(t), "dpr": oprs.get("dpr", {}).get(t),
                   "impact": impact.get(t), "bt": {c: v.get(t) for c, v in bt.items()},
                   "scout": scout_summary(scouts.get(t, []), trust), "video": video_summary(videos.get(t, [])), "pit": pits.get(t),
                   "official": official.get(t)}

    def value(p, src, field):
        v = {"epa": lambda: p["breakdown"].get(field), "scout": lambda: p["scout"].get(field), "video": lambda: p["video"].get(field),
             "pit": lambda: pit_value(p["pit"], field), "bt": lambda: p["bt"].get(field),
             "impact": lambda: (p["impact"] or {}).get("pts"), "official": lambda: (p["official"] or {}).get(field)}[src]()
        return float(v) if isinstance(v, bool) else _num(v)

    pcts = {role: {src: percentile({t: value(p, src, f) for t, p in prof.items()}, FLOORS.get((src, f)))
                   for src, _w, f in srcs} for role, srcs in ROLE_SOURCES.items()}
    overall = percentile({t: p["epa"] for t, p in prof.items()})
    # every team's EPA moves during an event (early in the season they nearly all rise), so "rising" is measured against the field
    trends = sorted(p["trend"] for p in prof.values() if p["trend"] is not None)
    mid = trends[len(trends) // 2] if trends else 0.0
    for p in prof.values():
        p["trend_rel"] = None if p["trend"] is None else round(p["trend"] - mid, 1)
    for t, p in prof.items():
        p["roles"], p["evidence"] = {}, {}
        for role, srcs in ROLE_SOURCES.items():
            parts = [(pcts[role][src][t], w, src) for src, w, _f in srcs if t in pcts[role][src]]
            p["roles"][role] = round(sum(v * w for v, w, _s in parts) / sum(w for _v, w, _s in parts), 1) if parts else None
            p["evidence"][role] = [s for _v, _w, s in parts]
        p["overall"] = round(overall.get(t, 0.0), 1)
        p["pit_check"] = pitplan.validate(p)
        p["photo"] = t in (photos or set())
        p["flags"] = flags(p)
    # "not scouted" marks the gaps once scouting has started; before that it would be on every team and say nothing
    seen = {t for t, p in prof.items() if p["scout"].get("n", 0) + p["video"].get("n", 0)}
    if seen:
        for t, p in prof.items():
            if t not in seen:
                p["flags"].append("not scouted")
    return prof


def pit_value(pit: dict | None, field: str):
    """A pit answer as a number for the role scores.  "can_feed" comes from the roles they said they can play (older entries stored it
    as its own yes/no)."""
    pit = pit or {}
    if field == "can_feed":
        return pit["can_feed"] if "can_feed" in pit else (1 in pit["roles"]) if "roles" in pit else None
    return pit.get(field)


def flags(p: dict) -> list[str]:
    """Short warnings worth a glance in a table."""
    s, out = p["scout"], [c["flag"] for c in p.get("pit_check", []) if c["flag"]]
    if s.get("n", 0) >= 2 and s["breakdown_rate"] >= 0.25:
        out.append(f"broke down {round(s['breakdown_rate'] * 100)}%")
    if s.get("climb_fails", 0) >= 2:
        out.append(f"{s['climb_fails']} failed climbs")
    if p.get("trend_rel") is not None and p["epa"] and p["trend_rel"] >= max(10.0, 0.2 * p["epa"]):
        out.append(f"rising +{p['trend_rel']:.0f} vs field")
    if (p["impact"] or {}).get("pts", 0) >= 15:
        out.append("suppresses opponents")
    return out


# --------------------------------------------------------------------------------------------------------------------------- picking
def complement_weights(weights: dict, us: dict | None) -> dict:
    """Shift the pick-list weights toward what OUR robot is weak at: a role where we sit at the 20th percentile counts 1.6x, one where we
    are at the 90th counts 0.6x (there is only one tower and one fuel supply, so doubling our strength is worth less than covering a hole)."""
    if not us:
        return dict(weights)
    out = dict(weights)
    for r in ROLES:
        if us["roles"].get(r) is not None:
            out[r] = float(weights.get(r, 0)) * (1.0 + (50.0 - us["roles"][r]) / 50.0 * 0.6)
    return out


def rank(profiles: dict, weights: dict, dnp: list, taken: list | None = None) -> list[dict]:
    """The pick list: teams ordered by the weighted role scores (a missing role counts as the event median, 50, not 0).
    `dnp` teams go last and are marked; `taken` teams (already on an alliance) are dropped."""
    w = {k: max(0.0, float(weights.get(k, 0))) for k in ROLES + ["overall"]}
    wsum = sum(w.values()) or 1.0
    out = []
    for t, p in profiles.items():
        if t in (taken or []):
            continue
        score = sum(w[r] * (p["roles"][r] if p["roles"][r] is not None else 50.0) for r in ROLES) + w["overall"] * p["overall"]
        out.append({"team": t, "name": p["name"], "score": round(score / wsum, 1), "overall": p["overall"], "roles": p["roles"],
                    "epa": p["epa"], "rank": p["rank"], "flags": p["flags"], "dnp": t in dnp})
    out.sort(key=lambda x: (x["dnp"], -x["score"]))
    return out


def draft_sim(profiles: dict, team: int, alliances: int = 8, rounds: int = 2, runs: int = 400, seed: int = 2429) -> dict:
    """Monte Carlo of alliance selection, to answer "will they still be there at our pick?".

    Captains are the top `alliances` by current rank.  Other captains are assumed to pick the best robot BY EPA as they perceive it
    (EPA plus noise worth 1/4 of the event's EPA spread: they scout too, and disagree).  Picks run serpentine; a captain picked by a higher
    captain leaves, and the next-ranked unpicked team becomes a captain.  Declines are ignored.  Returns, per pick we get, how often each team
    was still available; if we are not a captain, how often we were picked and by whom."""
    order = sorted((t for t, p in profiles.items() if p["rank"]), key=lambda t: profiles[t]["rank"])
    if len(order) < alliances * (rounds + 1) or team not in profiles:
        return {"ok": False, "message": "rankings are not available yet"}
    epas = {t: profiles[t]["epa"] or 0.0 for t in order}
    noise = 0.25 * (pstdev(epas.values()) or 1.0)
    rng = random.Random(seed)
    avail_at: list[dict] = [dict() for _ in range(rounds)]
    our_pick_seen = [0] * rounds
    picked_by: dict = {}
    times_picked = 0
    for _ in range(runs):
        perceived = {t: epas[t] + rng.gauss(0, noise) for t in order}
        pool = list(order)                                  # teams not on an alliance yet, best rank first
        caps = [pool.pop(0) for _ in range(alliances)]
        for rnd in range(rounds):
            for slot in (range(alliances) if rnd % 2 == 0 else range(alliances - 1, -1, -1)):
                cap = caps[slot]
                # round 1: a lower-seeded captain may be asked too (they have not picked yet)
                choices = pool + caps[slot + 1:] if rnd == 0 else pool
                if cap == team:
                    our_pick_seen[rnd] += 1
                    for t in choices:
                        avail_at[rnd][t] = avail_at[rnd].get(t, 0) + 1
                    best = max(choices, key=lambda t: epas[t])         # we pick from our own list; EPA stands in for it here
                else:
                    best = max(choices, key=lambda t: perceived[t])
                if best in caps:                                         # a lower captain accepted: the seeds below move up one
                    caps.remove(best)
                    caps.append(pool.pop(0))
                else:
                    pool.remove(best)
                if best == team:
                    times_picked += 1
                    picked_by[cap] = picked_by.get(cap, 0) + 1
    out = {"ok": True, "runs": runs, "our_rank": profiles[team]["rank"], "captain": team in order[:alliances],
           "picks": [{"round": i + 1, "seen": our_pick_seen[i],
                      "available": sorted(({"team": t, "p": round(n / max(1, our_pick_seen[i]), 2)} for t, n in avail_at[i].items()),
                                          key=lambda x: -(profiles[x["team"]]["epa"] or 0))[:24]}
                     for i in range(rounds) if our_pick_seen[i]]}
    out["picked_rate"] = round(times_picked / runs, 2)
    out["picked_by"] = sorted(({"captain": c, "p": round(n / runs, 2)} for c, n in picked_by.items()), key=lambda x: -x["p"])[:5]
    return out


# --------------------------------------------------------------------------------------------------------------------------- matches
def upcoming(matches: list[dict], team: int) -> list[dict]:
    ours = [m for m in matches if m["status"] != "Completed" and any(team in m["alliances"][c]["team_keys"] for c in ("red", "blue"))]
    return sorted(ours, key=lambda m: (m.get("predicted_time") or m.get("time") or 0, m.get("match_number", 0)))


def plan(profiles: dict, matches: list[dict], team: int, scouters: int, horizon: int) -> dict:
    """Where to point a small number of scouters.

    For each upcoming match of ours, the alliance(s) worth watching: a super-scouter covers a whole alliance, so with one scouter we watch
    the alliance whose robots we know least about, weighted by how strong they look (opponents of a future match AND likely pick-list
    candidates are both worth knowing).  Also: matches NOT involving us that contain the most unknown strong robots, to fill gaps between
    our own matches, and the strong teams still barely seen."""
    obs = {t: p["scout"].get("matches", 0) + p["video"].get("n", 0) for t, p in profiles.items()}

    def value(t):
        return 0.0 if t == team else (25 + profiles.get(t, {"overall": 0})["overall"]) / (1 + obs.get(t, 0)) ** 1.5

    def alliance_value(m, c):
        return sum(value(t) for t in m["alliances"][c]["team_keys"])

    rows = []
    soon = upcoming(matches, team)[:horizon]
    soon_teams = {t for m in soon for c in ("red", "blue") for t in m["alliances"][c]["team_keys"]}
    pending = [m for m in matches if m["status"] != "Completed" and m.get("comp_level") == "qm"]
    pending.sort(key=lambda m: (m.get("predicted_time") or m.get("time") or 0, m.get("match_number", 0)))
    for m in pending[:horizon * 6]:
        # a team we meet soon is worth twice as much to watch now
        score = {c: sum(value(t) * (2.0 if t in soon_teams else 1.0) for t in m["alliances"][c]["team_keys"]) for c in ("red", "blue")}
        watch = sorted(score, key=lambda c: -score[c])[:max(1, min(2, scouters))]
        rows.append({"match": m["key"], "name": m.get("match_name"), "time": m.get("predicted_time") or m.get("time"),
                     "ours": m in soon, "watch": watch, "value": round(sum(score[c] for c in watch), 1),
                     "red": m["alliances"]["red"]["team_keys"], "blue": m["alliances"]["blue"]["team_keys"]})
    gaps = sorted(profiles, key=lambda t: -value(t) if obs[t] < 2 else 0)
    return {"matches": rows,
            "unscouted_strong": [{"team": t, "overall": profiles[t]["overall"], "known": obs[t]} for t in gaps if obs[t] < 2 and t != team][:12]}


def brief(profiles: dict, m: dict, team: int, odds: dict | None = None) -> dict:
    """A pre-match strategy card for one match: who carries each alliance, who to defend, who defends, the climb plan and the odds."""
    color = "red" if team in m["alliances"]["red"]["team_keys"] else "blue" if team in m["alliances"]["blue"]["team_keys"] else ""
    sides = {}
    for c in ("red", "blue"):
        ts = [t for t in m["alliances"][c]["team_keys"] if t in profiles]
        sides[c] = [{"team": t, "name": profiles[t]["name"], "epa": profiles[t]["epa"], "roles": profiles[t]["roles"],
                     "fuel": profiles[t]["breakdown"].get("total_fuel"), "tower": profiles[t]["breakdown"].get("total_tower"),
                     "climb_best": profiles[t]["scout"].get("climb_best"), "climb_rate": profiles[t]["scout"].get("climb_rate"),
                     "flags": profiles[t]["flags"]} for t in ts]
    tips = []
    if color:
        them = "blue" if color == "red" else "red"
        opp = sides[them]
        if opp:
            star = max(opp, key=lambda x: x["fuel"] or 0)
            share = (star["fuel"] or 0) / max(1e-6, sum((x["fuel"] or 0) for x in opp))
            if share >= 0.45:
                tips.append(f"{star['team']} carries {share:.0%} of their fuel EPA: worth a defender during their active shift")
            dfd = max(opp, key=lambda x: x["roles"]["defense"] or 0)
            if (dfd["roles"]["defense"] or 0) >= 70:
                tips.append(f"{dfd['team']} rates as a defender ({dfd['roles']['defense']:.0f}): plan an escape route / a feeder")
        mine = sides[color]
        weak = [x for x in mine if x["team"] != team and (x["roles"]["offense"] or 0) < 35 and (x["roles"]["feed"] or 0) >= 50]
        for x in weak:
            tips.append(f"{x['team']} scores little but can feed: ask them to pass during our inactive shift")
        broke = [x["team"] for x in mine if any(f.startswith("broke") for f in x["flags"])]
        if broke:
            tips.append(f"reliability risk on our side: {', '.join(map(str, broke))}")
    pred = m.get("pred") or {}
    return {"match": m["key"], "name": m.get("match_name"), "ours": color, "time": m.get("predicted_time") or m.get("time"),
            "red": sides["red"], "blue": sides["blue"], "tips": tips,
            "statbotics": {"red_win": pred.get("red_win_prob"), "red": pred.get("red_score"), "blue": pred.get("blue_score"),
                           "rp": {c: [pred.get(f"{c}_rp_{i}") for i in (1, 2, 3)] for c in ("red", "blue")}},
            "match13": odds, "result": m.get("result"), "video": m.get("video")}

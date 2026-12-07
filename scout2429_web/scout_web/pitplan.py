"""
Pit scouting for one or two younger scouts: WHERE to go next and WHAT to ask there, both worked out from the data, so a first-year
student can do a useful pit visit without knowing strategy.

VISIT LIST.  Every team gets a priority from what we need to know before OUR next matches and the pick list:
    partner in one of our next 3 matches   we need their autos (start lanes) and the roles they can play, for the Strategy page
    on the pick list (top 16)              we need to know they are reliable and what they would do in the playoffs
    opponent in one of our next 3 matches  what to expect
    not visited yet / questions still open
A team whose next match starts within QUEUE_MIN minutes (or is being played) is shown as busy: drive teams are in the queue, not the
pit.  "I'm on it" claims a team for CLAIM_MIN minutes so two scouts don't interview the same pit.

QUESTIONS.  Besides the short standard form, each team gets the few questions its own data raises, worded so a younger scout can just
read them out: a climb the pit claims but the field has never shown, a breakdown our scouts saw, an auto that doesn't always score,
EPA that jumped or fell during the event, and, for pick candidates, whether they would defend or feed.

VALIDATION.  validate() compares what the pit said with what the field showed (TBA's per-robot climbs, our scouts' roles) and gives
short flags for the Teams / Picks / Strategy pages: "claims L3, not seen", "says fixed", "still broken", "won't defend".
"""
from __future__ import annotations

from .sources import level_of

QUEUE_MIN = 20
CLAIM_MIN = 15
LANES = ["Left", "Centre", "Right"]


def field_record(official: dict | None) -> dict:
    """{"levels": [endgame level per match], "auto": [climbed in auto per match]} from TBA's per-robot fields for one team."""
    levels, auto = [], []
    for name, vals in ((official or {}).get("fields") or {}).items():
        low = name.lower()
        if not any(w in low for w in ("tower", "climb", "endgame", "end_game")):
            continue
        lv = [x for x in map(level_of, vals) if x is not None]
        if "auto" in low:
            auto += [x > 0 for x in lv]
        else:
            levels += lv
    return {"levels": levels, "auto": auto}


def questions(p: dict, partner_soon: bool, candidate: bool, auto_works: tuple | None) -> list[dict]:
    """The extra questions this team's data raises.  `auto_works` = (matches its auto scored, matches played)."""
    pit, s, rec = p.get("pit") or {}, p["scout"], field_record(p.get("official"))
    out = []
    claim = pit.get("climb_max")
    if isinstance(claim, int) and claim > 0 and len(rec["levels"]) >= 3 and max(rec["levels"]) < claim:
        out.append({"id": "climb_claim", "q": f"Last time they said the robot can climb L{claim}, but we haven't seen it on the field. "
                    f"Will they try L{claim} in their next matches?", "options": ["Yes, every match", "Sometimes", "No"],
                    "why": f"TBA: best L{max(rec['levels'])} in {len(rec['levels'])} matches"})
    if pit.get("auto_climb") is True and len(rec["auto"]) >= 4 and not any(rec["auto"]):
        out.append({"id": "auto_climb_claim", "q": "They said the robot can climb in auto, but we haven't seen it yet. Do they plan to?",
                    "options": ["Yes", "No"], "why": f"TBA: no auto climb in {len(rec['auto'])} matches"})
    broke = [n["match"].split("_")[-1] for n in s.get("broken_in", [])]
    if s.get("n", 0) >= 2 and (s.get("breakdown_rate") or 0) >= 0.2:
        out.append({"id": "broke", "q": "Our scouts saw the robot stop or break" + (f" in {', '.join(broke[-3:])}" if broke else "")
                    + ". Is it fixed now? What was it?", "options": ["Fixed", "Still a problem", "Didn't happen"], "note": True,
                    "why": f"broke down in {round(s['breakdown_rate'] * 100)}% of scouted matches"})
    if auto_works and auto_works[1] >= 4 and auto_works[0] / auto_works[1] < 0.6:
        out.append({"id": "auto_best", "q": "Their auto doesn't always score. Which starting spot has their most reliable auto?",
                    "options": LANES + ["Not sure"], "why": f"auto scored in {auto_works[0]} of {auto_works[1]} matches"})
    if (p.get("trend_rel") or 0) >= 10:
        out.append({"id": "rising", "q": "Their scoring went up a lot during this event. What did they change?", "text": True,
                    "why": f"EPA +{p['trend_rel']:.0f} more than the field"})
    elif (p.get("trend_rel") or 0) <= -10:
        out.append({"id": "falling", "q": "Their scoring dropped during this event. Is something wrong with the robot?",
                    "options": ["Something broke", "Changed strategy", "Not sure"], "note": True,
                    "why": f"EPA {p['trend_rel']:.0f} vs the field"})
    if candidate:
        out.append({"id": "playoff_defend", "q": "If we picked them for the playoffs, would they play defense if we asked?",
                    "options": ["Yes", "Maybe", "No"], "why": "pick-list candidate"})
        out.append({"id": "playoff_feed", "q": "Could they pass fuel to a partner instead of shooting, if we asked?",
                    "options": ["Yes", "Maybe", "No"], "why": "pick-list candidate"})
    if partner_soon and not pit.get("autos"):
        out.append({"id": "autos_now", "q": "We play with them soon: which starting spots have an auto? (left / centre / right from the drivers' view)",
                    "options": LANES, "multi": True, "why": "partner in one of our next matches; the Strategy page needs it"})
    return out


def validate(p: dict) -> list[dict]:
    """What the pit said vs what the field showed: [{"text", "flag", "level": "warn"|"good"|"info"}]."""
    pit = p.get("pit") or {}
    if not pit:
        return []
    s, rec, ans = p["scout"], field_record(p.get("official")), pit.get("checks") or {}
    out = []
    claim = pit.get("climb_max")
    if isinstance(claim, int) and claim > 0 and len(rec["levels"]) >= 3:
        best = max(rec["levels"])
        hit = sum(x >= claim for x in rec["levels"])
        if best < claim:
            out.append({"text": f"pit says L{claim}; on the field best L{best} in {len(rec['levels'])} matches", "flag": f"claims L{claim}, not seen", "level": "warn"})
        else:
            out.append({"text": f"pit says L{claim}; reached it in {hit} of {len(rec['levels'])}", "flag": "", "level": "good"})
    if pit.get("auto_climb") is True and len(rec["auto"]) >= 4 and not any(rec["auto"]):
        out.append({"text": "pit says it climbs in auto; never seen", "flag": "auto climb not seen", "level": "warn"})
    roles = pit.get("roles") or []
    if s.get("n", 0) >= 4:
        if 2 in roles and (s.get("defender_rate") or 0) == 0:
            out.append({"text": "says it can defend; our scouts haven't seen it defend", "flag": "", "level": "info"})
        if 1 in roles and (s.get("feeder_rate") or 0) == 0:
            out.append({"text": "says it can feed; our scouts haven't seen it feed", "flag": "", "level": "info"})
    if roles and 2 not in roles:
        out.append({"text": "doesn't want to play defense", "flag": "won't defend", "level": "info"})
    if ans.get("playoff_defend") == 2:
        out.append({"text": "won't defend in the playoffs", "flag": "won't defend", "level": "info"})
    status = pit.get("status")
    if status == 2:
        out.append({"text": "pit: something is still broken" + (f" ({pit['notes']})" if pit.get("notes") else ""), "flag": "still broken", "level": "warn"})
    elif status == 1 or ans.get("broke") == 0:
        out.append({"text": "pit: was broken, says it's fixed", "flag": "says fixed", "level": "good"})
    if ans.get("broke") == 1:
        out.append({"text": "pit: the breakdown is still a problem", "flag": "still broken", "level": "warn"})
    if ans.get("climb_claim") == 2:
        out.append({"text": f"won't try L{claim} after all", "flag": "", "level": "info"})
    keep, flags = [], set()                    # one entry per flag ("won't defend" can come from two answers)
    for x in out:
        if x["flag"] and x["flag"] in flags:
            continue
        flags.add(x["flag"])
        keep.append(x)
    return keep


def lanes_from_pit(pit: dict | None) -> list[str]:
    """Start lanes the pit says it has autos from, best first: ["left", "centre"]."""
    pit = pit or {}
    have = [LANES[i].lower() for i in pit.get("autos") or [] if 0 <= i < 3]
    best = (pit.get("checks") or {}).get("auto_best", pit.get("auto_best"))
    if isinstance(best, int) and 0 <= best < 3:
        b = LANES[best].lower()
        have = [b] + [x for x in have if x != b]
    return have


def visit_plan(profiles: dict, matches: list[dict], team: int, pick_order: list[int], claims: dict, now: float,
               auto_works: dict) -> list[dict]:
    """Every team but us, in the order a pit scout should visit them."""
    ours = sorted((m for m in matches if m["status"] != "Completed" and team in m["alliances"]["red"]["team_keys"] + m["alliances"]["blue"]["team_keys"]),
                  key=lambda m: m.get("predicted_time") or m.get("time") or 0)[:3]
    partner, opponent = {}, {}
    for m in ours:
        c = "red" if team in m["alliances"]["red"]["team_keys"] else "blue"
        for t in m["alliances"][c]["team_keys"]:
            partner.setdefault(t, m.get("match_name") or m["key"])
        for t in m["alliances"]["blue" if c == "red" else "red"]["team_keys"]:
            opponent.setdefault(t, m.get("match_name") or m["key"])
    candidates = [t for t in pick_order if t != team][:16]
    nxt: dict = {}
    for m in sorted((m for m in matches if m["status"] != "Completed"), key=lambda m: m.get("predicted_time") or m.get("time") or 0):
        for t in m["alliances"]["red"]["team_keys"] + m["alliances"]["blue"]["team_keys"]:
            nxt.setdefault(t, m)
    out = []
    for t, p in profiles.items():
        if t == team:
            continue
        qs = questions(p, t in partner, t in candidates, auto_works.get(t))
        answered = (p.get("pit") or {}).get("checks") or {}
        open_q = [q for q in qs if q["id"] not in answered]
        reasons, pri = [], 0.0
        if t in partner:
            reasons.append(f"our partner in {partner[t]}")
            pri += 50
        if t in candidates:
            reasons.append(f"pick list #{candidates.index(t) + 1}")
            pri += 30 - candidates.index(t)
        if t in opponent:
            reasons.append(f"opponent in {opponent[t]}")
            pri += 12
        visited = bool(p.get("pit"))
        if not visited:
            reasons.append("not visited yet")
            pri += 20
        pri += 6 * len(open_q)
        busy = None
        m = nxt.get(t)
        when = (m.get("predicted_time") or m.get("time")) if m else None
        if when and when - now < QUEUE_MIN * 60 and when - now > -10 * 60:
            busy = f"in the queue / on the field: come back after {m.get('match_name') or m['key']}"
        c = claims.get(str(t))
        claimed = c["scouter"] if c and now - c["ts"] < CLAIM_MIN * 60 else None
        done = visited and not open_q
        out.append({"team": t, "name": p["name"], "priority": round(pri, 1), "reasons": reasons, "visited": visited, "done": done,
                    "busy": busy, "claimed_by": claimed, "questions": qs, "open": len(open_q), "photo": bool(p.get("photo")),
                    "validation": p.get("pit_check", [])})
    out.sort(key=lambda x: (x["done"], x["busy"] is not None, -x["priority"]))
    return out

"""
Match odds from match13.com: who plays on each alliance, the predicted score, the chance each alliance wins, the ranking-point odds and
each robot's expected points (xP), shown next to the match's log, video and report.

    GET https://actions.match13.com/v1/matches/<TBA match key>      Authorization: Bearer m13_live_...

The answer holds the prediction (`pred`: redScore, blueScore, winProb = the RED alliance's chance, redRp1..3, blueRp1..3) and `teams`, the xP of
every robot in the match, but not which alliance each robot is on: that comes from The Blue Alliance (replay.tba_lookup).  The key stays on
the server; the browser only sees what normalize() returns.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

BASE = "https://actions.match13.com"
RP_NAMES = ("Energized", "Supercharged", "Traversal")           # 2026 ranking points, in match13's order (rp1..rp3)


def _http_get(url: str, api_key: str, timeout: float = 15.0) -> bytes:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json", "User-Agent": "scope2429-web"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _tba_get(url: str, api_key: str, timeout: float = 15.0) -> bytes:
    req = urllib.request.Request(url, headers={"X-TBA-Auth-Key": api_key, "Accept": "application/json", "User-Agent": "scope2429-web"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def tba_result(match_key: str, tba_key: str, http_get=None) -> dict | None:
    """The final score from The Blue Alliance: {"red": 520, "blue": 339}; None when it is not played yet, or there is no key / answer."""
    if not (match_key and tba_key):
        return None
    try:
        d = json.loads((http_get or _tba_get)(f"https://www.thebluealliance.com/api/v3/match/{match_key}/simple", tba_key))
        red, blue = d["alliances"]["red"]["score"], d["alliances"]["blue"]["score"]
    except Exception:  # noqa - offline, 404, odd body: the odds are shown without a result
        return None
    return {"red": red, "blue": blue} if red is not None and blue is not None and red >= 0 and blue >= 0 else None


def normalize(raw: dict, alliances: dict | None = None, ours: str = "", result: dict | None = None) -> dict:
    """The page's view of match13's answer.  `alliances` is {"red": ["254", ...], "blue": [...]} from TBA (empty lists when unknown)."""
    pred = raw.get("pred") or {}
    al = {c: [str(t) for t in (alliances or {}).get(c, [])] for c in ("red", "blue")}
    red_win = pred.get("winProb")

    def side(color: str, win):
        return {"teams": al[color], "score": pred.get(f"{color}Score"), "win": win,
                "rp": [pred.get(f"{color}Rp{i}") for i in (1, 2, 3)]}

    xp = {}
    for team, v in (raw.get("teams") or {}).items():
        xp[str(team)] = {"xp": v.get("xpPre"), "auto": v.get("xAutoPre"), "tele": v.get("xTelePre"), "end": v.get("xEndPre")}
    return {"key": raw.get("key", ""), "ours": ours if ours in ("red", "blue") else "",
            "red": side("red", red_win), "blue": side("blue", None if red_win is None else 1.0 - red_win),
            "result": result, "xp": xp, "rp_names": list(RP_NAMES), "alliances_known": bool(al["red"] or al["blue"])}


def fetch(match_key: str, api_key: str, alliances: dict | None = None, ours: str = "", http_get=_http_get, result: dict | None = None) -> dict:
    """The stored state for a match: {"status": "ready", ...} / "none" (match13 has nothing for it) / "failed" (with the reason)."""
    import time
    if not match_key:
        return {"status": "none", "message": "this log is not a qualification or playoff match"}
    if not api_key:
        return {"status": "none", "message": "the server has no MATCH13_API_KEY"}
    try:
        raw = json.loads(http_get(f"{BASE}/v1/matches/{match_key}", api_key))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"status": "none", "message": "match13 has no prediction for this match (yet)"}
        reason = {401: "match13 rejected the key (MATCH13_API_KEY on the server)", 429: "match13 rate limit reached; try again in a minute"}
        return {"status": "failed", "message": reason.get(e.code, f"match13 answered {e.code}")}
    except Exception as e:  # noqa - offline, timeout, not JSON
        return {"status": "failed", "message": f"could not reach match13 ({type(e).__name__})"}
    return {"status": "ready", "at": time.time(), **normalize(raw, alliances, ours, result)}

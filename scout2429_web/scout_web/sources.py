"""
The three public data sources, each behind a small disk cache.

  Statbotics  api.statbotics.io/v3   no key.  EPA per team with the game's own breakdown (2026: auto_fuel, endgame_tower, ...), the full match
                                     list with alliances, results, predictions and the YouTube video id.
  TBA         thebluealliance.com    key (TBA_AUTH_KEY).  OPR / DPR and the official rankings; optional.
  match13     actions.match13.com    key (MATCH13_API_KEY).  Per-match predicted score, win odds, ranking-point odds and each robot's xP.

Venue wifi is bad, so a failed request falls back to the last good answer however old it is, and the caller is told it was stale.
When Statbotics itself cannot be reached (or does not have the event yet: a new season's first events), fallback() rebuilds its two answers
from The Blue Alliance (the schedule, results, rankings, videos) and match13 (each robot's expected points, in place of EPA).
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request

M13_BASE = "https://actions.match13.com"
TBA_BASE = "https://www.thebluealliance.com/api/v3"
TTL = {"statbotics_teams": 300, "statbotics_matches": 90, "statbotics_event": 600, "tba": 300, "match13": 600,
       "statbotics_year": 7 * 86400, "tba_year": 7 * 86400}   # a finished season's numbers do not change
DOWN_S = 300                                # Statbotics answered with a server error or not at all: leave it alone this long


def level_of(v) -> int | None:
    """A climb value as a level: "Level3" / "L2" / 1 -> 3 / 2 / 1;  "None" / "NONE" / "No" -> 0;  anything else (a bool, text) -> None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int) and 0 <= v <= 4:
        return v
    if isinstance(v, str):
        if v.strip().lower() in ("none", "no", "false", ""):
            return 0
        d = re.search(r"([1-4])\s*$", v)
        return int(d.group(1)) if d else None
    return None


def http_get(url: str, headers: dict | None = None, timeout: float = 15.0) -> bytes:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "scout2429-web", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


class Sources:
    def __init__(self, settings, store, http=http_get) -> None:
        self.s, self.store, self.http = settings, store, http
        self.stale: set[str] = set()            # sources whose last answer was served from the cache because the request failed
        self.substitute: set[str] = set()       # events shown from The Blue Alliance + match13 because Statbotics could not be reached
        self.down_until = 0.0                   # Statbotics failed (5xx, timeout, no network): not asked again before this time

    def _cached(self, name: str, key: str, ttl: float, fetch):
        hit = self.store.cache_get(key)
        if hit and time.time() - hit[0] < ttl:
            self.stale.discard(name)
            return hit[1]
        sb = name.startswith("statbotics")
        try:
            if sb and time.time() < self.down_until:   # it failed a moment ago: each try costs 10+ s when it is down, so do not wait again
                raise OSError("Statbotics was not answering a moment ago")
            body = fetch()
        except Exception as e:  # noqa - offline, 404, rate limit: use whatever we had
            if sb and not (isinstance(e, urllib.error.HTTPError) and e.code < 500) and time.time() >= self.down_until:
                self.down_until = time.time() + DOWN_S   # a 404 is an answer (no such event yet); a 5xx or a timeout means it is down
            if hit:
                self.stale.add("statbotics" if sb else name)
                return hit[1]
            raise
        self.store.cache_put(key, body)
        self.stale.discard(name)
        return body

    def _json(self, url: str, headers: dict | None = None):
        return json.loads(self.http(url, headers))

    # ------------------------------------------------------------------ Statbotics
    def team_events(self, event: str) -> list[dict]:
        url = f"{self.s.statbotics_url}/team_events?event={event}&limit=1000"
        return self._cached("statbotics", url, TTL["statbotics_teams"], lambda: self._json(url))

    def matches(self, event: str) -> list[dict]:
        url = f"{self.s.statbotics_url}/matches?event={event}&limit=1000"
        return self._cached("statbotics", url, TTL["statbotics_matches"], lambda: self._json(url))

    def event(self, event: str) -> dict:
        url = f"{self.s.statbotics_url}/event/{event}"
        return self._cached("statbotics", url, TTL["statbotics_event"], lambda: self._json(url))

    def team_year(self, team: int, year: int) -> dict | None:
        """A team's EPA for a whole season: {"total_points", "breakdown": {auto_points, teleop_points, endgame_points, total_points}}, or None
        (a rookie, or Statbotics unreachable with nothing saved).  Only the game-independent parts of the breakdown are kept: last season's
        game pieces mean nothing in this one."""
        url = f"{self.s.statbotics_url}/team_year/{team}/{year}"
        def ask():
            try:
                return self._json(url)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return {"none": True}               # did not play that season (a rookie): kept, so it is not asked again
                raise
        try:
            raw = self._cached("statbotics_year", url, TTL["statbotics_year"], ask)
        except Exception:  # noqa - Statbotics unreachable and nothing saved
            return None
        epa = (raw or {}).get("epa") or {}
        bd = epa.get("breakdown") or {}
        tot = bd.get("total_points")
        if not isinstance(tot, (int, float)):
            tp = epa.get("total_points")
            tot = tp.get("mean") if isinstance(tp, dict) else tp
        if not isinstance(tot, (int, float)):
            return None
        keep = {k: bd[k] for k in ("auto_points", "teleop_points", "endgame_points", "total_points") if isinstance(bd.get(k), (int, float))}
        return {"total_points": tot, "breakdown": {**keep, "total_points": tot}}

    def team_years(self, teams, year: int) -> dict:
        """team_year() for many teams at once (a few at a time: an event's 40 teams are 40 questions, asked once a week)."""
        from concurrent.futures import ThreadPoolExecutor
        teams = list(teams)
        with ThreadPoolExecutor(max_workers=8) as pool:
            return dict(zip(teams, pool.map(lambda t: self.team_year(t, year), teams)))

    def _tba_year(self, path: str):
        """A TBA answer about a finished season, kept a week; None without a key or an answer."""
        if not self.s.tba_auth_key:
            return None
        url = f"{TBA_BASE}{path}"
        try:
            return self._cached("tba", url, TTL["tba_year"], lambda: self._json(url, {"X-TBA-Auth-Key": self.s.tba_auth_key}))
        except Exception:  # noqa
            return None

    def tba_team_years(self, teams, year: int) -> dict:
        """Last season's strength from The Blue Alliance, for when Statbotics is down: each team's best event OPR that season, with the
        auto / teleop split from that event's component OPRs (whichever of TBA's fields say auto / teleop points).  Same shape as
        team_year(); None for a team with no events that season."""
        from concurrent.futures import ThreadPoolExecutor
        teams = list(teams)
        with ThreadPoolExecutor(max_workers=8) as pool:
            keys = dict(zip(teams, pool.map(lambda t: self._tba_year(f"/team/frc{t}/events/{year}/keys") or [], teams)))
            events = sorted({k for ks in keys.values() for k in ks})
            oprs = dict(zip(events, pool.map(lambda e: (self._tba_year(f"/event/{e}/oprs") or {}).get("oprs") or {}, events)))
            coprs = dict(zip(events, pool.map(lambda e: self._tba_year(f"/event/{e}/coprs") or {}, events)))

        def field(cp: dict, *words):              # the whole-phase field ("totalAutoPoints") before a part of it ("autoFuelPoints")
            hits = sorted((k for k, v in cp.items() if isinstance(v, dict) and all(w in k.lower() for w in words)),
                          key=lambda k: ("total" not in k.lower(), len(k)))
            return cp[hits[0]] if hits else {}
        out = {}
        for t in teams:
            best = max(((oprs[e].get(f"frc{t}"), e) for e in keys[t] if isinstance(oprs[e].get(f"frc{t}"), (int, float))), default=None)
            if not best:
                out[t] = None
                continue
            opr, e = best
            bd = {"total_points": round(opr, 1)}
            for name, words in (("auto_points", ("auto", "point")), ("teleop_points", ("tele", "point"))):
                v = field(coprs[e], *words).get(f"frc{t}")
                if isinstance(v, (int, float)):
                    bd[name] = round(v, 1)
            out[t] = {"total_points": round(opr, 1), "breakdown": bd}
        return out

    # ------------------------------------------------------------------ TBA (optional)
    def tba(self, path: str):
        """A TBA answer, or None without a key / when TBA has nothing."""
        if not self.s.tba_auth_key:
            return None
        url = f"{TBA_BASE}{path}"
        try:
            return self._cached("tba", url, TTL["tba"], lambda: self._json(url, {"X-TBA-Auth-Key": self.s.tba_auth_key}))
        except Exception:  # noqa
            return None

    def oprs(self, event: str) -> dict:
        """{"opr": {team: x}, "dpr": {...}} with integer team numbers; empty without TBA."""
        raw = self.tba(f"/event/{event}/oprs") or {}
        return {"opr": {int(t[3:]): v for t, v in (raw.get("oprs") or {}).items()},
                "dpr": {int(t[3:]): v for t, v in (raw.get("dprs") or {}).items()}}

    def robot_fields(self, event: str) -> dict:
        """{match_key: {team: {field: value}}}: TBA's per-robot score-breakdown fields (2026: autoTower, endGameTower), with the
        "Robot1/2/3" suffix resolved to the team in that station.  Empty without a TBA key or before matches are played."""
        out: dict = {}
        for m in self.tba(f"/event/{event}/matches") or []:
            bd = m.get("score_breakdown") or {}
            for c in ("red", "blue"):
                keys = ((m.get("alliances") or {}).get(c) or {}).get("team_keys") or []
                for name, v in (bd.get(c) or {}).items():
                    hit = re.match(r"^(.*?)_?[Rr]obot([123])$", name)
                    if not hit or int(hit.group(2)) > len(keys):
                        continue
                    t = int(keys[int(hit.group(2)) - 1][3:])
                    out.setdefault(m["key"], {}).setdefault(t, {})[hit.group(1)] = v
        return out

    def truth(self, event: str) -> dict:
        """{(match_key, team): {"climb": level, "auto_climb": bool}}: what TBA says each robot did, to check scouts against."""
        out = {}
        for mk, robots in self.robot_fields(event).items():
            for t, fields in robots.items():
                rec = {}
                for name, v in fields.items():
                    low, lv = name.lower(), level_of(v)
                    if lv is None or not any(w in low for w in ("tower", "climb", "endgame", "end_game")):
                        continue
                    if "auto" in low:
                        rec["auto_climb"] = lv > 0
                    else:
                        rec["climb"] = lv
                if rec:
                    out[(mk, t)] = rec
        return out

    def official(self, event: str) -> dict:
        """TBA's per-robot score-breakdown fields (the ones ending in Robot1/2/3, e.g. a tower level per robot), keyed by team:
        {team: {"climb": mean level, "climb_n": matches, "fields": {name: [values]}}}.  The names are matched generically, not hard-coded,
        because they change every season: any field with tower / climb / endgame (and not auto) in its name and a level in its value
        counts as the endgame climb.  Empty without a TBA key."""
        out: dict = {}
        for robots in self.robot_fields(event).values():
            for t, fields in robots.items():
                rec = out.setdefault(t, {"fields": {}})
                for name, v in fields.items():
                    rec["fields"].setdefault(name, []).append(v)
        for rec in out.values():
            levels = []
            for name, vals in rec["fields"].items():
                low = name.lower()
                if "auto" not in low and any(w in low for w in ("tower", "climb", "endgame", "end_game")):
                    levels += [lv for lv in map(level_of, vals) if lv is not None]
            if levels:
                rec["climb"], rec["climb_n"] = round(sum(levels) / len(levels), 2), len(levels)
        return out

    # ------------------------------------------------------------------ without Statbotics: The Blue Alliance + match13
    M13_CALLS = 30                                  # at most this many match13 questions for one rebuild (each answer covers six robots)

    def fallback(self, event: str):
        """(team_events, matches) shaped like Statbotics' answers, from TBA and match13, or None without a TBA answer.  Each team's
        strength ("epa") is match13's expected points (xP) for its next match (or its last one, once it has played them all); a match13
        question covers the six robots of that match, so a 40-team event takes about a dozen.  Without MATCH13_API_KEY the schedule,
        results and rankings still come, with no strengths."""
        raw = self.tba(f"/event/{event}/matches")
        teams = self.tba(f"/event/{event}/teams/simple")
        if raw is None and teams is None:
            return None
        names = {t.get("team_number"): t.get("nickname", "") for t in teams or [] if isinstance(t.get("team_number"), int)}
        order = {"qm": 1, "ef": 2, "qf": 3, "sf": 4, "f": 5}
        ms = []
        for m in sorted(raw or [], key=lambda m: (order.get(m.get("comp_level"), 9), m.get("set_number") or 0, m.get("match_number") or 0)):
            al = m.get("alliances") or {}
            keys = {c: [int(t[3:]) for t in (al.get(c) or {}).get("team_keys", []) if str(t)[3:].isdigit()] for c in ("red", "blue")}
            rs, bs = (al.get("red") or {}).get("score"), (al.get("blue") or {}).get("score")
            done = isinstance(rs, int) and isinstance(bs, int) and rs >= 0 and bs >= 0
            bd = m.get("score_breakdown") or {}
            fouls = {c: (bd.get(c) or {}).get("foulPoints") for c in ("red", "blue")}
            lvl, num, setn = m.get("comp_level"), m.get("match_number"), m.get("set_number")
            name = {"qm": f"Qual {num}", "f": f"Final {num}"}.get(lvl, f"Playoff {setn}" if lvl == "sf" else f"{lvl}{setn}m{num}")
            ms.append({"key": m.get("key"), "event": event, "comp_level": lvl, "set_number": setn, "match_number": num, "match_name": name,
                       "status": "Completed" if done else "Upcoming", "time": m.get("actual_time") or m.get("time"),
                       "predicted_time": m.get("predicted_time"),
                       "video": next((v.get("key") for v in m.get("videos") or [] if v.get("type") == "youtube"), None),
                       "alliances": {c: {"team_keys": keys[c]} for c in ("red", "blue")},
                       "result": {"red_score": rs, "blue_score": bs,
                                  "red_no_foul": rs - fouls["red"] if isinstance(fouls["red"], int) else None,
                                  "blue_no_foul": bs - fouls["blue"] if isinstance(fouls["blue"], int) else None,
                                  "winner": m.get("winning_alliance") or ("tie" if rs == bs else None)} if done else None,
                       "pred": None})
        everyone = set(names) | {t for m in ms for c in ("red", "blue") for t in m["alliances"][c]["team_keys"]}
        xp: dict[int, dict] = {}
        if self.s.match13_api_key:
            def pick(t):                                 # the team's next match, else its last one
                mine = [m for m in ms if t in m["alliances"]["red"]["team_keys"] + m["alliances"]["blue"]["team_keys"]]
                return next((m for m in mine if m["status"] != "Completed"), mine[-1] if mine else None)
            asked = 0
            for t in sorted(everyone):
                if t in xp or asked >= self.M13_CALLS:
                    continue
                m = pick(t)
                if not m:
                    continue
                asked += 1
                got = self.match13(m["key"])
                if got.get("status") != "ready":
                    if got.get("status") == "failed":
                        break                            # match13 is down or refused the key: do not ask it 30 times
                    continue
                m["pred"] = {"red_win_prob": got["red"]["win"], "red_score": got["red"]["score"], "blue_score": got["blue"]["score"]}
                m["pre_epas"] = {str(k): {"epa": v.get("xp")} for k, v in got["xp"].items()}
                for k, v in got["xp"].items():
                    if k not in xp or m["status"] != "Completed":   # a next match's numbers are newer than a played one's
                        xp[k] = v
        ranks = {}
        for r in (self.tba(f"/event/{event}/rankings") or {}).get("rankings") or []:
            t = str(r.get("team_key", ""))[3:]
            if t.isdigit():
                rec, so = r.get("record") or {}, r.get("sort_orders") or []
                played = r.get("matches_played") or 0
                ranks[int(t)] = {"rank": r.get("rank"), "wins": rec.get("wins", 0), "losses": rec.get("losses", 0), "ties": rec.get("ties", 0),
                                 "rps": round(so[0] * played) if so and isinstance(so[0], (int, float)) else None}
        tes = []
        for t in sorted(everyone):
            x = xp.get(t) or {}
            tes.append({"team": t, "team_name": names.get(t, ""), "epa": {"total_points": x.get("xp"), "stats": {},
                        "breakdown": {k: v for k, v in (("auto_points", x.get("auto")), ("teleop_points", x.get("tele")),
                                                        ("endgame_points", x.get("end")), ("total_points", x.get("xp"))) if v is not None}},
                        "record": {"qual": ranks.get(t, {})}})
        return tes, ms

    # ------------------------------------------------------------------ is each source answering? (Settings > Data sources)
    def _probe(self, url: str, headers: dict | None = None):
        """(status, body) from asking `url` directly, past the cache, so a dead key or network shows instead of yesterday's answer."""
        t0 = time.time()
        try:
            body = self._json(url, headers)
            return {"ok": True, "ms": round((time.time() - t0) * 1000)}, body
        except urllib.error.HTTPError as e:
            why = {401: " (key rejected)", 403: " (key rejected)", 404: " (nothing for this key yet)", 429: " (rate limited)"}.get(e.code, "")
            return {"ok": False, "message": f"HTTP {e.code}{why}"}, None
        except Exception as e:  # noqa
            return {"ok": False, "message": f"unreachable ({type(e).__name__})"}, None

    def check(self, event: str, match_key: str) -> dict:
        out = {}
        st, body = self._probe(f"{self.s.statbotics_url}/event/{event}")
        if body:
            st["detail"] = f"{body.get('name', event)}: {body.get('status_str', '')}"
            try:
                ms = self.matches(event)
                st["detail"] += (f"; {len(self.team_events(event))} teams, {len(ms)} matches ({sum(m['status'] == 'Completed' for m in ms)} played, "
                                 f"{sum(bool(m.get('video')) for m in ms)} with video)")
            except Exception:  # noqa
                pass
        out["statbotics"] = st
        if not self.s.tba_auth_key:
            out["tba"] = {"ok": False, "message": "no TBA_AUTH_KEY in the server's .env"}
        else:
            st, body = self._probe(f"{TBA_BASE}/event/{event}/simple", {"X-TBA-Auth-Key": self.s.tba_auth_key})
            if body:
                off = self.official(event)
                fields = sorted({f for v in off.values() for f in v["fields"]})
                st["detail"] = (f"{body.get('name', event)}; OPR for {len(self.oprs(event)['opr'])} teams; per-robot climb for "
                                f"{sum('climb' in v for v in off.values())} teams")
                st["robot_fields"] = fields            # what TBA calls its per-robot fields this season: check the climb parser against it
            out["tba"] = st
        if not self.s.match13_api_key:
            out["match13"] = {"ok": False, "message": "no MATCH13_API_KEY in the server's .env"}
        else:
            st, body = self._probe(f"{M13_BASE}/v1/matches/{match_key}", {"Authorization": f"Bearer {self.s.match13_api_key}"})
            if body:
                p = body.get("pred") or {}
                n = lambda x: "?" if not isinstance(x, (int, float)) else f"{x:.0f}"      # noqa: E731
                w = p.get("winProb")
                st["detail"] = (f"{match_key}: predicted red {n(p.get('redScore'))} - blue {n(p.get('blueScore'))}, red wins "
                                f"{n(w * 100 if isinstance(w, (int, float)) else None)}%" if p else f"{match_key}: answered, but no prediction")
            out["match13"] = st
        return out

    # ------------------------------------------------------------------ match13 (optional)
    def match13(self, match_key: str) -> dict:
        """{"status": "ready", "pred": {...}, "xp": {team: {...}}} / {"status": "none"|"failed", "message": why}."""
        if not self.s.match13_api_key:
            return {"status": "none", "message": "the server has no MATCH13_API_KEY"}
        url = f"{M13_BASE}/v1/matches/{match_key}"
        try:
            raw = self._cached("match13", url, TTL["match13"], lambda: self._json(url, {"Authorization": f"Bearer {self.s.match13_api_key}"}))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {"status": "none", "message": "match13 has no prediction for this match (yet)"}
            return {"status": "failed", "message": {401: "match13 rejected the key", 429: "match13 rate limit reached"}.get(e.code, f"match13 answered {e.code}")}
        except Exception as e:  # noqa
            return {"status": "failed", "message": f"could not reach match13 ({type(e).__name__})"}
        pred = raw.get("pred") or {}
        red = pred.get("winProb")
        xp = {int(t): {"xp": v.get("xpPre"), "auto": v.get("xAutoPre"), "tele": v.get("xTelePre"), "end": v.get("xEndPre")}
              for t, v in (raw.get("teams") or {}).items() if str(t).isdigit()}
        return {"status": "ready", "red": {"score": pred.get("redScore"), "win": red, "rp": [pred.get(f"redRp{i}") for i in (1, 2, 3)]},
                "blue": {"score": pred.get("blueScore"), "win": None if red is None else 1.0 - red, "rp": [pred.get(f"blueRp{i}") for i in (1, 2, 3)]},
                "xp": xp}

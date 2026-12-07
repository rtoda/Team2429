"""
Scout2429: the team's scouting site.  One FastAPI app serving a static single-page site (static/) and a JSON API.

    uvicorn scout_web.app:create_app --factory --host 0.0.0.0 --port 8010

With SCOUT_CODE set, reading and submitting need it; the pick list, the crew roster, deletes, imports and the video worker need
ADMIN_CODE.  The codes travel in the X-Scout-Code header.
"""
from __future__ import annotations

import base64
import binascii
import csv
import hashlib
import hmac
import io
import json
import sqlite3
import time
import uuid
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from . import crew, pitplan, scoring, strategy
from .backup import key_ok, source_files, stream_zip
from .cf_access import Access, cross_site
from .roster import Roster
from .config import EVENT_RE, Settings
from .sources import Sources
from .store import Store

STATIC = Path(__file__).resolve().parents[1] / "static"
DEFAULT_WEIGHTS = {"offense": 3, "auto": 1, "climb": 2, "feed": 1, "defense": 1, "driving": 1, "overall": 2}


def clean(fields: list[dict], data: dict) -> dict:
    """Keep only the schema's fields, each in its own type; anything else is dropped rather than stored."""
    out = {}
    for f in fields:
        v = data.get(f["key"])
        if v is None:
            continue
        if f["type"] == "choice" and isinstance(v, int) and not isinstance(v, bool) and 0 <= v < len(f["options"]):
            out[f["key"]] = v
        elif f["type"] == "bool" and isinstance(v, bool):
            out[f["key"]] = v
        elif f["type"] == "text" and isinstance(v, str) and v.strip():
            out[f["key"]] = v.strip()[:600]
        elif f["type"] == "multi" and isinstance(v, list):
            picked = sorted({x for x in v if isinstance(x, int) and not isinstance(x, bool) and 0 <= x < len(f["options"])})
            if picked:
                out[f["key"]] = picked
    return out


def clean_checks(checks) -> dict:
    """Answers to the data-driven pit questions: {question id: option index | text | [indexes]}, plus "<id>_note" texts."""
    out = {}
    for k, v in (checks or {}).items() if isinstance(checks, dict) else []:
        if not isinstance(k, str) or not k.replace("_", "").isalnum() or len(k) > 40:
            continue
        if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 10:
            out[k] = v
        elif isinstance(v, str) and v.strip():
            out[k] = v.strip()[:400]
        elif isinstance(v, list) and v and all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x < 10 for x in v):
            out[k] = sorted(set(v))
    return out


def create_app(settings: Settings | None = None, http=None, verifier=None, roster: Roster | None = None) -> FastAPI:
    s = settings or Settings.from_env()
    s.check()
    store = Store(s.data_dir)
    src = Sources(s, store, **({"http": http} if http else {}))
    app = FastAPI(title="Scout2429", docs_url=None, redoc_url=None)
    memo: dict = {}

    # ------------------------------------------------------------------ helpers
    def event_ok(ev: str) -> str:
        ev = ev.lower()
        if not EVENT_RE.match(ev):
            raise HTTPException(400, "not an event key (e.g. 2026cagle)")
        return ev

    misses: dict = {}                        # client ip -> times it sent a code that is neither the scout nor the admin code

    def client_ip(request: Request) -> str:
        # behind the Cloudflare Tunnel every request arrives from cloudflared; Cloudflare names the real visitor in this header
        return request.headers.get("Cf-Connecting-IP") or (request.client.host if request.client else "?")

    access = Access(s.cf_team_domain, s.cf_aud, s.allowed_domain, s.extra_emails, s.admin_emails, verifier)
    names = roster or Roster(s.roster_url, s.roster_key)

    def email_of(request: Request) -> str:
        return access.email(request.headers, request.cookies) if s.sso else ""

    def level_of(request: Request) -> str:
        """'admin', 'scout' or '' for the page to show; need() is what enforces."""
        for lv in ("admin", "scout"):
            try:
                need(request, lv)
                return lv
            except HTTPException:
                pass
        return ""

    def need(request: Request, level: str) -> None:
        """With Cloudflare sign-in (s.sso): the signed-in e-mail decides (ADMIN_EMAILS are admins, the club domain and EXTRA_EMAILS
        scouts); ADMIN_CODE then only lets the GPU worker in, which talks to the site inside the server, not through Cloudflare.
        Without it, the codes are the only lock on the public internet, so guessing is throttled: 10 wrong codes from one address
        in 10 minutes and that address is refused (429) until the oldest miss is 10 minutes old."""
        code = request.headers.get("X-Scout-Code", "")
        ip, now = client_ip(request), time.time()
        recent = [t for t in misses.get(ip, []) if now - t < 600]
        if len(recent) >= 10:
            raise HTTPException(429, "too many wrong codes; wait 10 minutes")
        if s.sso:
            lv = access.level(email_of(request))
            if lv == "admin" or (level == "scout" and lv):
                return
            if code and s.admin_code and hmac.compare_digest(code, s.admin_code):      # the GPU worker
                return
            if code:
                misses[ip] = recent + [now]
            raise HTTPException(403, "this needs an admin (a lead on the admin list)" if lv else "sign in with your club e-mail first")
        ok_admin = bool(s.admin_code) and hmac.compare_digest(code, s.admin_code)
        ok_scout = bool(s.scout_code) and hmac.compare_digest(code, s.scout_code)
        if s.allow_no_auth or ok_admin:
            return
        if level == "scout" and (not s.scout_code or ok_scout):
            return
        if code and not ok_scout:                                   # a real guess (a scout pressing an admin button is not one)
            misses[ip] = recent + [now]
        raise HTTPException(403, "wrong or missing code" if code else f"this needs the {level} code")

    def fetch(ev: str):
        """Statbotics' team list and matches.  When Statbotics cannot be reached (or does not have the event), The Blue Alliance and
        match13 stand in (sources.fallback): fresher than an old cached answer, and the only way to see an event Statbotics lacks."""
        try:
            tes, ms = src.team_events(ev), src.matches(ev)
            if "statbotics" not in src.stale:
                src.substitute.discard(ev)
                return tes, ms
            err = None                                    # Statbotics failed and this is its last saved answer: try the live sources
        except Exception as e:  # noqa - no network, no cache, or no such event on Statbotics yet
            tes = ms = None
            err = e
        try:
            fb = src.fallback(ev)
        except Exception:  # noqa - TBA down too
            fb = None
        if fb and (fb[1] or fb[0]):
            src.substitute.add(ev)
            return fb
        if tes is not None:
            return tes, ms
        raise HTTPException(502, f"Statbotics is unreachable and nothing is cached for {ev} ({type(err).__name__}); "
                                 "The Blue Alliance could not stand in either (is TBA_AUTH_KEY set?)")

    def with_prior_year(ev: str, tes: list) -> tuple[list, dict]:
        """Before an event (and in its first matches) most teams have no strength yet.  Until MORE than half of them have one, every
        team is shown with last season's EPA instead (all teams the same way, so they compare fairly); from then on, this season's."""
        have = sum(1 for te in tes if isinstance((te.get("epa") or {}).get("total_points"), (int, float)))
        n = len(tes)
        info = {"source": "current", "year": int(ev[:4]), "have": have, "of": n}
        if not n or have * 2 > n:
            return tes, info
        year = int(ev[:4]) - 1
        prior, measure = src.team_years([te["team"] for te in tes], year), "EPA"
        if not any(prior.values()):                       # Statbotics down: The Blue Alliance's OPRs from that season
            prior, measure = src.tba_team_years([te["team"] for te in tes], year), "OPR"
        if not any(prior.values()):                       # neither answers: show what there is
            return tes, info
        # only the total: the breakdown would feed this season's role scores (Auto ...) with last season's robots
        out = [{**te, "epa": {"total_points": (prior.get(te["team"]) or {}).get("total_points"), "breakdown": {}, "stats": {}}} for te in tes]
        memo[("prior_bd", ev)] = {t: v["breakdown"] for t, v in prior.items() if v}
        return out, {**info, "source": "prior", "year": year, "measure": measure, "prior_have": sum(1 for v in prior.values() if v)}

    def profiles(ev: str) -> tuple[dict, list]:
        hit = memo.get(ev)
        if hit and time.time() - hit[0] < 20:
            return hit[1], hit[2]
        tes, ms = fetch(ev)
        tes, memo[("strength", ev)] = with_prior_year(ev, tes)
        rows = store.scout_rows(ev)
        acc, misses = crew.accuracy(rows, src.truth(ev))
        photos = {int(f.stem) for f in photo_dir(ev).glob("*.jpg") if f.stem.isdigit()}
        prof = scoring.build_profiles(tes, ms, src.oprs(ev), rows, store.pit_rows(ev), store.video_rows(ev),
                                      src.official(ev), {k: v["weight"] for k, v in acc.items()}, photos)
        if memo[("strength", ev)]["source"] == "prior":          # last season's points split, shown (charts, team page) but scored nowhere
            for t, p in prof.items():
                p["breakdown"], p["epa_year"] = memo.get(("prior_bd", ev), {}).get(t, {}), memo[("strength", ev)]["year"]
        memo[ev] = (time.time(), prof, ms)
        memo[("acc", ev)] = (acc, misses)
        return prof, ms

    def photo_dir(ev: str) -> Path:
        d = s.data_dir / "photos" / ev
        d.mkdir(parents=True, exist_ok=True)
        return d

    def roster(ev: str) -> dict:
        return store.get_kv(f"roster:{ev}", {"names": [], "start": 1, "end": 0, "block": 4, "overlap_every": 10})

    def changed(ev: str) -> None:
        memo.pop(ev, None)
        memo.pop(("acc", ev), None)

    def picks_state(ev: str) -> dict:
        return store.get_kv(f"picks:{ev}", {"weights": DEFAULT_WEIGHTS, "dnp": [], "notes": {}, "taken": [], "complement": True})

    # ------------------------------------------------------------------ pages
    @app.middleware("http")
    async def headers(request: Request, call_next):
        # With a SCOUT_CODE, reading needs it too: the pick list's do-not-pick flags and the scouts' notes about other teams' drivers are
        # not for the public.  Without one the whole site is open (fine behind Tailscale).
        if cross_site(request.method, request.headers):
            return JSONResponse({"detail": "this request came from another web site and was refused"}, status_code=403)
        if request.url.path.startswith("/api/event/"):
            try:
                need(request, "scout")
            except HTTPException as e:
                return JSONResponse({"detail": e.detail}, status_code=e.status_code)
        r = await call_next(request)
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        r.headers["X-Frame-Options"] = "DENY"                  # never inside another site's frame (clickjacking)
        r.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        if request.url.path.startswith("/api/"):
            r.headers["Cache-Control"] = "no-store"
        return r

    @app.get("/apple-touch-icon.png", include_in_schema=False)
    @app.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
    def touch_icon():
        """The home-screen icon.  Open to all (a Cloudflare Access "bypass" path): iOS fetches it without the page's cookies."""
        return FileResponse(STATIC / "blockhead-192.png", headers={"Cache-Control": "max-age=86400"})

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True}

    # Cloudflare keeps .js/.css for 4 hours unless told otherwise, so a redeploy would not show. The page asks for app.js?v=<hash>
    # (a new URL every deploy, so no cached copy can match) and nothing here may be kept without asking the server first.
    fresh = {"Cache-Control": "no-cache"}

    @app.get("/", include_in_schema=False)
    def index():
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for name in ("app.js", "app.css"):
            v = hashlib.sha1((STATIC / name).read_bytes()).hexdigest()[:10]
            html = html.replace(f"/static/{name}\"", f"/static/{name}?v={v}\"")
        return Response(html, media_type="text/html", headers=fresh)

    @app.get("/sw.js", include_in_schema=False)
    def sw():
        return FileResponse(STATIC / "sw.js", media_type="text/javascript", headers={"Service-Worker-Allowed": "/", **fresh})

    @app.get("/static/{name}", include_in_schema=False)
    def static(name: str):
        f = (STATIC / name).resolve()
        if f.parent != STATIC or not f.is_file():
            raise HTTPException(404)
        return FileResponse(f, headers=fresh)

    # ------------------------------------------------------------------ read
    @app.get("/api/config")
    def config():
        return {"team": s.team, "event": s.event, "tba": bool(s.tba_auth_key), "match13": bool(s.match13_api_key),
                "scout_code": bool(s.scout_code) and not s.allow_no_auth and not s.sso, "sso": s.sso}

    @app.get("/api/schema")
    def schema():
        return {"scout": scoring.SCOUT_FIELDS, "ranks": scoring.RANK_CATEGORIES, "pit": scoring.PIT_FIELDS, "roles": scoring.ROLES,
                "sources": scoring.ROLE_SOURCES}

    @app.post("/api/check")
    def check(request: Request, level: str = "scout"):
        need(request, "admin" if level == "admin" else "scout")
        email = email_of(request)
        return {"ok": True, "level": level_of(request), "email": email, "name": names.name(email) if email else ""}

    @app.get("/api/event/{ev}/teams")
    def teams(ev: str):
        ev = event_ok(ev)
        prof, ms = profiles(ev)
        info = {}
        try:
            e = src.event(ev)
            info = {"name": e.get("name"), "status": e.get("status_str"), "qual_matches": e.get("qual_matches"),
                    "current_match": e.get("current_match"), "epa": e.get("epa")}
        except Exception:  # noqa
            pass
        return {"event": ev, "info": info, "teams": sorted(prof.values(), key=lambda p: p["rank"] or 999),
                "scouted_entries": sum(p["scout"].get("n", 0) for p in prof.values()),
                "video_entries": sum(p["video"].get("n", 0) for p in prof.values()), "stale": sorted(src.stale), "substitute": ev in src.substitute,
                "strength": memo.get(("strength", ev)) or {"source": "current"}}

    @app.get("/api/event/{ev}/sources")
    def sources(ev: str):
        """Is each data source answering, with what?  match13 is asked about our next match (or our last, or the event's first)."""
        ev = event_ok(ev)
        key = f"{ev}_qm1"
        try:
            ms = src.matches(ev)
            ours = [m for m in ms if s.team in m["alliances"]["red"]["team_keys"] + m["alliances"]["blue"]["team_keys"]]
            nxt = scoring.upcoming(ms, s.team)
            if nxt:
                key = nxt[0]["key"]
            elif ours:
                key = ours[-1]["key"]
            elif ms:
                key = ms[0]["key"]
        except Exception:  # noqa - check() reports Statbotics being down itself
            pass
        return {"event": ev, "team": s.team, "match13_match": key, **src.check(ev, key)}

    @app.get("/api/event/{ev}/team/{team}")
    def team(ev: str, team: int):
        ev = event_ok(ev)
        prof, ms = profiles(ev)
        if team not in prof:
            raise HTTPException(404, f"{team} is not at {ev}")
        mine = []
        for m in ms:
            c = next((c for c in ("red", "blue") if team in m["alliances"][c]["team_keys"]), None)
            if not c:
                continue
            res = m.get("result") or {}
            o = "blue" if c == "red" else "red"
            mine.append({"key": m["key"], "name": m.get("match_name"), "color": c, "status": m["status"], "video": m.get("video"),
                         "partners": [t for t in m["alliances"][c]["team_keys"] if t != team], "opponents": m["alliances"][o]["team_keys"],
                         "score": res.get(f"{c}_score"), "opp_score": res.get(f"{o}_score"), "won": None if not res else res.get("winner") == c,
                         "time": m.get("time")})
        return {"profile": prof[team], "matches": sorted(mine, key=lambda x: x["time"] or 0),
                "scouting": store.scout_rows(ev, team), "video": [r for r in store.video_rows(ev) if r["team"] == team],
                "note": picks_state(ev)["notes"].get(str(team), "")}

    @app.get("/api/event/{ev}/matches")
    def matches(ev: str):
        ev = event_ok(ev)
        _tes, ms = fetch(ev)
        out = [{"key": m["key"], "name": m.get("match_name"), "level": m.get("comp_level"), "number": m.get("match_number"),
                "status": m["status"], "time": m.get("predicted_time") or m.get("time"), "video": m.get("video"),
                "red": m["alliances"]["red"]["team_keys"], "blue": m["alliances"]["blue"]["team_keys"],
                "red_score": (m.get("result") or {}).get("red_score"), "blue_score": (m.get("result") or {}).get("blue_score"),
                "red_win": (m.get("pred") or {}).get("red_win_prob"),
                "red_pred": (m.get("pred") or {}).get("red_score"), "blue_pred": (m.get("pred") or {}).get("blue_score")} for m in ms]
        return {"matches": sorted(out, key=lambda x: (x["time"] or 0, x["number"] or 0)), "team": s.team, "stale": sorted(src.stale), "substitute": ev in src.substitute}

    @app.get("/api/event/{ev}/brief/{match_key}")
    def brief(ev: str, match_key: str, team: int | None = None):
        ev = event_ok(ev)
        prof, ms = profiles(ev)
        m = next((m for m in ms if m["key"] == match_key), None)
        if not m:
            raise HTTPException(404, "no such match")
        return scoring.brief(prof, m, team or s.team, src.match13(match_key))

    @app.get("/api/event/{ev}/plan")
    def plan(ev: str, scouters: int = 1, horizon: int = 4, team: int | None = None):
        ev = event_ok(ev)
        prof, ms = profiles(ev)
        return scoring.plan(prof, ms, team or s.team, max(1, min(6, scouters)), max(1, min(12, horizon)))

    @app.get("/api/event/{ev}/strategy")
    def strategy_view(ev: str, match: str = "", team: int | None = None):
        """The plan for one of our matches (default: the next one; once all are played, the last one, to review)."""
        ev = event_ok(ev)
        prof, ms = profiles(ev)
        us = team or s.team
        ours = sorted((m for m in ms if us in m["alliances"]["red"]["team_keys"] + m["alliances"]["blue"]["team_keys"]),
                      key=lambda m: (m.get("predicted_time") or m.get("time") or 0, m.get("match_number", 0)))
        if not ours:
            raise HTTPException(404, f"{us} has no matches at {ev} yet")
        m = next((x for x in ours if x["key"] == match), None) or next((x for x in ours if x["status"] != "Completed"), ours[-1])
        plan = strategy.match_plan(prof, m, us, ms, store.video_rows(ev), src.truth(ev), src.match13(m["key"]))
        plan["choices"] = [{"key": x["key"], "name": x.get("match_name"), "played": x["status"] == "Completed"} for x in ours]
        return plan

    # ------------------------------------------------------------------ the crew: rotation, assignments, trust
    @app.get("/api/event/{ev}/crew")
    def crew_view(ev: str):
        ev = event_ok(ev)
        prof, ms = profiles(ev)
        ro = roster(ev)
        rows = store.scout_rows(ev)
        acc, misses = memo.get(("acc", ev)) or crew.accuracy(rows, src.truth(ev))
        quals = sum(m.get("comp_level") == "qm" for m in ms)
        return {"roster": ro, "quals": quals, "default_end": -(-quals * 8 // 10),
                "rotation": crew.rotation(ms, ro, prof, rows, s.team), "accuracy": acc, "misses": misses,
                "agreement": crew.agreement(rows), "tba": bool(s.tba_auth_key),
                "entries": {n: sum(r["scouter"] == n for r in rows) for n in {r["scouter"] for r in rows}}}

    @app.put("/api/event/{ev}/roster")
    def put_roster(ev: str, request: Request, body: dict = Body(...)):
        need(request, "admin")
        ev = event_ok(ev)
        names = [str(n).strip()[:40] for n in body.get("names", []) if str(n).strip()][:8]
        if len(set(n.lower() for n in names)) != len(names):
            raise HTTPException(400, "two scouters have the same name")
        ro = {"names": names, "start": max(1, int(body.get("start") or 1)), "end": max(0, int(body.get("end") or 0)),
              "block": max(1, min(20, int(body.get("block") or 4))), "overlap_every": max(0, min(50, int(body.get("overlap_every") or 0)))}
        store.put_kv(f"roster:{ev}", ro)
        return ro

    @app.get("/api/event/{ev}/my")
    def my(ev: str, name: str):
        """A scouter's next assignments, for the Scout page.  Names match case-insensitively, as typed on the phone."""
        ev = event_ok(ev)
        prof, ms = profiles(ev)
        ro = roster(ev)
        who = next((n for n in ro["names"] if n.lower() == name.strip().lower()), None)
        if not who:
            return {"on_roster": False, "next": []}
        rows = store.scout_rows(ev)
        return {"on_roster": True, "name": who, "next": crew.next_for(crew.rotation(ms, ro, prof, rows, s.team), who, rows)}

    @app.get("/api/event/{ev}/picks")
    def picks(ev: str, team: int | None = None):
        ev = event_ok(ev)
        prof, _ms = profiles(ev)
        st = picks_state(ev)
        us = prof.get(team or s.team)
        w = scoring.complement_weights(st["weights"], us) if st.get("complement") else st["weights"]
        return {**st, "effective_weights": {k: round(v, 2) for k, v in w.items()},
                "list": scoring.rank(prof, w, st["dnp"], st["taken"] + [team or s.team]),
                "draft": scoring.draft_sim(prof, team or s.team)}

    # ------------------------------------------------------------------ write
    @app.put("/api/event/{ev}/picks")
    def put_picks(ev: str, request: Request, body: dict = Body(...)):
        need(request, "admin")
        ev = event_ok(ev)
        st = picks_state(ev)
        if "weights" in body:
            st["weights"] = {k: max(0.0, min(10.0, float(body["weights"].get(k, 0)))) for k in DEFAULT_WEIGHTS}
        for key in ("dnp", "taken"):
            if key in body:
                st[key] = sorted({int(t) for t in body[key]})
        if "notes" in body:
            st["notes"] = {str(int(t)): str(v)[:400] for t, v in body["notes"].items() if str(v).strip()}
        if "complement" in body:
            st["complement"] = bool(body["complement"])
        store.put_kv(f"picks:{ev}", st)
        return st

    @app.post("/api/scout")
    def scout(request: Request, body: dict = Body(...)):
        """One submission: {event, match_key, scouter, entries: [{team, data}], ranks: {category: [team best first]}}.
        A single-robot form sends one entry and no ranks; a super-scout form sends the alliance's three entries and the rankings."""
        need(request, "scout")
        ev = event_ok(str(body.get("event", "")))
        mk, who = str(body.get("match_key", "")), str(body.get("scouter", "")).strip()[:40]
        if not mk.startswith(ev + "_") or not who:
            raise HTTPException(400, "needs the match and the scouter's name")
        entries = body.get("entries") or []
        if not 1 <= len(entries) <= 3:
            raise HTTPException(400, "one to three robots per submission")
        ranks = body.get("ranks") or {}
        cats = {c["key"] for c in scoring.RANK_CATEGORIES}
        saved = []
        for e in entries:
            t = int(e["team"])
            data = clean(scoring.SCOUT_FIELDS, e.get("data") or {})
            r = {c: order.index(t) + 1 for c, order in ranks.items() if c in cats and isinstance(order, list) and t in order}
            if r:
                data["ranks"] = r
            if body.get("mode") in ("alliance", "robot"):        # a followed robot (target slot) vs one of an alliance's three
                data["mode"] = body["mode"]
            store.put_scout(ev, mk, t, who, data)
            saved.append(t)
        changed(ev)
        return {"saved": saved}

    @app.post("/api/pit")
    def pit(request: Request, body: dict = Body(...)):
        need(request, "scout")
        ev = event_ok(str(body.get("event", "")))
        who = str(body.get("scouter", "")).strip()[:40]
        team = int(body["team"])
        data = clean(scoring.PIT_FIELDS, body.get("data") or {})
        # a second visit answers new questions: keep the answers to the earlier ones
        old = next((r["data"] for r in store.pit_rows(ev) if r["team"] == team), {})
        checks = {**(old.get("checks") or {}), **clean_checks((body.get("data") or {}).get("checks"))}
        if checks:
            data["checks"] = checks
        store.put_pit(ev, team, who, data)
        changed(ev)
        return {"ok": True}

    @app.post("/api/pit/claim")
    def pit_claim(request: Request, body: dict = Body(...)):
        """"I'm on it": one scout takes a team for pitplan.CLAIM_MIN minutes, so two don't interview the same pit.  No scouter = release."""
        need(request, "scout")
        ev = event_ok(str(body.get("event", "")))
        claims = store.get_kv(f"pitclaims:{ev}", {})
        who = str(body.get("scouter", "")).strip()[:40]
        if who:
            claims[str(int(body["team"]))] = {"scouter": who, "ts": time.time()}
        else:
            claims.pop(str(int(body["team"])), None)
        store.put_kv(f"pitclaims:{ev}", claims)
        return {"ok": True}

    @app.post("/api/photo")
    def photo(request: Request, body: dict = Body(...)):
        """A robot photo from the pit form: {event, team, jpeg: "data:image/jpeg;base64,..."} (the page shrinks it to ~1024 px first)."""
        need(request, "scout")
        ev = event_ok(str(body.get("event", "")))
        raw = str(body.get("jpeg", ""))
        try:
            data = base64.b64decode(raw.split(",", 1)[1] if raw.startswith("data:") else raw, validate=True)
        except (ValueError, binascii.Error):
            raise HTTPException(400, "not a base64 image")
        if not data.startswith(b"\xff\xd8\xff") or len(data) > 3_000_000:
            raise HTTPException(400, "send a JPEG under 3 MB")
        (photo_dir(ev) / f"{int(body['team'])}.jpg").write_bytes(data)
        changed(ev)
        return {"ok": True, "bytes": len(data)}

    @app.get("/api/event/{ev}/photo/{team}")
    def get_photo(ev: str, team: int):
        f = photo_dir(event_ok(ev)) / f"{team}.jpg"
        if not f.is_file():
            raise HTTPException(404, "no photo")
        return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})

    @app.get("/api/event/{ev}/pitplan")
    def pit_plan(ev: str, team: int | None = None):
        """The pit scouts' visit list: who to see next and what to ask them."""
        ev = event_ok(ev)
        prof, ms = profiles(ev)
        us = team or s.team
        st = picks_state(ev)
        order = [x["team"] for x in scoring.rank(prof, st["weights"], st["dnp"], st["taken"] + [us]) if not x["dnp"]]
        works = {}
        for t, p in prof.items():
            h = strategy.auto_history(t, ms)
            works[t] = (sum(x["pts"] >= max(3.0, 0.5 * strategy.robot(p)["auto"]) for x in h), len(h))
        return {"teams": pitplan.visit_plan(prof, ms, us, order, store.get_kv(f"pitclaims:{ev}", {}), time.time(), works),
                "fields": scoring.PIT_FIELDS, "visited": sum(1 for p in prof.values() if p.get("pit")), "total": len(prof) - (us in prof)}

    @app.delete("/api/scout")
    def del_scout(request: Request, event: str, match_key: str, team: int, scouter: str):
        need(request, "admin")
        n = store.delete_scout(event_ok(event), match_key, team, scouter)
        changed(event.lower())
        return {"deleted": n}

    # ------------------------------------------------------------------ share with an allied team / spreadsheets
    @app.get("/api/event/{ev}/export.json")
    def export_json(ev: str):
        ev = event_ok(ev)
        return {"event": ev, "scout": store.scout_rows(ev), "pit": store.pit_rows(ev), "video": store.video_rows(ev)}

    @app.get("/api/event/{ev}/export.csv")
    def export_csv(ev: str):
        ev = event_ok(ev)
        keys = [f["key"] for f in scoring.SCOUT_FIELDS]
        cats = [c["key"] for c in scoring.RANK_CATEGORIES]
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["match", "team", "scouter", "time"] + keys + [f"rank_{c}" for c in cats])
        for r in store.scout_rows(ev):
            d = r["data"]
            w.writerow([r["match_key"], r["team"], r["scouter"], time.strftime("%Y-%m-%d %H:%M", time.localtime(r["ts"]))]
                       + [d.get(k, "") for k in keys] + [(d.get("ranks") or {}).get(c, "") for c in cats])
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{ev}_scouting.csv"'})

    @app.post("/api/import")
    def import_json(request: Request, body: dict = Body(...), prefix: str = "ally"):
        """Merge another team's export.json (a scouting alliance).  Their scouters are stored as "<prefix>:<name>" so they stay
        distinguishable and can be deleted."""
        need(request, "admin")
        ev = event_ok(str(body.get("event", "")))
        n = 0
        for r in body.get("scout") or []:
            store.put_scout(ev, str(r["match_key"]), int(r["team"]), f"{prefix}:{r['scouter']}"[:60],
                            {**clean(scoring.SCOUT_FIELDS, r.get("data") or {}),
                             **({"ranks": r["data"]["ranks"]} if isinstance((r.get("data") or {}).get("ranks"), dict) else {})})
            n += 1
        changed(ev)
        return {"imported": n}

    # ------------------------------------------------------------------ the admin's backup: everything, for safe keeping or a rebuild
    @app.get("/api/backup.zip")
    def backup(request: Request, source: int = 0):
        """Every event's data in one zip, laid out like the data folder, so unpacking it into an empty DATA_PATH rebuilds the site:
        scout.db (a consistent copy of the live database), the robot photos, and the same data as readable JSON.  source=1 adds
        the site's code under source/ (the portal's one-click backup of every site asks for it, with BACKUP_KEY)."""
        if not key_ok(request.headers, s.backup_key):
            need(request, "admin")
        stamp = time.strftime("%Y-%m-%d")
        tmp = s.data_dir / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        snap = tmp / f"backup_{uuid.uuid4().hex}.db"
        try:
            with store.lock:                                     # SQLite's own backup: safe while the site is in use
                dst = sqlite3.connect(snap)
                store.db.backup(dst)
                dst.close()
            db = snap.read_bytes()
        finally:
            snap.unlink(missing_ok=True)

        def rows(table: str, col: str) -> list:                  # the JSON columns opened up, as the site itself reads them
            return [{**dict(r), col: json.loads(r[col])} for r in store._all(f"SELECT * FROM {table}")]
        tables = {"scout": rows("scout", "data"), "pit": rows("pit", "data"), "video": rows("video", "data"), "kv": rows("kv", "value")}
        photos = sorted((s.data_dir / "photos").rglob("*.jpg")) if (s.data_dir / "photos").is_dir() else []
        counts = ", ".join(f"{k} {len(v)}" for k, v in tables.items())
        readme = f"""Scout2429 backup, {stamp}
==========================

Everything the team entered in Scout2429 (https://scout.frc2429.org), every event.

  scout.db          the whole database, a consistent copy of the live SQLite file: match scouting, pit scouting, video
                    metrics, the pick lists, the crew rosters, and the last answers from TBA / Statbotics / match13
  photos/           the robot photos from pit scouting, photos/<event>/<team>.jpg ({len(photos)} files)
  scout2429.json    the same data as readable JSON (without the TBA / Statbotics cache), for a script or another app.
                    "kv" holds the pick lists (picks:<event>), crew rosters and pit claims.  Rows: {counts}
{"  source/           the site's code (scout2429_web): not needed to restore the data, but there to rebuild or change the site" + chr(10) if source else ""}
To rebuild the site
-------------------
1. Stop it:   docker compose down          (in scout2429_web on the server)
2. Unpack this zip into the data folder (DATA_PATH in .env), so that scout.db and photos/ are directly inside it.
3. Start it:  docker compose up -d --build

The sign-in settings and keys are in .env on the server, not in this backup: keep a copy of that file somewhere safe as well.
Times are unix seconds (UTC).
"""
        entries = [("README.txt", readme), ("scout.db", db),
                   ("scout2429.json", json.dumps({"app": "Scout2429", "exported": stamp, "tables": tables}, indent=1)),
                   *((f"photos/{p.relative_to(s.data_dir / 'photos').as_posix()}", p) for p in photos),
                   *(source_files(Path(__file__).resolve().parent.parent) if source else ())]
        return StreamingResponse(stream_zip(entries), media_type="application/zip",
                                 headers={"Content-Disposition": f'attachment; filename="scout2429_backup_{stamp}.zip"'})

    # ------------------------------------------------------------------ the GPU video worker
    @app.get("/api/worker/queue")
    def queue(request: Request, event: str, source: str = "video"):
        """Played matches with a YouTube video that the worker has not analysed yet, oldest first."""
        need(request, "admin")
        ev = event_ok(event)
        done = store.video_done(ev)
        _tes, ms = fetch(ev)
        todo = [{"key": m["key"], "video": m["video"], "time": m.get("time"), "red": m["alliances"]["red"]["team_keys"],
                 "blue": m["alliances"]["blue"]["team_keys"]} for m in ms
                if m["status"] == "Completed" and m.get("video") and m["key"] not in done]
        return {"event": ev, "todo": sorted(todo, key=lambda x: x["time"] or 0)}

    @app.post("/api/video")
    def video(request: Request, body: dict = Body(...)):
        """{event, match_key, source, teams: {team: {metric: number}}}.  Metrics are free-form numbers; the ones scoring.ROLE_SOURCES
        knows (shoot_share, feed_share, defense_share, auto_fuel_est, climb_level, speed) feed the role scores."""
        need(request, "admin")
        ev = event_ok(str(body.get("event", "")))
        mk, srcname = str(body.get("match_key", "")), str(body.get("source", "video"))[:30]
        if not mk.startswith(ev + "_"):
            raise HTTPException(400, "match_key must belong to the event")
        n = 0
        for t, metrics in (body.get("teams") or {}).items():
            data = {str(k)[:40]: float(v) for k, v in (metrics or {}).items()
                    if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v}
            store.put_video(ev, mk, int(t), srcname, data)
            n += 1
        changed(ev)
        return {"saved": n}

    @app.exception_handler(ValueError)
    async def bad_value(_request: Request, exc: ValueError):
        return JSONResponse({"detail": f"bad value: {exc}"}, status_code=400)

    return app

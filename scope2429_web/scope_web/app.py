"""
The Scope2429 website: upload a robot log, replay the dashboard in the browser, read the match report, render an MP4.

Run it with   uvicorn scope_web.app:create_app --factory --host 0.0.0.0 --port 8000     (see README.md and docker-compose.yml)

The site is open to anyone with the address: everyone can look at every match and add or change *practice* logs.  Only an admin (the Admin
button, /login, see auth.py) can change an important log.  The pages are written to be embedded in an <iframe> on the team
site: FRAME_ANCESTORS lists the sites allowed to do that, and nothing else may.
"""
from __future__ import annotations

import os
import re
import time
import urllib.error
from collections import defaultdict, deque
from html import escape as html_escape
from urllib.parse import quote
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .roster import Roster
from .auth import MEMBER_SESSION_SECONDS, SESSION_COOKIE, SESSION_SECONDS, Auth
from .backup import key_ok, source_files, stream_zip
from .batch import EventBatch
from .finder import RobotFinder
from .config import Settings, settings_from_env
from .jobs import RenderQueue, SyncQueue
from .pipeline import Pipeline
from .store import TIERS, LogStore, StorageFull, UploadError, battery_of, log_time, tier_of

STATIC = Path(__file__).resolve().parent.parent / "static"
DOCS = Path(__file__).resolve().parent.parent / "docs"
# What the How-to-use card plays: short public names for two files in docs/ (nothing else in that folder is served)
GUIDES = {"tutorial.mp4": ("Scope2429_Student_Tutorial.mp4", "video/mp4"), "tutorial.vtt": ("Scope2429_Student_Tutorial.vtt", "text/vtt")}


class RenderRequest(BaseModel):
    with_video: bool = False


class BatchRequest(BaseModel):
    event: str
    steps: list[str] = ["video", "sync", "robots", "render"]
    redo: bool = False


class MetaPatch(BaseModel):
    title: str | None = None
    youtube_url: str | None = None
    offset: float | None = None
    red_left: bool | None = None
    battery: str | None = None                                # the battery in the robot for this log (e.g. 2026-C); "" = not recorded
    tier: str | None = None                                   # "practice" | "important": only an admin may set it


def page_csp(s: Settings) -> str:
    """The security policy for our own pages: scripts only from us (and YouTube's player), no inline script or style."""
    media = "'self' blob:"
    return ("default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self' https://www.youtube.com https://s.ytimg.com; "
            "frame-src 'self' https://www.youtube.com https://www.youtube-nocookie.com; "
            f"media-src {media}; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors {s.frame_ancestors}")


# the match report is a self-contained HTML page with inline styles and no scripts: allow the styles, forbid everything else
# the summary page: our one picture and two links; inline styles, no scripts
SUMMARY_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
REPORT_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"


def create_app(settings: Settings | None = None, auth_verifier=None, replay_service=None,
               start_worker: bool = True) -> FastAPI:
    settings = settings or settings_from_env()                 # (the secrets leave the environment once they are read)
    store = LogStore(settings.data_dir, settings.max_upload_mb * 1024 * 1024, settings.console_max_mb * 1024 * 1024,
                     int(settings.min_free_gb * 1e9))
    auth = Auth(settings, verifier=auth_verifier)             # raises ConfigError if nothing is configured
    names = Roster(settings.roster_url, settings.roster_key)   # the team's names by e-mail, from Gear2429 (roster.py)
    show = lambda who: names.name(who) if "@" in (who or "") else who
    from . import replay as replay_mod                         # heavy import (OpenCV, the dashboard renderer)
    replay_mod.HOOT_TIMEOUT_S = settings.hoot_timeout_s        # owlet runs on files from strangers: it is stopped after this long
    replay_service = replay_service or replay_mod.Replay(settings.field_config)
    renders = RenderQueue(store, settings, replay_mod, start=start_worker, replay_drop=lambda lid: replay_service.drop(lid))
    pipeline = Pipeline(store, settings, replay_mod, replay_service, renders, start=start_worker)
    syncs = SyncQueue(store, settings, replay_mod, renders.heavy, start=start_worker, replay_drop=lambda lid: replay_service.drop(lid))
    pipeline.syncs = syncs
    finder = RobotFinder(store, replay_mod.robots_mod.parse, start=start_worker)      # a separate program finds the other robots (finder.py)
    renders.on_rendered = pipeline.submit       # a render with the match video read the fuel counter: rebuild the report with it
    if start_worker:                                           # logs from before the archive existed get their report (and video) too
        for m in store.list():
            # (a data folder restored from a backup has the hoot files but not their conversions: those are made again too)
            lost_hoot = any(not os.path.exists(c) for c in (m.get("hoot") or {}).get("converted") or [])
            if not store.report_path(m["id"]).exists() or "match_info" not in m or "boot_utc" not in m or lost_hoot:
                pipeline.submit(m["id"])

    if start_worker and settings.match13_api_key:             # logs from before the odds existed get them too (once; a failure is kept and can be refreshed)
        def backfill_odds():
            for m in store.list():
                old = m.get("match13") or {}
                if "match13" not in m or (old.get("status") == "ready" and "result" not in old):       # none yet, or stored before results existed
                    try:
                        pipeline.match13(m["id"])
                    except Exception:  # noqa - one bad log must not stop the rest
                        pass
        import threading
        threading.Thread(target=backfill_odds, name="match13-backfill", daemon=True).start()

    app = FastAPI(title="Scope2429", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings, app.state.store, app.state.auth = settings, store, auth
    app.state.replay, app.state.renders, app.state.pipeline = replay_service, renders, pipeline
    app.state.syncs, app.state.finder = syncs, finder
    csp = page_csp(settings)

    OPEN_PATHS = {"/login", "/logout", "/healthz", "/robots.txt", "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"}

    @app.middleware("http")
    async def team_only(request: Request, call_next):
        """Nothing but the sign-in itself is shown to someone who has not signed in: a page goes to /login (and back here afterwards),
        anything else (the API, the video) is a 401.  Search engines are not signed in, so they see nothing."""
        path = request.url.path
        backup_call = path == "/api/backup.zip" and key_ok(request.headers, settings.backup_key)   # the portal's one-click backup
        if (settings.require_login and auth.mode != "none" and path not in OPEN_PATHS and not path.startswith("/static/")
                and not backup_call and not auth.identify(request)[0]):
            if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
                back = path + ("?" + request.url.query if request.url.query else "")
                return RedirectResponse("/login?next=" + quote(back, safe="/"), status_code=303, headers={"Cache-Control": "no-store"})
            return JSONResponse({"detail": "Sign in with your team account first"}, status_code=401,
                                headers={"Cache-Control": "no-store", **({"WWW-Authenticate": 'Basic realm="Scope2429", charset="UTF-8"'} if auth.mode == "password" else {})})
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"                   # a search engine that gets this far is told to forget the page
        resp.headers.setdefault("Content-Security-Policy", csp)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"   # YouTube refuses to play (error 153) in a page that sends it no referrer
        return resp

    @app.exception_handler(StorageFull)
    async def storage_full(_request: Request, exc: StorageFull):
        return JSONResponse({"detail": str(exc)}, status_code=507)

    def user(request: Request) -> str:
        return request.app.state.auth.user(request)

    def admin_user(request: Request) -> str:
        return request.app.state.auth.require_admin(request)

    def editable(log_id: str, request: Request) -> dict:
        """The log's metadata, if this person may change it: anyone for a practice log, only an admin for an important one.
        (Changing includes re-rendering and rebuilding, which overwrite the processed video and report.)"""
        meta = meta_or_404(log_id)
        if tier_of(meta) == "important":
            request.app.state.auth.require_admin(request)                  # 401: not signed in (use the Admin button), 403: signed in, not an admin
        return meta

    def public(meta: dict) -> dict:
        """What the pages may see: the metadata plus which files and results exist (never a server path)."""
        m = dict(meta)
        lid = meta["id"]
        m["log_time"] = log_time(meta)
        m["console_files"] = [p.name for p in store.console_paths(lid)]
        m["hoot_files"] = [p.name for p in store.hoot_paths(lid)]
        m["missing_files"] = pipeline.waiting_for(lid)               # what the match still needs before it is processed
        m["tier"] = tier_of(meta)
        m["clip_ready"] = store.clip_path(lid).exists()
        m["robots_ready"] = store.robots_path(lid).exists()
        m["robot_finder"] = finder.worker()
        m["source_ready"] = replay_mod.cached_video(meta.get("youtube_url")) is not None
        m["report_ready"] = store.report_path(lid).exists()
        m["hoot"] = {k: v for k, v in (meta.get("hoot") or {}).items() if k != "converted"}
        return m

    def entry_for(meta: dict):
        hoots = tuple((meta.get("hoot") or {}).get("converted") or [])
        return app.state.replay.entry(meta["id"], store.log_path(meta["id"]), meta.get("title", ""), meta.get("red_left", True), hoots,
                                      battery=battery_of(meta), robots=store.robots_path(meta["id"]))

    def meta_or_404(log_id: str) -> dict:
        try:
            return store.get(log_id)
        except KeyError:
            raise HTTPException(404, "no such log")

    def tba_lookup(meta: dict) -> dict:
        """The match on The Blue Alliance: {"key", "videos", "teams"}; HTTPException with the reason if it cannot be had."""
        try:
            return replay_mod.tba_lookup(entry_for(meta).ml, settings.tba_auth_key)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise HTTPException(502, "The Blue Alliance rejected the key (TBA_AUTH_KEY on the server)")
            if e.code == 404:
                raise HTTPException(404, "The Blue Alliance has no such match (yet)")
            raise HTTPException(502, f"The Blue Alliance answered {e.code}")
        except HTTPException:
            raise
        except Exception as e:  # noqa - no network from the server, TBA down ...
            raise HTTPException(502, f"Could not reach The Blue Alliance ({type(e).__name__})")

    def lineup(log_id: str) -> list:
        """The six teams of a match, red first, from The Blue Alliance (what the robot finder is told to look for)."""
        try:
            by = tba_lookup(meta_or_404(log_id))["teams"]
            teams = [int(v) for c in ("red", "blue") for v in by.get(c) or []]
        except Exception:  # noqa - offline, refused, a team like "254B"
            teams = []
        if len(teams) != 6:
            raise HTTPException(502, "the six teams of this match could not be looked up on The Blue Alliance (needs TBA_AUTH_KEY on the server)")
        return teams

    def batch_video(log_id: str) -> str:
        """The batch's video step: the first video TBA has for the match, kept on the log (the batch syncs it itself)."""
        found = tba_lookup(meta_or_404(log_id))
        if found["videos"]:
            store.update(log_id, {"youtube_url": found["videos"][0]})
            return found["videos"][0]
        return ""

    batch = EventBatch(store, syncs, renders, finder, batch_video, lineup, pipeline.waiting_for, start=start_worker)
    app.state.batch = batch

    # ------------------------------------------------------------------ pages
    @app.get("/robots.txt", include_in_schema=False)
    def robots():
        return Response("User-agent: *" + chr(10) + "Disallow: /" + chr(10), media_type="text/plain")

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True}

    def page(name: str) -> Response:
        """An HTML page whose script and style links carry the newest file time (?v=...): a changed file is a new address."""
        version = str(int(max(p.stat().st_mtime for p in STATIC.iterdir() if p.is_file())))
        html = re.sub(r'(/static/[\w.-]+\.(?:js|css))"', lambda m: f'{m.group(1)}?v={version}"', (STATIC / name).read_text(encoding="utf-8"))
        return Response(html, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})

    @app.get("/", include_in_schema=False)
    def index(_: str = Depends(user)):
        return page("index.html")

    @app.get("/pit", include_in_schema=False)
    def pit_page():
        """The pit display: the newest processed Important match, full-screen on a loop (see static/pit.js)."""
        return page("pit.html")

    @app.get("/api/pit")
    def pit_list(limit: int = Query(10, ge=1, le=20)):
        """The pit display's list: the last `limit` Important matches whose MP4 is ready, the most recently played (by log time, not by when the video was rendered) first.  Small on purpose,
        since the display asks for it every minute.  `v` changes when a match is rendered again, so the display fetches the new video once."""
        out = []
        for m in store.list():
            mp4 = m.get("mp4") or {}
            if tier_of(m) != "important" or mp4.get("status") != "ready":
                continue
            out.append({"id": m["id"], "title": m.get("title", ""), "match_info": m.get("match_info") or m.get("match_label") or m.get("title") or "",
                        "event_label": m.get("event_label") or m.get("event") or "", "log_time": log_time(m), "v": int(mp4.get("rendered_at") or 0),
                        "bytes": mp4.get("bytes") or 0, "local": store.video_path(m["id"]).exists()})
        out.sort(key=lambda x: x["log_time"], reverse=True)
        return out[:limit]

    @app.get("/view/{log_id}", include_in_schema=False)
    def viewer(log_id: str, _: str = Depends(user)):
        meta_or_404(log_id)
        return page("viewer.html")

    # ------------------------------------------------------------------ admin sign-in
    def safe_next(target: str) -> str:
        """Where to go after signing in: a path on this site only (never another site)."""
        bad = target.startswith("//") or "\\" in target or "\n" in target or "\r" in target
        return target if target.startswith("/") and not bad else "/"

    def notice(title: str, body: str, status: int) -> HTMLResponse:
        return HTMLResponse(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
                            f'<title>{html_escape(title)}</title><link rel="stylesheet" href="/static/app.css"></head><body><main class="wide"><p><a class="portal" href="https://team.frc2429.org" title="Team2429, the main portal: all the team sites">&larr; Team2429</a></p><section class="card">'
                            f'<h2>{html_escape(title)}</h2><p>{body}</p><p><a class="btn" href="/">Back to the matches</a></p></section></main></body></html>',
                            status_code=status, headers={"Cache-Control": "no-store"})

    @app.get("/login", include_in_schema=False)
    def login(request: Request, next: str = "/"):
        """The Admin button.  Cloudflare Access (the team's application, in front of the whole site) has vouched for the address; one
        on the ADMIN_EMAILS list gets our own admin session cookie, any other a member's."""
        a = request.app.state.auth
        target = safe_next(next)
        if a.mode == "none":
            return RedirectResponse(target)
        if a.mode == "password":
            _name, admin = a.identify(request)
            if not admin:
                raise HTTPException(401, "Admin password required", headers={"WWW-Authenticate": 'Basic realm="Scope2429", charset="UTF-8"'})
            return RedirectResponse(target)
        who = a.cf_identity(request)
        if not who:
            return notice("Admin sign-in is not available", "Cloudflare Access did not sign this request. This site has to be behind the team's Cloudflare Access application.", 401)
        if who.lower() not in settings.admins and settings.require_login:     # a team member: signed in for the site, not an admin
            resp = RedirectResponse(target)
            resp.set_cookie(SESSION_COOKIE, a.make_session(who, MEMBER_SESSION_SECONDS), max_age=MEMBER_SESSION_SECONDS, httponly=True,
                            samesite="lax", secure=request.url.scheme == "https")
            return resp
        if who.lower() not in settings.admins:
            return notice("Not an admin", f"{html_escape(who)} is signed in but is not on the admin list. Everything else on the site works without signing in. "
                                          f'<a href="/logout">Sign out</a> to try another address.', 403)
        resp = RedirectResponse(target)
        resp.set_cookie(SESSION_COOKIE, a.make_session(who), max_age=SESSION_SECONDS, httponly=True, samesite="lax", secure=request.url.scheme == "https")
        return resp

    @app.get("/logout", include_in_schema=False)
    def logout(request: Request):
        """Forget the admin here and, in Cloudflare mode, end the Cloudflare Access session too (so the next sign-in asks for a new PIN)."""
        a = request.app.state.auth
        if a.mode == "cloudflare":
            resp = RedirectResponse(f"https://{settings.cf_team_domain}.cloudflareaccess.com/cdn-cgi/access/logout")
        elif a.mode == "password":
            resp = notice("Signed out", "Close the browser, or sign in again with the Admin button, to be sure the password is forgotten.", 401)
            resp.headers["WWW-Authenticate"] = 'Basic realm="Scope2429", charset="UTF-8"'     # makes the browser drop the saved password
        else:
            resp = RedirectResponse("/")
        resp.delete_cookie(SESSION_COOKIE)
        return resp

    @app.get("/apple-touch-icon.png", include_in_schema=False)
    @app.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
    def touch_icon():
        """The team logo for an iPhone's home screen.  No sign-in: iOS fetches it on its own, without the page's cookies."""
        return FileResponse(STATIC / "blockhead-192.png", headers={"Cache-Control": "max-age=86400"})

    @app.get("/guide/{name}", include_in_schema=False)
    def guide(name: str, _: str = Depends(user)):
        """The tutorial video and its captions.  FileResponse answers Range requests, which an iPhone needs to play (and seek in) a video."""
        if name not in GUIDES or not (DOCS / GUIDES[name][0]).is_file():
            raise HTTPException(404)
        f, mime = GUIDES[name]
        return FileResponse(DOCS / f, media_type=mime, headers={"Cache-Control": "public, max-age=3600"},
                            content_disposition_type="inline", filename=f)

    @app.get("/static/{name:path}", include_in_schema=False)
    def static_files(name: str, _: str = Depends(user)):
        p = (STATIC / name).resolve()
        if STATIC.resolve() not in p.parents or not p.is_file():
            raise HTTPException(404)
        return FileResponse(p, headers={"Cache-Control": "no-cache"})

    # ------------------------------------------------------------------ logs
    @app.get("/api/me")
    def me(request: Request):
        name, admin = request.app.state.auth.identify(request)
        out = {"user": name, "admin": admin}
        if "@" in (name or ""):
            out["name"] = show(name)                           # the team list's name for that e-mail
        return out

    @app.get("/api/logs")
    def list_logs(_: str = Depends(user)):
        return [public(m) for m in store.list()]                  # newest log first

    @app.get("/api/logs/{log_id}")
    def get_log(log_id: str, _: str = Depends(user)):
        return public(meta_or_404(log_id))

    recent = {"upload": defaultdict(deque), "attach": defaultdict(deque)}      # visitor address -> times of what it added lately

    def allowed(request: Request, kind: str, limit: int, n: int = 1) -> bool:
        """The site is open, so a visitor (not an admin) may add only so many files per hour from one address: `kind` is "upload"
        (robot logs) or "attach" (.hoot and console files); `n` files are being added now."""
        if limit <= 0:
            return True
        book = recent[kind]
        ip = request.headers.get("CF-Connecting-IP") or (request.client.host if request.client else "")
        now = time.time()
        if len(book) > 5000:                                     # addresses that came once and never again
            for k in [k for k, q in book.items() if not q or now - q[-1] > 3600]:
                del book[k]
        q = book[ip]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) + n > limit:
            return False
        q.extend([now] * n)
        return True

    def upload_allowed(request: Request) -> bool:
        return allowed(request, "upload", settings.upload_limit_per_hour)

    def attach_allowed(request: Request, n: int) -> None:
        _name, admin = request.app.state.auth.identify(request)
        if not admin and not allowed(request, "attach", settings.attach_limit_per_hour, n):
            raise HTTPException(429, "Too many files added from this address for now: try again in an hour")

    @app.post("/api/upload")
    def upload(log: UploadFile = File(...), console: UploadFile | None = File(None), hoot: list[UploadFile] = File(default=[]),
               tier: str = Form("practice"), request: Request = None):
        who, admin = request.app.state.auth.identify(request)
        who = who or "anonymous"
        if not admin and not upload_allowed(request):
            raise HTTPException(429, "Too many uploads from this address for now: try again in an hour")
        tier = tier if admin and tier in TIERS else "practice"             # a visitor's uploads are always practice; an admin may file one as important
        try:
            log_id, created = store.save_log(log.file, log.filename or "log.wpilog")
        except UploadError as e:
            raise HTTPException(400, str(e))
        if created:
            try:
                summary = replay_mod.summarize(store.log_path(log_id))
            except Exception:  # noqa - a log we cannot read is not kept
                store.delete(log_id)
                raise HTTPException(400, "could not read that log (is it a complete .wpilog from the robot?)")
            store.put(log_id, {"id": log_id, "filename": store.log_path(log_id).name, "size": store.log_path(log_id).stat().st_size,
                               "uploaded_at": store.now(), "uploaded_by": show(who), **summary,
                               "youtube_url": "", "offset": 0.0, "red_left": True, "mp4": {"status": "none"}, "tier": tier})
        extra = [f for f in ([console] if console is not None else []) + list(hoot) if f.filename]
        if extra:
            if tier_of(store.get(log_id)) == "important" and not admin:
                raise HTTPException(403, "This is an important log: only an admin can add files to it")
            attach_allowed(request, len(extra))
            save_extras(log_id, extra)
        if created and not extra:
            pipeline.submit(log_id)
        return {"id": log_id, "created": created, **public(meta_or_404(log_id))}

    def save_extras(log_id: str, files) -> list:
        """Store .hoot / console files for a log and have the pipeline redo what depends on them."""
        added = []
        for f in files:
            name = (f.filename or "").lower()
            try:
                if name.endswith(".hoot"):
                    added.append(store.save_hoot(log_id, f.file, f.filename))
                    hoot_meta = dict(store.get(log_id).get("hoot") or {})
                    store.patch_internal(log_id, hoot={**hoot_meta, "status": "pending"})      # convert it again
                elif name.endswith(".log"):
                    added.append(store.save_console(log_id, f.file, f.filename))
                else:
                    raise HTTPException(400, f"{f.filename}: only .hoot files and the robot's console .log can be added to a match")
            except UploadError as e:
                raise HTTPException(400, str(e))
        app.state.replay.drop(log_id)                          # the report and dashboard read these files
        pipeline.submit(log_id)
        return added

    @app.post("/api/attach")
    def attach_to_matching(request: Request, files: list[UploadFile] = File(...)):
        """.hoot / console files that come from another folder than the log: find the match each belongs to, the way the desktop app does.
        A hoot goes to the log whose event + match (CAEL_Q13) is in the hoot's file name; a console log goes to every log from the same robot boot."""
        _name, admin = request.app.state.auth.identify(request)
        metas = [m for m in store.list() if admin or tier_of(m) != "important"]       # a student cannot add to an important log
        attach_allowed(request, len(files))
        results = []
        for f in files:
            name = f.filename or ""
            lname = name.lower()
            targets, why = [], ""
            if lname.endswith(".hoot"):
                up = name.upper()
                for m in metas:
                    tok = replay_mod.hoot_mod.match_token(m.get("filename", ""))
                    if tok and tok in up:
                        targets.append(m)
                why = "No match in the archive is named like this file (its name must contain the match, like CAEL_Q13). Upload the .wpilog first, or open the match and add it there."
            elif lname.endswith(".log"):
                data = f.file.read(store.max_console_bytes + 1)
                if len(data) > store.max_console_bytes:
                    raise HTTPException(400, f"{name}: a console log may be up to {store.max_console_bytes // (1024 * 1024)} MB")
                e0 = replay_mod.console_epoch0(data)
                same = replay_mod.console_mod.SAME_BOOT_S
                targets = [m for m in metas if e0 is not None and m.get("boot_utc") and abs(m["boot_utc"] - e0) <= same]
                why = ("This console log has no clock stamps." if e0 is None
                       else "No log from the same robot boot is in the archive. Upload the .wpilog first, or open the match and add it there.")
            else:
                raise HTTPException(400, f"{name}: only .hoot files and the robot's console .log can be added this way")
            for m in targets:
                f.file.seek(0)
                save_extras(m["id"], [f])
            results.append({"file": name, "matches": [{"id": m["id"], "title": m.get("title", "")} for m in targets], "why": "" if targets else why})
        return {"results": results}

    @app.post("/api/logs/{log_id}/attach")
    def attach(log_id: str, request: Request, files: list[UploadFile] = File(...), _: dict = Depends(editable)):
        meta_or_404(log_id)
        files = [f for f in files if f.filename]
        attach_allowed(request, len(files))
        added = save_extras(log_id, files)
        return {"added": added, **public(meta_or_404(log_id))}

    @app.post("/api/logs/{log_id}/process-anyway")
    def process_anyway(log_id: str, _: dict = Depends(editable)):
        """The boot really has no .hoot or console log (Phoenix logging was off): process the match with what it has."""
        meta_or_404(log_id)
        store.patch_internal(log_id, waived=True)
        pipeline.submit(log_id)
        return {"queued": log_id}

    @app.post("/api/logs/{log_id}/reprocess")
    def reprocess(log_id: str, _: dict = Depends(editable)):
        """Build the report again (and the hoot, if it failed or is new)."""
        meta = meta_or_404(log_id)
        if (meta.get("hoot") or {}).get("status") == "failed":
            store.patch_internal(log_id, hoot={**meta["hoot"], "status": "pending"})
        app.state.replay.drop(log_id)
        pipeline.submit(log_id)
        return {"queued": log_id}

    @app.post("/api/logs/{log_id}/match13")
    def refresh_match13(log_id: str, _: dict = Depends(editable)):
        """Ask match13.com for the match's odds again (the pipeline asks once, on upload)."""
        meta_or_404(log_id)
        if not settings.match13_api_key:
            raise HTTPException(400, "the server has no MATCH13_API_KEY")
        return pipeline.match13(log_id)

    @app.post("/api/logs/{log_id}/tba")
    def find_tba_video(log_id: str, _: dict = Depends(editable)):
        """Look the match up on The Blue Alliance; if the log has no video link yet, keep the first one found."""
        meta = meta_or_404(log_id)
        found = tba_lookup(meta)
        if found["videos"] and not meta.get("youtube_url"):
            meta = store.update(log_id, {"youtube_url": found["videos"][0]})
            pipeline.auto_sync(log_id)
        return {**found, "meta": meta}

    @app.patch("/api/logs/{log_id}")
    def patch_log(log_id: str, body: MetaPatch, request: Request, _: dict = Depends(editable)):
        if body.tier is not None:
            request.app.state.auth.require_admin(request)                  # promoting / demoting is the admins' call
            if body.tier not in TIERS:
                raise HTTPException(400, "tier must be practice or important")
            store.patch_internal(log_id, tier=body.tier)
        before = battery_of(meta_or_404(log_id))
        try:
            meta = store.update(log_id, body.model_dump(exclude_none=True, exclude={"tier"}))
        except UploadError as e:
            raise HTTPException(400, str(e))
        if battery_of(meta) != before:                     # the report is headed by the battery: build it again (the numbers stay)
            app.state.replay.drop(log_id)
            pipeline.submit(log_id)
        return meta

    @app.delete("/api/logs/{log_id}")
    def delete_log(log_id: str, _: str = Depends(editable)):
        """Remove a log and everything made from it."""
        meta_or_404(log_id)
        renders.cancel(log_id)
        replay_mod.forget_hoot_cache(store.hoot_paths(log_id))
        app.state.replay.drop(log_id)
        renders.forget(log_id)
        store.delete(log_id)
        return {"deleted": log_id}

    @app.delete("/api/logs/{log_id}/video")
    def delete_video(log_id: str, _: str = Depends(editable)):
        """Remove the rendered MP4 (a bad render); the log and its report stay and it can be rendered again."""
        meta_or_404(log_id)
        renders.cancel(log_id)
        store.delete_video(log_id)
        renders.forget(log_id)
        store.patch_internal(log_id, mp4={"status": "none"})
        return {"deleted": "video"}

    @app.delete("/api/logs/{log_id}/report")
    def delete_report(log_id: str, _: str = Depends(editable)):
        meta_or_404(log_id)
        store.delete_report(log_id)
        store.patch_internal(log_id, report={"status": "none"})
        return {"deleted": "report"}

    @app.delete("/api/logs/{log_id}/hoot")
    def delete_hoot(log_id: str, _: str = Depends(editable)):
        """Remove the uploaded hoot files and what was made from them; the report is rebuilt without it."""
        meta_or_404(log_id)
        replay_mod.forget_hoot_cache(store.delete_hoots(log_id))
        store.patch_internal(log_id, hoot={"files": [], "status": "none"})
        app.state.replay.drop(log_id)
        store.delete_report(log_id)
        pipeline.submit(log_id)
        return {"deleted": "hoot"}

    @app.delete("/api/logs/{log_id}/console")
    def delete_console(log_id: str, _: str = Depends(editable)):
        meta_or_404(log_id)
        store.delete_console(log_id)
        app.state.replay.drop(log_id)
        store.delete_report(log_id)
        pipeline.submit(log_id)
        return {"deleted": "console"}

    # ------------------------------------------------------------------ the admin's backup: for safe keeping or a rebuild
    BACKUPS = {"meta": "the details of every match (small)", "logs": "the details and every uploaded file: enough to rebuild the site",
               "all": "everything, with the reports and rendered MP4s"}

    @app.get("/api/backup.zip")
    def backup(request: Request, what: str = "meta", source: int = 0):
        """The archive as one zip, laid out like the data folder: unpacked into an empty DATA_PATH it is the site again.  Sent while
        it is made (it can be many GB), so nothing extra is written on the server.  source=1 adds the site's code under source/
        (the portal's one-click backup of every site asks for it, with BACKUP_KEY)."""
        if not key_ok(request.headers, settings.backup_key):
            admin_user(request)
        if what not in BACKUPS:
            raise HTTPException(400, "what must be meta, logs or all")
        stamp = time.strftime("%Y-%m-%d")
        files = list(store.backup_files(what))
        n = sum(1 for name, _p in files if name.startswith("meta/"))
        size = sum(p.stat().st_size for _name, p in files if p.exists())
        readme = f"""Scope2429 Web backup, {stamp}
==============================

{BACKUPS[what].capitalize()}.  {n} matches, {len(files)} files, {size / 1e6:.0f} MB before compression.

  meta/<id>.json        what the site knows about a match: title, event, tier (important / practice), battery, YouTube link and
                        sync offset, match odds, and the state of its report and MP4.  JSON, readable in any text editor
  logs/<id>/            the files that were uploaded: the robot's .wpilog, console_*.log, hoot/*.hoot, clip.mp4, robots.json   (logs, all)
  reports/<id>.html     the match report and its one-page picture <id>.png                                          (all)
  videos/<id>.mp4       the rendered dashboard video                                                                (all)
{"  source/               the site's code (scope2429_web): not needed to restore the data, but there to rebuild or change it" + chr(10) if source else ""}
<id> is the first 16 hex digits of the log's SHA-256, so the same log always has the same id.

To rebuild the site
-------------------
1. Stop it:   docker compose down          (in scope2429_web on the server)
2. Unpack this zip into the data folder (DATA_PATH in .env), so that meta/ and logs/ are directly inside it.
3. Start it:  docker compose up -d --build

On start the site builds every report that is missing and converts the hoot files again.  The MP4s are not made by themselves:
open a match and press Render (the YouTube link and its sync offset are kept), or restore them from an "all" backup.
A "meta" backup alone lists the matches but cannot replay them: it needs the logs.

Not in any backup: .env (the sign-in settings and keys; keep a copy of that file somewhere safe as well), the admin session key,
and the downloaded YouTube videos and tools, which are fetched again when needed.
"""
        code = list(source_files(Path(__file__).resolve().parent.parent)) if source else []
        return StreamingResponse(stream_zip([("README.txt", readme), *files, *code]), media_type="application/zip",
                                 headers={"Content-Disposition": f'attachment; filename="scope2429_backup_{what}_{stamp}.zip"',
                                          "Cache-Control": "no-store"})

    # ------------------------------------------------------------------ the match clip (admins)
    @app.post("/api/logs/{log_id}/clip")
    def upload_clip(log_id: str, clip: UploadFile = File(...), offset: float | None = Form(None), _: str = Depends(admin_user)):
        """The match video Scope2429 cut from the day stream, for a match with no video of its own on TBA / YouTube.  The server renders the
        dashboard with it and plays it next to the replay.  `offset` is the video time (in the clip) at which autonomous starts, if known;
        otherwise run Auto-sync."""
        meta_or_404(log_id)
        try:
            size = store.save_clip(log_id, clip.file)
        except UploadError as e:
            raise HTTPException(400, str(e))
        store.patch_internal(log_id, clip={"status": "ready", "bytes": size, "at": store.now(), "filename": (clip.filename or "")[:120]})
        if offset is not None:
            store.update(log_id, {"offset": offset})
        return public(meta_or_404(log_id))

    @app.get("/api/logs/{log_id}/clip")
    def get_clip(log_id: str, _: str = Depends(user)):
        meta_or_404(log_id)
        path = store.clip_path(log_id)
        if not path.exists():
            raise HTTPException(404, "no clip uploaded for this match")
        return FileResponse(path, media_type="video/mp4")

    @app.delete("/api/logs/{log_id}/clip")
    def delete_clip(log_id: str, _: str = Depends(admin_user)):
        meta_or_404(log_id)
        store.delete_clip(log_id)
        store.patch_internal(log_id, clip={"status": "none"})
        return {"deleted": "clip"}

    # ------------------------------------------------------------------ the other robots' positions (admins)
    @app.post("/api/logs/{log_id}/robots")
    def upload_robots(log_id: str, robots: UploadFile = File(...), _: str = Depends(admin_user)):
        """Where the other robots were, found in the match video on a laptop (the desktop Scope2429's field_robots.py).  Only positions come
        here: the models that find them are AGPL and are not part of this site."""
        meta_or_404(log_id)
        try:
            found = store.save_robots(log_id, robots.file, replay_mod.robots_mod.parse)
        except UploadError as e:
            raise HTTPException(400, str(e))
        store.patch_internal(log_id, robots={"teams": found["teams"], "at": store.now()})
        return public(meta_or_404(log_id))

    @app.post("/api/logs/{log_id}/robots/find")
    def find_robots(log_id: str, _: dict = Depends(editable)):
        """Ask the robot finder to find the other robots in this match's video."""
        meta = meta_or_404(log_id)
        if not finder.worker()["running"]:
            raise HTTPException(503, "the robot finder is not running on the server")
        clip = store.clip_path(log_id).exists()
        if not clip and not meta.get("youtube_url"):
            raise HTTPException(400, "add the YouTube link first")
        if not meta.get("has_match"):
            raise HTTPException(400, "this log has no match start, so its robots cannot be lined up with a video")
        teams = lineup(log_id)
        store.check_space()
        return finder.submit(log_id, teams, meta.get("youtube_url") or "", clip, float(meta.get("offset") or 0.0))

    @app.get("/api/logs/{log_id}/robots/find")
    def find_robots_status(log_id: str, _: str = Depends(user)):
        meta_or_404(log_id)
        return finder.status(log_id)

    @app.delete("/api/logs/{log_id}/robots/find")
    def cancel_find_robots(log_id: str, _: dict = Depends(editable)):
        finder.cancel(log_id)
        return {"ok": True}

    @app.delete("/api/logs/{log_id}/robots")
    def delete_robots(log_id: str, _: str = Depends(admin_user)):
        meta_or_404(log_id)
        store.delete_robots(log_id)
        store.patch_internal(log_id, robots={}, robots_job={})
        return {"deleted": "robots"}

    # ------------------------------------------------------------------ a whole event at once (admins, batch.py)
    @app.get("/api/batch")
    def batch_state(_: str = Depends(admin_user)):
        return {**batch.state(), "robot_finder": finder.worker()}

    @app.post("/api/batch")
    def batch_start(body: BatchRequest, who: str = Depends(admin_user)):
        """Find the video, sync it, find the robots and render the MP4 for every match of an event, skipping what is done already."""
        if "robots" in body.steps and not finder.worker()["running"]:
            raise HTTPException(503, "the robot finder is not running on the server: start it, or leave out the robots step")
        store.check_space()
        try:
            return batch.start(body.event, body.steps, body.redo, show(who))
        except ValueError as e:
            raise HTTPException(400, str(e))
        except RuntimeError as e:
            raise HTTPException(409, str(e))

    @app.delete("/api/batch")
    def batch_stop(_: str = Depends(admin_user)):
        batch.stop()
        return batch.state()

    # ------------------------------------------------------------------ the replay
    @app.get("/api/logs/{log_id}/frame.jpg")
    def frame(log_id: str, t: float = 0.0, w: int = Query(1280, ge=320, le=1920), _: str = Depends(user)):
        meta = meta_or_404(log_id)
        entry = entry_for(meta)
        t = max(meta.get("t_min", -5.0), min(meta.get("t_max", 5.0), t))
        return Response(app.state.replay.frame_jpeg(entry, t, w), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})

    def ensure_report(log_id: str, meta: dict) -> None:
        """Both stored report files exist afterwards: built now (and kept) when either is missing (a log from before the picture existed)."""
        if store.report_path(log_id).exists() and store.report_png_path(log_id).exists():
            return
        wait = pipeline.waiting_for(log_id)
        if wait:
            raise HTTPException(409, "This match is waiting for its " + " and ".join(wait) + " file: it is processed when all three are here")
        entry = entry_for(meta)
        html, png, stats = app.state.replay.report_files(entry, replay_mod.report_flux(meta, entry.ml))
        store.report_png_path(log_id).write_bytes(png)
        store.report_path(log_id).write_text(html, encoding="utf-8")
        store.patch_internal(log_id, report={"status": "ready", "at": store.now(), "hoot": bool((meta.get("hoot") or {}).get("converted")),
                                             "console": bool(store.console_paths(log_id))}, battery_stats=stats)

    @app.get("/api/logs/{log_id}/report")
    @app.get("/report/{log_id}", include_in_schema=False)
    def report(log_id: str, _: str = Depends(user)):
        """What a click on Report opens: the one-page summary picture, with a button to the detailed report at the bottom."""
        meta = meta_or_404(log_id)
        ensure_report(log_id, meta)
        title = html_escape(meta.get("title") or log_id)
        page_html = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
                     f"<title>Match report: {title}</title><style>body{{margin:0;background:#18181a;color:#eee;font:15px system-ui,sans-serif;text-align:center}}"
                     f"img{{display:block;width:100%;max-width:1600px;margin:0 auto}}.bar{{padding:18px}}"
                     f"a.btn{{display:inline-block;margin:4px 8px;padding:10px 18px;border-radius:6px;background:#4cc3ff;color:#06222f;font-weight:600;text-decoration:none}}"
                     f"a.btn.alt{{background:#2a2d31;color:#e6e8ea;border:1px solid #444}}</style></head><body>"
                     f'<img src="/api/logs/{log_id}/report.png" alt="One-page match report: {title}">'
                     f'<div class="bar"><a class="btn" href="/report/{log_id}/full" target="_blank" rel="noopener">Detailed report</a>'
                     f'<a class="btn alt" href="/api/logs/{log_id}/report.png" download="{log_id}_report.png">Download the picture (for Slack)</a></div></body></html>')
        return Response(page_html, media_type="text/html; charset=utf-8", headers={"Content-Security-Policy": SUMMARY_CSP, "Cache-Control": "no-cache"})

    @app.get("/api/logs/{log_id}/report.png")
    def report_png(log_id: str, _: str = Depends(user)):
        meta = meta_or_404(log_id)
        ensure_report(log_id, meta)
        return FileResponse(store.report_png_path(log_id), media_type="image/png", headers={"Cache-Control": "no-cache"})

    @app.get("/report/{log_id}/full", include_in_schema=False)
    @app.get("/api/logs/{log_id}/report/full")
    def report_full(log_id: str, _: str = Depends(user)):
        """The detailed match report (every finding and table)."""
        meta = meta_or_404(log_id)
        ensure_report(log_id, meta)
        return Response(store.report_path(log_id).read_text(encoding="utf-8"), media_type="text/html; charset=utf-8",
                        headers={"Content-Security-Policy": REPORT_CSP, "Cache-Control": "no-cache"})

    # ------------------------------------------------------------------ batteries
    @app.get("/api/batteries")
    def batteries(_: str = Depends(user)):
        """The battery ids to offer in the selector: the season's default set plus any typed in on a log."""
        used = {battery_of(m) for m in store.list() if battery_of(m)}
        return {"batteries": sorted(set(replay_mod.battery_mod.DEFAULT_BATTERIES) | used)}

    @app.get("/batteries", include_in_schema=False)
    def battery_page(_: str = Depends(user)):
        """Every match's battery numbers side by side (scope2429/battery_report.py).  A log without a battery picked is listed as '?',
        never guessed.  Logs processed before the battery numbers existed get them worked out in the background."""
        recs, missing = [], 0
        for m in store.list():
            st = m.get("battery_stats")
            if not st:
                if (m.get("report") or {}).get("status") == "ready":
                    missing += 1
                    pipeline.submit(m["id"])
                continue
            bat = battery_of(m)
            label = (f"{m.get('event', '')} {m.get('match_label', '')}".strip() if m.get("match_label")      # short: the chart labels are rotated
                     else f"practice {log_time(m)[5:16]}")
            recs.append({"label": label, "when": log_time(m), "battery": bat, "stats": {**st, "battery": bat}, "href": f"/view/{m['id']}"})
        page_html = replay_mod.battery_report_mod.render(recs, "Battery report: Scope2429 archive")
        if missing:
            page_html = page_html.replace("</h1>", f'</h1><p class="note">{missing} older match(es) are being analysed for their battery '
                                                    "numbers; reload in a few minutes.</p>", 1)
        page_html = page_html.replace("<main>", '<main><p><a href="/">&larr; All matches</a></p>', 1)
        return Response(page_html, media_type="text/html; charset=utf-8", headers={"Content-Security-Policy": REPORT_CSP, "Cache-Control": "no-cache"})

    # ------------------------------------------------------------------ MP4
    @app.post("/api/logs/{log_id}/render")
    def start_render(log_id: str, body: RenderRequest | None = None, _: dict = Depends(editable)):
        meta = meta_or_404(log_id)
        wait = pipeline.waiting_for(log_id)
        if wait:
            raise HTTPException(409, "This match is waiting for its " + " and ".join(wait) + " file: it is processed when all three are here")
        with_video = bool(body and body.with_video)
        if with_video and not meta.get("youtube_url") and not store.clip_path(log_id).exists():
            raise HTTPException(400, "add the YouTube link (and the video time at which the match starts) first")
        return renders.submit(log_id, with_video)

    @app.post("/api/logs/{log_id}/sync")
    def start_sync(log_id: str, _: dict = Depends(editable)):
        """Auto-sync the log with its YouTube video (the desktop app's sound + match-clock sync); the result becomes the offset."""
        meta = meta_or_404(log_id)
        if not meta.get("youtube_url") and not store.clip_path(log_id).exists():
            raise HTTPException(400, "add the YouTube link first")
        if not meta.get("has_match"):
            raise HTTPException(400, "this log has no match start (no autonomous enable), so there is nothing to sync the video to")
        return syncs.submit(log_id)

    @app.post("/api/logs/{log_id}/source")
    def fetch_source(log_id: str, _: dict = Depends(editable)):
        """Download the YouTube video to the server (once), so the page can play that copy beside the replay: no YouTube title over the match clock."""
        meta = meta_or_404(log_id)
        if not meta.get("youtube_url"):
            raise HTTPException(400, "add the YouTube link first")
        return syncs.submit(log_id, only_video=True)

    @app.get("/api/logs/{log_id}/source")
    def get_source(log_id: str, u: str = "", _: str = Depends(user)):
        """The server's copy of the log's YouTube video (u only changes the address when the link changes, so the browser never reuses the old one)."""
        meta = meta_or_404(log_id)
        path = replay_mod.cached_video(meta.get("youtube_url"))
        if path is None:
            raise HTTPException(404, "the match video has not been downloaded yet")
        return FileResponse(path, media_type="video/mp4" if path.suffix == ".mp4" else None, headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/api/logs/{log_id}/sync")
    def sync_status(log_id: str, _: str = Depends(user)):
        meta_or_404(log_id)
        return syncs.status(log_id)

    @app.get("/api/logs/{log_id}/render")
    def render_status(log_id: str, _: str = Depends(user)):
        meta_or_404(log_id)
        return renders.status(log_id)

    @app.delete("/api/logs/{log_id}/render")
    def cancel_render(log_id: str, _: dict = Depends(editable)):
        meta_or_404(log_id)
        renders.cancel(log_id)
        return {"cancelling": log_id}

    @app.get("/api/logs/{log_id}/video")
    def video(log_id: str, download: int = 0, local: int = 0, _: str = Depends(user)):
        """The rendered MP4, from this server's disk.  (local=1 is accepted for the pit display's older links; every video is local now.)"""
        meta = meta_or_404(log_id)
        mp4 = meta.get("mp4") or {}
        if mp4.get("status") != "ready":
            raise HTTPException(404, "no video rendered yet")
        path = store.video_path(log_id)
        if not path.exists():
            raise HTTPException(404, "the video file is gone; render it again")
        name = (meta.get("title") or log_id).replace("/", "-") + ".mp4"
        return FileResponse(path, media_type="video/mp4", filename=name if download else None, headers={"Cache-Control": "no-cache"})

    return app

"""Team2429 portal: one page with a tile for each team site (Scope, Gear, Scout, ...), behind Cloudflare Access.

Cloudflare Access does the signing in (a one-time code e-mailed to the member's @lacanadaengineeringclub.org address).  This app
checks Access's signed token itself as well, so a request that did not come through Access (someone on the NAS's network going
straight to the port) is turned away.  Who may sign in is decided only by the Access application's policies in the Cloudflare
dashboard: Cloudflare signs a token for this application (its AUD tag) only after a policy let the person in.

Settings, all from the environment (see .env.example):
    CF_ACCESS_TEAM_DOMAIN   "<team>" of <team>.cloudflareaccess.com
    CF_ACCESS_AUD           the Access application's "Application Audience (AUD) Tag"
    ALLOWED_DOMAIN          the club e-mail domain the Help page tells students to use (default lacanadaengineeringclub.org)
    ADMIN_EMAILS            comma-separated: like mentors, they change or delete anyone's manual or simulator (even when Gear is down)
    LOCAL_MODE=1            no Cloudflare at all: a laptop preview that shows the page to anyone (never on the server)
    LINKS_FILE              the tiles (default: links.json next to this package; a copy on the data volume overrides it)
    DATA_DIR                where the Manuals shelf keeps its files (default ./data; /data in the container)
    MANUALS_MAX_MB          largest manual taken (default 100: Cloudflare refuses bigger uploads on its free plan anyway)
    SIMS_MAX_MB             largest simulator (an HTML page) the Sim Playground takes (default 20)
    MIN_FREE_GB             uploads are refused when the data disk has less free than this (default 1)
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import time
from pathlib import Path
from urllib.parse import unquote

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from starlette.background import BackgroundTask

from . import everything
from .backup import source_files, stream_zip
from .manuals import (CATEGORIES, NOTE_MAX, TITLE_MAX, TYPES, Duplicate, Manuals, ManualShelf, StorageFull, clean_name, clean_note,
                      clean_title, ext_of, signature_ok)
from .roster import Roster
from .sims import EXPORT_README as SIMS_README
from .sims import SANDBOX, SIM_NOTE_NEEDED, SIM_TYPES, looks_like_html, title_of

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "static"


class Settings:
    def __init__(self, env: dict | None = None) -> None:
        e = os.environ if env is None else env
        self.team = e.get("CF_ACCESS_TEAM_DOMAIN", "").strip()
        self.aud = e.get("CF_ACCESS_AUD", "").strip()
        self.domain = e.get("ALLOWED_DOMAIN", "lacanadaengineeringclub.org").strip().lower().lstrip("@")
        self.admins = {x.strip().lower() for x in e.get("ADMIN_EMAILS", "").split(",") if x.strip()}
        self.local = e.get("LOCAL_MODE", "") == "1"
        self.links_file = Path(e.get("LINKS_FILE") or HERE / "links.json")
        self.roster_url, self.roster_key = e.get("ROSTER_URL", "").strip(), e.get("ROSTER_KEY", "").strip()
        # the one-click backup of every site: each site's address on the private Docker network, and the key they share
        self.backup_key = e.get("BACKUP_KEY", "").strip()
        self.backup_urls = {"gear": e.get("BACKUP_GEAR_URL") or "http://gear:8020", "scout": e.get("BACKUP_SCOUT_URL") or "http://scout:8010",
                            "scope": e.get("BACKUP_SCOPE_URL") or "http://scope:8000"}
        self.data_dir = Path(e.get("DATA_DIR") or "./data")
        self.manuals_max_mb = int(e.get("MANUALS_MAX_MB") or 100)
        self.sims_max_mb = int(e.get("SIMS_MAX_MB") or 20)
        self.min_free_gb = float(e.get("MIN_FREE_GB") or 1)


class Identity:
    """Who Cloudflare Access says this request is: the e-mail in its signed token, or "" if there is none or it does not check out."""

    def __init__(self, settings: Settings, verifier=None) -> None:
        self.s, self._verifier, self._jwks = settings, verifier, None

    def email(self, request: Request) -> str:
        token = request.headers.get("Cf-Access-Jwt-Assertion") or request.cookies.get("CF_Authorization")
        if not token:
            return ""
        try:
            return (self._verify(token) or "").strip().lower()
        except Exception:  # noqa - a token that does not prove who you are just means "not signed in", never a 500
            return ""

    def _verify(self, token: str) -> str:
        if self._verifier is not None:
            return self._verifier(token)
        import jwt                                            # PyJWT
        issuer = f"https://{self.s.team}.cloudflareaccess.com"
        if self._jwks is None:
            self._jwks = jwt.PyJWKClient(f"{issuer}/cdn-cgi/access/certs")
        key = self._jwks.get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.s.aud, issuer=issuer)
        return claims.get("email") or ""

    def allowed(self, email: str) -> bool:
        return bool(email)                                    # Cloudflare's policy already decided; a genuine token is the proof


def load_links(settings: Settings) -> list[dict]:
    try:
        links = json.loads(settings.links_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        links = json.loads((HERE / "links.json").read_text(encoding="utf-8"))
    return sorted((x for x in links if x.get("name") and x.get("url")), key=lambda x: x["name"].lower())      # the *2429 sites, A to Z


# The team's own pages: a row of their own under the *2429 sites, always (they are code in this app, not entries a mounted links.json
# could leave out).
BUILTIN_TILES = [
    {"name": "Team Roster", "url": "/roster", "color": "#c0392b", "desc": "Who is on the team, and how to reach them"},
    {"name": "Manuals", "url": "/manuals", "color": "#0e9aa7", "desc": "Manuals for tools, parts and gear, by category"},
    {"name": "Sim Playground", "url": "/sims", "color": "#d6336c", "desc": "Simulators the team built: try them in your browser"},
]


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#0f1217">
<title>{html.escape(title)}</title>
<link rel="icon" type="image/png" href="/static/blockhead-64.png">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta name="apple-mobile-web-app-title" content="Team2429">
<meta name="description" content="Team2429: the main portal to FRC Team 2429's sites">
<link rel="stylesheet" href="/static/portal.css">
</head><body>{body}</body></html>"""
    return HTMLResponse(doc, status_code=status, headers={"Cache-Control": "no-cache"})


HELP_FILES = {"intro.mp4": ("team2429_intro.mp4", "video/mp4"), "intro.vtt": ("team2429_intro.vtt", "text/vtt")}
APP_NOTES = [   # the Help page's "what each site is for"; the tiles themselves come from links.json
    ("Gear2429", "#e0a800", "https://gear.frc2429.org", "Every part and tool in the shop and the pit: what we have, which bin it is in, "
     "and what is already ordered. Scan a bin's label, log what you take, and put what the robot needs on the wish list.",
     "https://gear.frc2429.org/#help"),
    ("Scope2429", "#2f7de1", "https://scope.frc2429.org", "Our robot's matches, replayed from its own logs next to the match video: what the "
     "robot saw and did, battery reports, and a pit display.", "https://scope.frc2429.org/#howto"),
    ("Scout2429", "#2fa86b", "https://scout.frc2429.org", "Scouting at competitions: watch a match and record what each robot did, interview "
     "teams in their pits, and see the briefs and pick list the drive team uses.", ""),
    ("Skill2429", "#8e5bd9", "https://gear.frc2429.org/skills", "The skills you can learn on the team, as trees: safety, build, design, "
     "electrical, programming and more. Learn a skill, show a mentor, and they sign it off. Safety comes first.",
     "https://gear.frc2429.org/skills#help"),
    ("Pit2429", "#d9772b", "https://gear.frc2429.org/pit", "The competition pit: which battery is in the robot, next up and charging, "
     "the checklists before and after each match (with issues and an archive per match), and a monitor of our next match and the queue.", ""),
    ("Make2429", "#5a6b7d", "https://gear.frc2429.org/make", "The parts we cut, print or machine ourselves: get a part number "
     "(27-INT-014, with a revision letter), link it to Onshape, ask the shop to make some, and follow it from requested to done.",
     "https://gear.frc2429.org/make#help"),
    ("Team Roster", "#c0392b", "/roster", "Everyone on the team: student leaders, students and mentors, with a team e-mail and Slack name. "
     "Add your own Slack name so teammates can reach you.", ""),
    ("Manuals", "#0e9aa7", "/manuals", "A shelf of manuals for tools, parts and gear, by category: give it a title, drop in the PDF, its "
     "video and its slides together, add a short note, and everyone on the team can find it.", ""),
    ("Sim Playground", "#d6336c", "/sims", "Simulators the team has built (a robot arm, a shooter, a drivetrain...), each one web page with a "
     "note on what it shows. Open one to try it, or drop in one you made.", ""),
]


def help_page(domain: str, signed_in: bool) -> str:
    apps = "".join(f"""<div class="app" style="--c:{c}"><h3><a href="{html.escape(url)}">{name}</a></h3><p>{html.escape(text)}</p>
{f'<p class="more"><a href="{html.escape(more)}">Its own help and video</a></p>' if more else ''}</div>""" for name, c, url, text, more in APP_NOTES)
    d = html.escape(domain)
    return f"""<header><a class="home" href="/"><img src="/static/blockhead-64.png" alt="" width="36" height="36">
<span class="brand">Team<b>2429</b></span></a><a class="portal" href="/" title="Back to the portal: all the team sites">&larr; Team2429</a><span class="who"><a href="/">{'All sites' if signed_in else 'Sign in'}</a></span></header>
<main><h1>New here? Start with this</h1>
<p class="lead"><b>team.frc2429.org</b> is the team's main portal: sign in here once, and every team site opens from this page.</p>
<section class="card"><video class="tutorial" controls playsinline preload="metadata" src="/help/intro.mp4">
<track kind="captions" src="/help/intro.vtt" srclang="en" label="English" default></video>
<p class="dim">Signing in, and what each team site is for (under 3 minutes). Captions: the <b>CC</b> button.</p></section>
<section class="card"><h2>Sign in</h2><ol class="steps">
<li>Open <b>team.frc2429.org</b> on your phone or laptop.</li>
<li>Type your club e-mail, the one ending in <b>@{d}</b>, and tap <b>Send login code</b>.</li>
<li>Open your club e-mail, find the message from Cloudflare, and type its <b>6-digit code</b>.</li>
<li>Tap a site. You stay signed in on that device for a month, on every team site.</li></ol>
<p>On a phone, add the page to your home screen: iPhone <b>Share → Add to Home Screen</b>, Android <b>⋮ → Add to Home screen</b>.</p></section>
<section class="card"><h2>It did not work?</h2><dl>
<dt>No e-mail with a code</dt><dd>Wait a minute and look in spam. Check the address for typos, then ask for a new code. A code works once, for a few minutes.</dd>
<dt>"That account does not have access"</dt><dd>Only <b>@{d}</b> addresses get in, not a personal or school address. No club address yet? Ask a mentor.</dd>
<dt>A site says "Not signed in"</dt><dd>Use the links on team.frc2429.org rather than an old bookmark, and sign in again.</dd>
<dt>A shared or borrowed device</dt><dd>Sign out when you are done: <b>Sign out</b> at the top of team.frc2429.org.</dd>
<dt>Anything else</dt><dd>Ask a mentor. Never share your login code with anyone.</dd></dl></section>
<h2 class="sect">The team's sites</h2><div class="apps">{apps}</div></main>"""


def create_app(settings: Settings | None = None, verifier=None, roster: Roster | None = None, backup_fetch=None) -> FastAPI:
    s = settings or Settings()
    if not s.local and not (s.team and s.aud):
        raise SystemExit("Set CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD (Cloudflare Access), or LOCAL_MODE=1 for a laptop preview.")
    who = Identity(s, verifier)
    names = roster or Roster(s.roster_url, s.roster_key)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        r = await call_next(request)
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        r.headers["X-Frame-Options"] = "DENY"                  # never inside another site's frame (clickjacking)
        own = r.headers.get("Content-Security-Policy")          # a page's own policy (a simulator's sandbox) stays, next to the site's
        r.headers["Content-Security-Policy"] = "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'" + (
            f"; {own}" if own else "")
        return r

    def visitor(request: Request) -> tuple[str, bool]:
        if s.local:
            return "local preview", True
        email = who.email(request)
        return email, who.allowed(email)

    # The two paths Cloudflare Access must let through without a sign-in (a "Bypass" policy): Docker's health check, and the
    # home-screen icon iOS fetches on its own, without the page's cookies.
    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True}

    @app.get("/apple-touch-icon.png", include_in_schema=False)
    @app.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
    def touch_icon():
        return FileResponse(STATIC / "blockhead-192.png", headers={"Cache-Control": "max-age=86400"})

    # /help and what it plays are open as well (a third "Bypass" path): a new student who cannot sign in yet has to be able to read it
    # ---- the team roster: kept in Gear2429 (the team's one list of people); the portal shows it and passes edits on, saying who asks
    def member(request: Request) -> str:
        email, ok = visitor(request)
        if not ok or "@" not in email:
            raise HTTPException(403, "sign in with your club e-mail first")
        site = request.headers.get("sec-fetch-site")              # a change sent by another web site's page (a forged request)
        if request.method != "GET" and site and site not in ("same-origin", "none"):
            raise HTTPException(403, "this request came from another web site and was refused")
        return email

    def no_phones(body):
        """The roster carries no phone numbers (Gear wipes any old ones on start); this is the second lock: never shown, passed on or exported."""
        if isinstance(body, dict) and isinstance(body.get("people"), list):
            body = {**body, "people": [{k: v for k, v in p.items() if k != "phone"} for p in body["people"]]}
        return body

    def relay(status_body: tuple[int, dict]):
        status, body = status_body
        return JSONResponse(no_phones(body), status_code=status)

    @app.get("/roster", include_in_schema=False)
    def roster_page(request: Request):
        email, ok = visitor(request)
        if not ok:
            return index(request)                                 # the same "not signed in" answer as the home page
        return page("Team2429 roster", f"""<header><a class="home" href="/"><img src="/static/blockhead-64.png" alt="" width="36" height="36">
<span class="brand">Team<b>2429</b></span></a><a class="portal" href="/" title="Back to the portal: all the team sites">&larr; Team2429</a><span class="who"><b>{html.escape(names.name(email))}</b> · {html.escape(email)}<a class="out" href="/">All sites</a><a class="out" href="/help">Help</a></span></header>
<main><h1>Team roster</h1><div id="roster"><p class="dim">Loading&hellip;</p></div></main>
<script src="/static/roster.js"></script>""")

    @app.get("/api/roster")
    def roster_list(request: Request):
        return relay(names.call("GET", "/roster/people", member(request)))

    @app.post("/api/roster/edit")
    def roster_edit(request: Request, body: dict = Body(...)):
        return relay(names.call("POST", "/roster/edit", member(request), {k: v for k, v in body.items() if k != "phone"}))

    @app.post("/api/roster/add")
    def roster_add(request: Request, body: dict = Body(...)):
        return relay(names.call("POST", "/roster/add", member(request), {k: v for k, v in body.items() if k != "phone"}))

    # ---- the manuals shelf: items kept on the server's data volume (manuals.py), each with a title, one category, a note and any number of
    # files; anyone signed in may add and read, the person who added an item (or a mentor) may change it, add or remove its files or
    # delete it, and mentors export the whole shelf
    shelf = ManualShelf(s.data_dir / "manuals", s.manuals_max_mb * 1024 * 1024, int(s.min_free_gb * 1e9))
    shelf.all()                                                      # turns older one-file manuals into items now, not on the first visit
    mentors: dict[str, tuple[float, bool]] = {}

    def shelf_user(request: Request) -> str:
        return "local preview" if s.local else member(request)

    def is_mentor(email: str) -> bool:
        """A mentor (Gear2429's list) or an admin (ADMIN_EMAILS): may change or delete anyone's manual or simulator, and export."""
        if s.local or email in s.admins:
            return True
        at, ok = mentors.get(email, (0.0, False))
        if time.time() - at > 60:                                    # Gear decides who is a mentor; asked once a minute per person
            status, body = names.call("GET", "/roster/people", email)
            ok = status == 200 and bool((body.get("me") or {}).get("mentor"))
            mentors[email] = (time.time(), ok)
        return ok

    def public_entry(m: dict, email: str, mentor: bool) -> dict:
        """A one-file shelf entry (a simulator) as a page shows it: who added it by name, never by e-mail."""
        return {"id": m["id"], "name": m["name"], "note": m.get("note", ""), "kind": m.get("kind", ""), "size": m.get("size", 0),
                "at": m.get("at", 0), "by_name": names.name(m["by"]) if "@" in m.get("by", "") else m.get("by", ""),
                "can_edit": mentor or m.get("by") == email}

    def public_manual(m: dict, email: str, mentor: bool) -> dict:
        """A manuals item as the page shows it: its details and its files, each with its own link; who added it by name only."""
        by = m.get("by", "")
        files = [{"fid": f["fid"], "name": f["name"], "kind": f.get("kind", ""), "size": f.get("size", 0), "at": f.get("at", 0),
                  "url": f"/manuals/file/{m['id']}/{f['fid']}"} for f in m["files"]]
        return {"id": m["id"], "title": m.get("title", ""), "category": m["category"] if m.get("category") in CATEGORIES else "Other",
                "note": m.get("note", ""), "at": m.get("at", 0), "by_name": names.name(by) if "@" in by else by,
                "size": sum(f["size"] for f in files), "files": files, "can_edit": mentor or by == email}

    @app.get("/manuals", include_in_schema=False)
    def manuals_page(request: Request):
        email, ok = visitor(request)
        if not ok:
            return index(request)
        return page("Team2429 manuals", f"""<header><a class="home" href="/"><img src="/static/blockhead-64.png" alt="" width="36" height="36">
<span class="brand">Team<b>2429</b></span></a><a class="portal" href="/" title="Back to the portal: all the team sites">&larr; Team2429</a><span class="who"><b>{html.escape(names.name(email))}</b> · {html.escape(email)}<a class="out" href="/">All sites</a><a class="out" href="/help">Help</a></span></header>
<main><h1>Manuals</h1><p class="lead">Manuals for our tools, parts and gear, kept in one place by category. An item can hold several files: the
manual, its video, its slides. Add the ones you find, with a note on what they are for.</p>
<div id="manuals"><p class="dim">Loading&hellip;</p></div></main>
<script src="/static/manuals.js"></script>""")

    @app.get("/api/manuals")
    def manuals_list(request: Request):
        email = shelf_user(request)
        mentor = is_mentor(email)
        shelf.sweep_tmp()
        return JSONResponse({"me": {"email": email, "mentor": mentor}, "max_mb": s.manuals_max_mb, "note_max": NOTE_MAX, "title_max": TITLE_MAX,
                             "types": sorted(TYPES), "categories": CATEGORIES,
                             "items": [public_manual(m, email, mentor) for m in shelf.all()]}, headers={"Cache-Control": "no-store"})

    async def receive(request: Request, box: Manuals, max_mb: int, looks_right, extra=None, note_needed: str = "",
                      duplicates_ok: bool = False, store=None) -> tuple[str, dict]:
        """An upload onto a shelf.  The file is the request's body (not a form: a big video is written to disk as it arrives, never held in
        memory); its name and note travel in the X-Filename and X-Note headers, percent-encoded.  looks_right(ext, first 64 KB) checks it
        is what its extension says; extra(path) gives more details to keep; note_needed: refuse it without a note, saying this;
        duplicates_ok: keep a second copy of the same bytes instead of refusing it; store(tmp, name, note, email, size, sha): put the
        finished upload on the shelf another way (the manuals' items), instead of box.add."""
        email = shelf_user(request)
        name = clean_name(request.headers.get("x-filename", ""))
        ext = ext_of(name)
        if not name or ext not in box.types:
            raise HTTPException(415, f"this shelf takes: {', '.join(sorted(box.types))}")
        note = clean_note(request.headers.get("x-note", ""))
        if note_needed and not note:
            raise HTTPException(400, note_needed)
        try:
            declared = int(request.headers.get("content-length") or 0)
        except ValueError:
            declared = 0
        if declared > box.max_bytes:
            raise HTTPException(413, f"bigger than {max_mb} MB")
        try:
            box.check_space(declared)
        except StorageFull as e:
            raise HTTPException(507, str(e))
        tmp = box.new_tmp()
        size, sha, head = 0, hashlib.sha256(), b""
        try:
            with open(tmp, "wb") as f:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > box.max_bytes:
                        raise HTTPException(413, f"bigger than {max_mb} MB")
                    if len(head) < 65536:
                        head += chunk[:65536 - len(head)]
                    sha.update(chunk)
                    f.write(chunk)
            if size == 0:
                raise HTTPException(400, "that file is empty")
            if not looks_right(ext, head):
                raise HTTPException(415, f"that is not really a .{ext} file")
            try:
                if store:
                    m = store(tmp, name, note, email, size, sha.hexdigest())
                else:
                    m = box.add(tmp, name, note, email, size, sha.hexdigest(), extra(tmp) if extra else None, allow_duplicate=duplicates_ok)
            except Duplicate as d:
                where = f" in \"{d.existing['title']}\"" if d.existing.get("title") else ""
                raise HTTPException(409, f"already here as \"{d.existing['name']}\"{where}")
        finally:
            tmp.unlink(missing_ok=True)
        return email, m

    def a_category(raw: str) -> str:
        """The category asked for: one of CATEGORIES, or "Other" when none is given."""
        cat = unquote(raw or "").strip() or "Other"
        if cat not in CATEGORIES:
            raise HTTPException(400, f"pick a category: {', '.join(CATEGORIES)}")
        return cat

    def looks_right(ext: str, head: bytes) -> bool:
        return signature_ok(ext, head[:16])

    @app.post("/api/manuals")
    async def manuals_add(request: Request):
        """A new item, made with its first file (the body).  Title, category and note travel in X-Title, X-Category and X-Note,
        percent-encoded; no title: the file's name."""
        title, cat = clean_title(request.headers.get("x-title", "")), a_category(request.headers.get("x-category", ""))
        email, m = await receive(request, shelf, s.manuals_max_mb, looks_right,
                                 store=lambda tmp, name, note, who, size, sha: shelf.new_item(tmp, name, who, size, sha, title, cat, note))
        return public_manual(m, email, is_mentor(email))

    def own_or_mentor(request: Request, mid: str) -> tuple[str, dict]:
        email = shelf_user(request)
        m = shelf.get(mid)
        if not m:
            raise HTTPException(404, "no such manual")
        if m.get("by") != email and not is_mentor(email):
            raise HTTPException(403, "only whoever added it, or a mentor, can change it")
        return email, m

    @app.post("/api/manuals/{mid}/files")
    async def manuals_add_file(request: Request, mid: str):
        """One more file for an item (the body, named in X-Filename)."""
        own_or_mentor(request, mid)
        email, m = await receive(request, shelf, s.manuals_max_mb, looks_right,
                                 store=lambda tmp, name, note, who, size, sha: shelf.add_file(mid, tmp, name, who, size, sha))
        if not m:
            raise HTTPException(404, "no such manual")
        return public_manual(m, email, is_mentor(email))

    @app.patch("/api/manuals/{mid}")
    def manuals_edit(request: Request, mid: str, body: dict = Body(...)):
        """Change an item's title, category or note (any of them)."""
        email, m = own_or_mentor(request, mid)
        changes = {}
        if "title" in body:
            changes["title"] = clean_title(str(body.get("title") or ""))
            if not changes["title"]:
                raise HTTPException(400, "an item needs a title")
        if "category" in body:
            changes["category"] = a_category(str(body.get("category") or ""))
        if "note" in body:
            changes["note"] = clean_note(str(body.get("note") or ""))
        return public_manual(shelf.update(mid, **changes), email, True)

    @app.delete("/api/manuals/{mid}")
    def manuals_delete(request: Request, mid: str):
        own_or_mentor(request, mid)
        shelf.delete(mid)
        return {"ok": True}

    @app.delete("/api/manuals/{mid}/files/{fid}")
    def manuals_delete_file(request: Request, mid: str, fid: str):
        """Take one file off an item; the item goes too when it was its last file."""
        email, m = own_or_mentor(request, mid)
        if not shelf.file_of(m, fid):
            raise HTTPException(404, "no such file")
        left = shelf.delete_file(mid, fid)
        return {"ok": True, "item": public_manual(left, email, True) if left else None}

    @app.get("/api/manuals/export.zip")
    def manuals_export(request: Request):
        email = shelf_user(request)
        if not is_mentor(email):
            raise HTTPException(403, "the export is for mentors")
        zp = shelf.export_zip()
        stamp = time.strftime("%Y-%m-%d")
        return FileResponse(zp, media_type="application/zip", filename=f"team2429_manuals_{stamp}.zip", headers={"Cache-Control": "no-store"},
                            background=BackgroundTask(zp.unlink, missing_ok=True))

    @app.get("/manuals/file/{mid}/{fid}", include_in_schema=False)
    def manuals_file(request: Request, mid: str, fid: str, download: int = 0):
        shelf_user(request)
        m = shelf.get(mid)
        f = shelf.file_of(m, fid) if m else None
        if not f or not shelf.path(m, f).is_file():
            raise HTTPException(404, "no such file")
        mime, inline, _ = TYPES.get(ext_of(f["name"]), ("application/octet-stream", False, ""))
        return FileResponse(shelf.path(m, f), media_type=mime, filename=f["name"], headers={"Cache-Control": "private, max-age=3600"},
                            content_disposition_type="inline" if inline and not download else "attachment")

    @app.get("/manuals/file/{mid}", include_in_schema=False)
    def manuals_file_old_link(request: Request, mid: str, download: int = 0):
        """A link from before items held several files: the item's first file."""
        shelf_user(request)
        m = shelf.get(mid)
        if not m or not m["files"]:
            raise HTTPException(404, "no such manual")
        return RedirectResponse(f"/manuals/file/{mid}/{m['files'][0]['fid']}" + ("?download=1" if download else ""), status_code=307)

    # ---- the Sim Playground (sims.py): simulators as standalone HTML pages, each with a note; the manuals shelf's rules, and each one
    # runs in a sandbox of its own (never as part of this site)
    sims = Manuals(s.data_dir / "sims", s.sims_max_mb * 1024 * 1024, int(s.min_free_gb * 1e9), types=SIM_TYPES)

    def public_sim(m: dict, email: str, mentor: bool, everything: list[dict] | None = None) -> dict:
        """A simulator as the page shows it.  same_as: the others with exactly the same file (copies, for a mentor to delete)."""
        title = lambda x: x.get("title") or x["name"].rsplit(".", 1)[0]  # noqa: E731
        same = [title(x) for x in (everything if everything is not None else sims.all())
                if x["id"] != m["id"] and x.get("sha256") and x.get("sha256") == m.get("sha256")]
        return {**public_entry(m, email, mentor), "title": title(m), "url": f"/sims/run/{m['id']}", "same_as": same}

    @app.get("/sims", include_in_schema=False)
    def sims_page(request: Request):
        email, ok = visitor(request)
        if not ok:
            return index(request)
        return page("Team2429 Sim Playground", f"""<header><a class="home" href="/"><img src="/static/blockhead-64.png" alt="" width="36" height="36">
<span class="brand">Team<b>2429</b></span></a><a class="portal" href="/" title="Back to the portal: all the team sites">&larr; Team2429</a><span class="who"><b>{html.escape(names.name(email))}</b> · {html.escape(email)}<a class="out" href="/">All sites</a><a class="out" href="/help">Help</a></span></header>
<main><h1>Sim Playground</h1><p class="lead">Simulators the team has built, each a single web page. Open one to try it in your browser, or add one
you made, with a short note on what it shows.</p>
<div id="sims"><p class="dim">Loading&hellip;</p></div></main>
<script src="/static/sims.js"></script>""")

    @app.get("/api/sims")
    def sims_list(request: Request):
        email = shelf_user(request)
        mentor = is_mentor(email)
        sims.sweep_tmp()
        everything = sims.all()
        return JSONResponse({"me": {"email": email, "mentor": mentor}, "max_mb": s.sims_max_mb, "note_max": NOTE_MAX,
                             "types": sorted(SIM_TYPES), "items": [public_sim(m, email, mentor, everything) for m in everything]},
                            headers={"Cache-Control": "no-store"})

    @app.post("/api/sims")
    async def sims_add(request: Request):
        email, m = await receive(request, sims, s.sims_max_mb, lambda ext, head: looks_like_html(head),
                                 extra=lambda p: {"title": title_of(p)}, note_needed=SIM_NOTE_NEEDED, duplicates_ok=True)
        return public_sim(m, email, is_mentor(email))

    def own_sim(request: Request, sid: str) -> tuple[str, dict]:
        email = shelf_user(request)
        m = sims.get(sid)
        if not m:
            raise HTTPException(404, "no such simulator")
        if m.get("by") != email and not is_mentor(email):
            raise HTTPException(403, "only whoever added it, or a mentor, can change it")
        return email, m

    @app.patch("/api/sims/{sid}")
    def sims_note(request: Request, sid: str, body: dict = Body(...)):
        email, _ = own_sim(request, sid)
        note = clean_note(str(body.get("note", "")))
        if not note:
            raise HTTPException(400, SIM_NOTE_NEEDED)
        return public_sim(sims.set_note(sid, note), email, True)

    @app.delete("/api/sims/{sid}")
    def sims_delete(request: Request, sid: str):
        own_sim(request, sid)
        sims.delete(sid)
        return {"ok": True}

    @app.get("/api/sims/export.zip")
    def sims_export(request: Request):
        email = shelf_user(request)
        if not is_mentor(email):
            raise HTTPException(403, "the export is for mentors")
        zp = sims.export_zip(SIMS_README)
        stamp = time.strftime("%Y-%m-%d")
        return FileResponse(zp, media_type="application/zip", filename=f"team2429_sims_{stamp}.zip", headers={"Cache-Control": "no-store"},
                            background=BackgroundTask(zp.unlink, missing_ok=True))

    @app.get("/sims/run/{sid}", include_in_schema=False)
    def sims_run(request: Request, sid: str, download: int = 0):
        """The simulator itself, in a sandbox of its own (sims.py): it runs, but it is not part of this site."""
        shelf_user(request)
        m = sims.get(sid)
        if not m:
            raise HTTPException(404, "no such simulator")
        if download:
            return FileResponse(sims.path(m), media_type="application/octet-stream", filename=m["name"],
                                headers={"Cache-Control": "no-store"}, content_disposition_type="attachment")
        return FileResponse(sims.path(m), media_type="text/html; charset=utf-8",
                            headers={"Content-Security-Policy": SANDBOX, "Cache-Control": "private, max-age=600"})

    @app.get("/api/backup.json")
    def backup(request: Request):
        """What this site shows, for a mentor to keep: the tiles and the roster.  The portal stores nothing itself: the roster is
        Gear2429's list of people, and Gear's own export (Settings → Export everything) is the copy to restore it from."""
        status, body = names.call("GET", "/roster/people", member(request))
        if status != 200:
            return relay((status, body))
        if not (body.get("me") or {}).get("mentor"):
            raise HTTPException(403, "the backup is for mentors")
        stamp = time.strftime("%Y-%m-%d")
        out = {"app": "Team2429 portal", "exported": stamp,
               "about": "The portal keeps no database.  'links' are its tiles (portal_web/links.json, or the copy mounted over it): to "
                        "rebuild the portal, put them back in that file.  'roster' is the team's list of people as the roster page "
                        "shows it; it lives in Gear2429 (skills.db), so restore it from Gear's 'Export everything' zip, not from here.  "
                        "The sign-in settings are in .env on the server: keep a copy of that file as well.",
               "links": load_links(s), "roster": no_phones(body).get("people") or []}
        return JSONResponse(out, headers={"Content-Disposition": f'attachment; filename="team2429_portal_backup_{stamp}.json"',
                                          "Cache-Control": "no-store"})

    @app.get("/api/backup/everything.zip")
    def download_everything(request: Request):
        """Download everything (mentors): every site's data and code in one zip, with README.md and CLAUDE.md (everything.py).
        Sent while it is made; the other sites' parts are fetched over the private network with BACKUP_KEY."""
        email = shelf_user(request)
        if not is_mentor(email):
            raise HTTPException(403, "the download is for mentors")
        parts = everything.entries(links=load_links(s), shelves={"manuals": shelf, "sims": sims}, portal_root=HERE.parent,
                                   source_files=source_files, key=s.backup_key, urls=s.backup_urls, tmp=s.data_dir / "tmp",
                                   who=names.name(email) if "@" in email else email, fetcher=backup_fetch or everything.fetch)
        stamp = time.strftime("%Y-%m-%d")
        return StreamingResponse(stream_zip(parts), media_type="application/zip",
                                 headers={"Content-Disposition": f'attachment; filename="team2429_everything_{stamp}.zip"',
                                          "Cache-Control": "no-store"})

    @app.get("/help", include_in_schema=False)
    def help_(request: Request):
        return page("Team2429 help", help_page(s.domain, visitor(request)[1]))

    @app.get("/help/{name}", include_in_schema=False)
    def help_file(name: str):
        if name not in HELP_FILES or not (STATIC / HELP_FILES[name][0]).is_file():
            return JSONResponse({"detail": "not found"}, status_code=404)
        f, mime = HELP_FILES[name]                       # FileResponse answers Range requests: an iPhone needs them to play video
        return FileResponse(STATIC / f, media_type=mime, headers={"Cache-Control": "public, max-age=3600"})

    @app.get("/static/{name}", include_in_schema=False)
    def static_files(name: str):
        p = (STATIC / name).resolve()
        if p.parent != STATIC.resolve() or not p.is_file():
            return JSONResponse({"detail": "not found"}, status_code=404)
        return FileResponse(p, headers={"Cache-Control": "no-cache"})

    @app.get("/api/me")
    def me(request: Request):
        email, ok = visitor(request)
        return JSONResponse({"email": email if ok else "", "name": names.name(email) if ok and "@" in email else "", "allowed": ok},
                            status_code=200 if ok else 403)

    @app.get("/", include_in_schema=False)
    def index(request: Request):
        email, ok = visitor(request)
        if not ok:
            msg = "This page has to be opened through <b>team.frc2429.org</b>, which asks for your club e-mail. "
            return page("Team2429", f"""<main class="narrow"><section class="card"><h1>Not signed in</h1><p>{msg}</p>
<p><a class="btn" href="/cdn-cgi/access/logout">Sign in with another address</a> &nbsp; <a href="/help">How to sign in</a></p></section></main>""", 403)
        def tiles_of(items):
            return "".join(f"""<a class="tile" href="{html.escape(x['url'])}" style="--c:{html.escape(x.get('color', '#4c8dff'))}">
<span class="bar"></span><span class="name">{html.escape(x['name'])}</span>
<span class="desc">{html.escape(x.get('desc', ''))}</span></a>""" for x in items)
        tiles = f'{tiles_of(load_links(s))}</div><div class="grid team">{tiles_of(BUILTIN_TILES)}'    # the team's pages: a row under the sites
        out = "" if s.local else '<a class="out" href="/cdn-cgi/access/logout">Sign out</a>'
        mentor_bar = ("""<p class="hint backup">Mentors: <a class="btn" href="/api/backup/everything.zip" download>Download everything</a>
One zip of every site's data and code, with a README and a CLAUDE.md, for safe keeping or for rebuilding the sites. A big one
takes a few minutes. Keep it private.</p>""" if is_mentor(email) else "")
        return page("Team2429", f"""<header><img src="/static/blockhead-64.png" alt="" width="36" height="36">
<span class="brand">Team<b>2429</b></span><span class="tag">main portal</span><span class="who">{f'<b>{html.escape(names.name(email))}</b> · ' if "@" in email else ""}{html.escape(email)}<a class="out" href="/help">Help</a>{out}</span></header>
<main><p class="lead">The team's main portal: every team site starts here, with one sign-in.</p><div class="grid">{tiles}</div>
<p class="hint">New here? <a href="/help">Watch the short video</a>: how to sign in, and what each site is for.</p>{mentor_bar}</main>""")

    return app

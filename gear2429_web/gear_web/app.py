"""
Gear2429: the team's parts-and-tools inventory, wish list, order tracker and invoice archive, for the shop and the competition pit.
One FastAPI app serving a static single-page site (static/) and a JSON API.

    uvicorn gear_web.app:create_app --factory --host 0.0.0.0 --port 8020

The codes travel in the X-Gear-Code header, the person's name in X-Gear-Who (URL-encoded): every stock change, wish and order step is
logged with it.  A bin's QR label holds a short link with the bin's permanent id (/x/k7m2q9ra), so relabelling, re-coding or moving a
bin never breaks a printed label, and any phone camera opens it.
"""
from __future__ import annotations

import csv
import hashlib
import json
import zipfile
import hmac
import io
import mimetypes
import sqlite3
import threading
import time
import urllib.parse
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response

from . import export_notes, extract, make, pit, qr, skills
from .backup import key_ok, source_files
from .cf_access import Access, cross_site
from .config import Settings
from .store import CODE_RE, DOC_KINDS, LEVELS, ORDER_FLOW, REASONS, TRIP_FLOW, UID_RE, Conflict, NotFound, Store

STATIC = Path(__file__).resolve().parents[1] / "static"
DOCS = Path(__file__).resolve().parents[1] / "docs"
# What the Help page plays and links to: short public names for the files in docs/ (nothing else in that folder is served)
GUIDES = {"tutorial.mp4": ("Gear2429_Student_Tutorial.mp4", "video/mp4"), "tutorial.vtt": ("Gear2429_Student_Tutorial.vtt", "text/vtt"),
          "student-guide.pdf": ("Gear2429_Student_Guide.pdf", "application/pdf"),
          "mentor-guide.pdf": ("Gear2429_Mentor_Guide.pdf", "application/pdf"),
          # Skill2429's Help page
          "skill-tutorial.mp4": ("Skill2429_Student_Tutorial.mp4", "video/mp4"), "skill-tutorial.vtt": ("Skill2429_Student_Tutorial.vtt", "text/vtt"),
          "skill-student-guide.pdf": ("Skill2429_Student_Guide.pdf", "application/pdf"),
          "skill-mentor-guide.pdf": ("Skill2429_Mentor_Guide.pdf", "application/pdf"),
          "make-tutorial.mp4": ("Make2429_Tutorial.mp4", "video/mp4"), "make-tutorial.vtt": ("Make2429_Tutorial.vtt", "text/vtt")}
ADMIN_STATUSES = {"approved", "ordered"}              # spending money: the mentor's call
DOC_TYPES = {"application/pdf", "image/jpeg", "image/png", "image/heic", "image/heif", "image/webp", "text/plain", "text/csv"}


def _int(v, name: str, lo: int | None = None) -> int:
    try:
        x = int(v)
    except (TypeError, ValueError):
        raise HTTPException(400, f"{name} must be a whole number")
    if lo is not None and x < lo:
        raise HTTPException(400, f"{name} must be at least {lo}")
    return x


def _opt_int(v, name: str) -> int | None:
    return None if v in (None, "", 0, "0") else _int(v, name)


def _money(v, name: str) -> float:
    try:
        x = round(float(v or 0), 2)
    except (TypeError, ValueError):
        raise HTTPException(400, f"{name} must be a number")
    if x < 0 or x != x:
        raise HTTPException(400, f"{name} cannot be negative")
    return x


def _text(v, limit: int = 200) -> str:
    return str(v or "").strip()[:limit]


def _date(v, name: str) -> str:
    d = _text(v, 10)
    if d:
        try:
            time.strptime(d, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(400, f"{name}: a date like 2026-01-31")
    return d


def _code(v, what: str) -> str:
    c = _text(v, 16).upper()
    if c and not CODE_RE.match(c):
        raise HTTPException(400, f"{what} code: letters, digits, - _ . only (like B-012)")
    return c


def _choice(v, options, name: str, default: str) -> str:
    x = _text(v, 20) or default
    if x not in options:
        raise HTTPException(400, f"{name} must be one of {', '.join(options)}")
    return x


ITEM_FIELDS = {"name": lambda v: _text(v), "sku": lambda v: _text(v, 80), "vendor": lambda v: _text(v, 60), "url": lambda v: _text(v, 400),
               "unit": lambda v: _text(v, 12) or "ea", "unit_cost": lambda v: _money(v, "unit cost"),
               "reorder_at": lambda v: _int(v or 0, "reorder at", 0), "pit_min": lambda v: _int(v or 0, "pit minimum", 0),
               "notes": lambda v: _text(v, 1000), "category_id": lambda v: _opt_int(v, "category"),
               "kind": lambda v: _choice(v, ("part", "tool"), "kind", "part"), "track": lambda v: _choice(v, ("count", "level"), "tracking", "count"),
               "family": lambda v: _text(v, 80), "part": lambda v: _text(v, 20), "profile": lambda v: _text(v, 30),
               "teeth": lambda v: _opt_int(v, "teeth"), "width": lambda v: _text(v, 20), "bore": lambda v: _text(v, 40),
               "material": lambda v: _text(v, 30)}
WISH_FIELDS = {"description": lambda v: _text(v), "purpose": lambda v: _text(v, 300), "needed_by": lambda v: _text(v, 60),
               "sku": lambda v: _text(v, 80), "vendor": lambda v: _text(v, 60), "url": lambda v: _text(v, 400),
               "qty": lambda v: _int(v or 1, "quantity", 1), "unit_price": lambda v: _money(v, "price"),
               "lead_days": lambda v: _int(v or 0, "lead time", 0), "need_date": lambda v: _date(v, "need date"),
               "priority": lambda v: _choice(v, ("high", "normal", "low"), "priority", "normal"), "notes": lambda v: _text(v, 1000),
               "item_id": lambda v: _opt_int(v, "item")}


def create_app(settings: Settings | None = None, verifier=None, pit_fetch=None) -> FastAPI:
    s = settings or Settings.from_env()
    s.check()
    access = Access(s.cf_team_domain, s.cf_aud, s.admin_emails, verifier)
    store = Store(s.data_dir, s.seed_catalog)
    secret = s.link_secret()
    app = FastAPI(title="Gear2429", docs_url=None, redoc_url=None)
    misses: dict = {}

    # ------------------------------------------------------------------ who may do what
    def client_ip(request: Request) -> str:
        return request.headers.get("Cf-Connecting-IP") or (request.client.host if request.client else "?")

    def email_of(request: Request) -> str:
        return access.email(request.headers, request.cookies) if s.sso else ""

    def level_of(request: Request) -> str:
        """'admin', 'team' or '' (nothing).  With Cloudflare sign-in (s.sso) the signed-in e-mail decides and codes are ignored.
        Otherwise the shared codes, with wrong ones throttled: 10 in 10 minutes from one address and it is refused."""
        if s.sso:
            return access.level(email_of(request))
        code = request.headers.get("X-Gear-Code", "")
        ip, now = client_ip(request), time.time()
        recent = [t for t in misses.get(ip, []) if now - t < 600]
        if len(recent) >= 10:
            raise HTTPException(429, "too many wrong codes; wait 10 minutes")
        if s.allow_no_auth or (s.admin_code and hmac.compare_digest(code, s.admin_code)):
            return "admin"
        if not s.team_code or (code and hmac.compare_digest(code, s.team_code)):
            return "team"
        if code:
            misses[ip] = recent + [now]
        return ""

    def need(request: Request, level: str = "team") -> None:
        have = level_of(request)
        if level == "admin" and have != "admin":
            raise HTTPException(403, "this needs an admin (a mentor on the admin list)" if s.sso
                                else "this needs the admin code (the mentor who approves spending)")
        if not have:
            raise HTTPException(403, "sign in with your club e-mail first" if s.sso else "this needs the team code (Settings)")

    def who(request: Request) -> str:
        """The name on every change.  Signed in by e-mail: the team's list (Skill2429's people, one name per e-mail, set once by the
        student or by a mentor), never a name typed on a phone.  Without a sign-in (a laptop, Tailscale): the name typed in Settings."""
        email = email_of(request)
        if email:
            return skill_store.name_of(email, level_of(request) == "admin")
        name = urllib.parse.unquote(request.headers.get("X-Gear-Who", "")).strip()[:40]
        if not name:
            raise HTTPException(400, "type your name in Settings first: every change says who made it")
        return name

    def bin_id(key) -> int:
        try:
            return store.bin_row(_text(key, 16).upper())["id"]
        except NotFound:
            raise HTTPException(404, f"no bin {key}")

    def doc_token(did: int) -> str:
        return hmac.new(secret, f"doc:{did}".encode(), hashlib.sha256).hexdigest()[:20]

    def with_links(docs: list[dict]) -> list[dict]:
        for d in docs:
            d["link"] = f"/f/{d['id']}/{doc_token(d['id'])}/{urllib.parse.quote(d['filename'])}"
        return docs

    # ------------------------------------------------------------------ pages
    @app.middleware("http")
    async def headers(request: Request, call_next):
        p = request.url.path
        if cross_site(request.method, request.headers):
            return JSONResponse({"detail": "this request came from another web site and was refused"}, status_code=403)
        if p.startswith("/api/") and p not in ("/api/config", "/api/check") and not (p == "/api/export/all.zip" and key_ok(request.headers, s.backup_key)):
            try:
                need(request, "team")
            except HTTPException as e:
                return JSONResponse({"detail": e.detail}, status_code=e.status_code)
        r = await call_next(request)
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        r.headers["X-Frame-Options"] = "DENY"                  # never inside another site's frame (clickjacking)
        r.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        if p.startswith("/api/"):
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

    # Cloudflare keeps .js/.css for hours unless told otherwise: the page asks for app.js?v=<hash>, and nothing is kept unchecked.
    fresh = {"Cache-Control": "no-cache"}

    @app.get("/", include_in_schema=False)
    def index():
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for name in ("app.js", "app.css", "jsQR.js"):
            v = hashlib.sha1((STATIC / name).read_bytes()).hexdigest()[:10]
            html = html.replace(f"/static/{name}\"", f"/static/{name}?v={v}\"")
        return Response(html, media_type="text/html", headers=fresh)

    @app.get("/skills", include_in_schema=False)
    def skills_page():
        """Skill2429 (gear_web/skills.py): its own page and database, on this app's address and sign-in."""
        html = (STATIC / "skills.html").read_text(encoding="utf-8")
        for name in ("skills.js", "skills.css", "app.css"):
            v = hashlib.sha1((STATIC / name).read_bytes()).hexdigest()[:10]
            html = html.replace(f"/static/{name}\"", f"/static/{name}?v={v}\"")
        return Response(html, media_type="text/html", headers=fresh)

    @app.get("/skill", include_in_schema=False)
    def skill_typo(request: Request):
        """A link typed without the s (a student met a 404 there).  Only a safety net: every page and document links to /skills."""
        return RedirectResponse("/skills" + (f"?{request.url.query}" if request.url.query else ""))

    skill_store = skills.register(app, s, level_of, email_of)

    @app.get("/pit", include_in_schema=False)
    def pit_page():
        """Pit2429 (gear_web/pit.py): the pit's batteries, checklists and match monitor, on this app's address and sign-in."""
        html = (STATIC / "pit.html").read_text(encoding="utf-8")
        for name in ("pit.js", "pit.css", "app.css"):
            v = hashlib.sha1((STATIC / name).read_bytes()).hexdigest()[:10]
            html = html.replace(f"/static/{name}\"", f"/static/{name}?v={v}\"")
        return Response(html, media_type="text/html", headers=fresh)

    @app.get("/bat/{bid}", include_in_schema=False)
    def short_battery(bid: str):
        """A battery's QR label: a phone camera opens that battery in Pit2429."""
        return RedirectResponse(f"/pit#battery/{urllib.parse.quote(bid)}")

    pit_store = pit.register(app, s, level_of, who, pit_fetch)

    @app.get("/make", include_in_schema=False)
    def make_page():
        """Make2429 (gear_web/make.py): our own parts with part numbers and revisions, and the requests to the shop."""
        html = (STATIC / "make.html").read_text(encoding="utf-8")
        for name in ("make.js", "make.css", "app.css"):
            v = hashlib.sha1((STATIC / name).read_bytes()).hexdigest()[:10]
            html = html.replace(f"/static/{name}\"", f"/static/{name}?v={v}\"")
        return Response(html, media_type="text/html", headers=fresh)

    make_store = make.register(app, s, level_of, who)

    @app.get("/sw.js", include_in_schema=False)
    def sw():
        return FileResponse(STATIC / "sw.js", media_type="text/javascript", headers={"Service-Worker-Allowed": "/", **fresh})

    @app.get("/static/{name}", include_in_schema=False)
    def static(name: str):
        f = (STATIC / name).resolve()
        if f.parent != STATIC or not f.is_file():
            raise HTTPException(404)
        return FileResponse(f, headers=fresh)

    @app.get("/guide/{name}", include_in_schema=False)
    def guide(name: str):
        """The Help page's tutorial video, its captions and the PDF guides.  FileResponse answers Range requests, which an iPhone
        needs to play (and seek in) a video."""
        if name not in GUIDES or not (DOCS / GUIDES[name][0]).is_file():
            raise HTTPException(404)
        f, mime = GUIDES[name]
        return FileResponse(DOCS / f, media_type=mime, headers={"Cache-Control": "public, max-age=3600"},
                            content_disposition_type="inline", filename=f)

    # the links in the QR labels: a phone camera opens that bin / crate / item
    @app.get("/x/{uid}", include_in_schema=False)
    def short_uid(uid: str):
        try:
            return RedirectResponse(f"/#bin/{store.bin_row(uid.lower())['code']}")
        except NotFound:
            return RedirectResponse("/#gone/" + urllib.parse.quote(uid))

    @app.get("/b/{code}", include_in_schema=False)
    def short_bin(code: str):
        return RedirectResponse(f"/#bin/{urllib.parse.quote(code.upper())}")

    @app.get("/c/{code}", include_in_schema=False)
    def short_crate(code: str):
        return RedirectResponse(f"/#crate/{urllib.parse.quote(code.upper())}")

    @app.get("/i/{iid}", include_in_schema=False)
    def short_item(iid: int):
        return RedirectResponse(f"/#item/{iid}")

    @app.get("/qr/{kind}/{key}.svg", include_in_schema=False)
    def qr_svg(kind: str, key: str, request: Request):
        """A label's QR code: only a short link, so it can be public (it holds no stock data).  Bins by their permanent uid."""
        base = s.public_url or str(request.base_url).rstrip("/")
        if kind == "bin" and UID_RE.match(key):
            url = f"{base}/x/{key}"
        elif kind == "crate" and CODE_RE.match(key):
            url = f"{base}/c/{key.upper()}"
        elif kind == "item" and key.isdigit():
            url = f"{base}/i/{key}"
        elif kind == "battery" and pit.BATTERY_RE.match(key):
            url = f"{base}/bat/{urllib.parse.quote(key)}"
        else:
            raise HTTPException(404)
        return Response(qr.svg(url), media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/f/{did}/{token}/{name}", include_in_schema=False)
    def doc_file(did: int, token: str, name: str):
        """A stored invoice / receipt: the link carries a signature instead of the code, so it opens in a new tab on a phone."""
        if not hmac.compare_digest(token, doc_token(did)):
            raise HTTPException(404)
        d = store.document(did)
        f = store.docs_dir / d["stored"]
        if not f.is_file():
            raise HTTPException(404, "the file is missing on the server")
        return FileResponse(f, media_type=d["mime"] or "application/octet-stream", filename=d["filename"],
                            content_disposition_type="inline", headers={"Cache-Control": "private, no-cache"})   # replaced when redacted

    # ------------------------------------------------------------------ config, check, front page
    # which page version is being served: an open page compares it with its own and offers a reload after an update
    build = hashlib.sha1(b"".join((STATIC / n).read_bytes() for n in ("index.html", "app.js", "app.css"))).hexdigest()[:10]

    @app.get("/api/config")
    def config():
        return {"build": build, "team": s.team, "team_code": bool(s.team_code) and not s.allow_no_auth and not s.sso, "sso": s.sso, "reasons": REASONS, "order_flow": ORDER_FLOW,
                "trip_flow": TRIP_FLOW, "public_url": s.public_url, "levels": LEVELS, "doc_kinds": DOC_KINDS, "max_upload_mb": s.max_upload_mb}

    @app.post("/api/check")
    def check(request: Request, level: str = "team"):
        need(request, "admin" if level == "admin" else "team")
        email = email_of(request)
        name = skill_store.name_of(email, level_of(request) == "admin") if email else ""
        return {"ok": True, "level": level_of(request), "email": email, "name": name,
                "auto": bool(email) and not skill_store.person(email)["first"]}    # no name set yet: you may type your own, once

    @app.get("/api/summary")
    def summary():
        return store.summary()

    # ------------------------------------------------------------------ categories
    @app.get("/api/categories")
    def categories():
        return store.categories()

    @app.post("/api/categories")
    def add_category(request: Request, body: dict = Body(...)):
        who(request)
        name = _text(body.get("name"), 60)
        if not name:
            raise HTTPException(400, "a category needs a name")
        need(request, "admin")
        return {"id": store.add_category(name, _text(body.get("color"), 9), _text(body.get("kind"), 4) if body.get("kind") in ("part", "tool") else "",
                                         body.get("track") if body.get("track") in ("count", "level") else "", _opt_int(body.get("parent_id"), "parent"))}

    @app.patch("/api/categories/{cid}")
    def edit_category(cid: int, request: Request, body: dict = Body(...)):
        need(request, "admin")
        kw = {k: _text(v, 60) for k, v in body.items() if k in ("name", "color")}
        if "sort" in body:
            kw["sort"] = _int(body["sort"], "sort")
        if "kind" in body:
            kw["kind"] = _choice(body["kind"], ("part", "tool"), "kind", "part")
        if "track" in body:
            kw["track"] = _choice(body["track"], ("count", "level"), "tracking", "count")
        if "parent_id" in body:
            kw["parent_id"] = _opt_int(body["parent_id"], "parent")
        store.update_category(cid, **kw)
        return {"ok": True}

    @app.delete("/api/categories/{cid}")
    def delete_category(cid: int, request: Request):
        need(request, "admin")
        store.delete_category(cid)
        return {"ok": True}

    # ------------------------------------------------------------------ items (parts and tools)
    @app.get("/api/items")
    def items(q: str = "", category: int | None = None, low: bool = False, archived: bool = False, kind: str = "", stocked: bool = False,
              profile: str = "", bore: str = "", part: str = "", vendor: str = "", teeth_min: int | None = None, teeth_max: int | None = None,
              limit: int | None = None):
        """category includes everything below it; stocked = only what we have (or have on order); the rest filter the part fields.
        With limit: {items: the first `limit`, total: how many match} (the vendor catalogs hold thousands of parts)."""
        args = (q, category, low, archived, kind if kind in ("part", "tool") else "", stocked,
                {"profile": profile, "bore": bore, "part": part, "vendor": vendor, "teeth_min": teeth_min, "teeth_max": teeth_max})
        if limit is None:
            return store.items(*args)
        return store.items(*args, limit=max(1, min(int(limit), 5000)), with_total=True)

    @app.get("/api/facets")
    def facets(category: int | None = None):
        return store.facets(category)

    @app.post("/api/catalog/load")
    def load_catalog(request: Request):
        """Add the bundled catalogs' parts that are missing (WCP + REV, ThriftyBot + AndyMark, every vendor product): e.g. after deleting some."""
        need(request, "admin")
        return store.load_catalogs()

    @app.post("/api/items")
    def add_item(request: Request, body: dict = Body(...)):
        """A new catalog entry; with `bin` and `qty` its first stock goes straight in.  Refused (409) when the same part number or a
        similar name is already there, unless `confirm` (a different size that only reads the same)."""
        w = who(request)
        name = _text(body.get("name"))
        if not name:
            raise HTTPException(400, "it needs a name")
        fields = {k: f(body[k]) for k, f in ITEM_FIELDS.items() if k in body and k != "name" and body[k] not in (None, "")}
        if not body.get("confirm"):
            sim = store.find_similar(name, fields.get("sku", ""))
            if sim["items"]:
                raise Conflict(f"already in the catalog: {', '.join(x['name'] for x in sim['items'][:3])}. Use that one, or confirm", sim)
        iid = store.add_item(name, **fields)
        qty = _int(body.get("qty") or 0, "quantity", 0)
        if body.get("bin") and (qty or store.item(iid)["track"] == "level"):
            store.adjust(w, iid, bin_id(body["bin"]), set_to=2 if store.item(iid)["track"] == "level" else qty, reason="add", note="new")
        return {"id": iid}

    @app.get("/api/items/{iid}")
    def item(iid: int):
        return store.item(iid)

    @app.patch("/api/items/{iid}")
    def edit_item(iid: int, request: Request, body: dict = Body(...)):
        who(request)
        fields = {k: f(body[k]) for k, f in ITEM_FIELDS.items() if k in body}
        if "name" in fields and not fields["name"]:
            raise HTTPException(400, "it needs a name")
        if "archived" in body:
            need(request, "admin")
            fields["archived"] = bool(body["archived"])
        store.update_item(iid, **fields)
        return store.item(iid)

    @app.delete("/api/items/{iid}")
    def delete_item(iid: int, request: Request):
        need(request, "admin")
        store.delete_item(iid)
        return {"ok": True}

    @app.get("/api/similar")
    def similar(name: str = "", sku: str = "", item_id: int | None = None, wish_id: int | None = None):
        """The duplicate check shown while someone types a wish, a request or a new item."""
        return store.find_similar(name, sku, item_id, wish_id)

    # ------------------------------------------------------------------ bins and crates
    @app.get("/api/bins")
    def bins(crate: str = "", category: int | None = None):
        cid = store.crate(crate.upper())["id"] if crate else None
        return store.bins(cid, category)

    @app.post("/api/bins")
    def add_bin(request: Request, body: dict = Body(...)):
        who(request)
        crate = _code(body.get("crate"), "crate")
        code = store.add_bin(_code(body.get("code"), "bin"), _text(body.get("name"), 80), _opt_int(body.get("category_id"), "category"),
                             store.crate(crate)["id"] if crate else None, _text(body.get("spot"), 60), bool(body.get("travels")),
                             _text(body.get("notes"), 500))
        return {"code": code, "uid": store.bin_row(code)["uid"]}

    @app.get("/api/bins/{key}")
    def get_bin(key: str):
        b = store.bin(key)
        b["moves"] = store.moves(bin_id=b["id"], limit=30)
        return b

    @app.patch("/api/bins/{key}")
    def edit_bin(key: str, request: Request, body: dict = Body(...)):
        who(request)
        b = store.bin_row(key.upper())
        kw = {}
        for k in ("name", "spot", "notes"):
            if k in body:
                kw[k] = _text(body[k], 500)
        if "code" in body:
            kw["code"] = _code(body["code"], "bin") or b["code"]
        if "category_id" in body:
            kw["category_id"] = _opt_int(body["category_id"], "category")
        if "travels" in body:
            kw["travels"] = bool(body["travels"])
        if "crate" in body:
            c = _code(body["crate"], "crate")
            kw["crate_id"] = store.crate(c)["id"] if c else None
        store.update_bin(b["id"], **kw)
        return store.bin(b["uid"])

    @app.delete("/api/bins/{key}")
    def delete_bin(key: str, request: Request):
        need(request, "admin")
        store.delete_bin(store.bin_row(key.upper())["id"])
        return {"ok": True}

    @app.post("/api/bins/{key}/merge")
    def merge_bin(key: str, request: Request, body: dict = Body(...)):
        """Everything in this bin moves into `into`, and this bin is deleted."""
        w = who(request)
        need(request, "admin")
        into = bin_id(body.get("into"))
        store.merge_bins(w, bin_id(key), into)
        return store.bin(store._one("SELECT uid FROM bins WHERE id=?", (into,))["uid"])

    @app.post("/api/bins/{key}/fill")
    def fill_bin(key: str, request: Request, body: dict = Body(...)):
        """{items: [{item_id, qty}]}: what is in the bin, typed in from the catalog list of the bin's type (first stocking of a bin).
        Each count replaces what the bin held of that part."""
        w = who(request)
        bid = bin_id(key)
        n = 0
        for f in body.get("items") or []:
            store.adjust(w, _int(f.get("item_id"), "item"), bid, set_to=_int(f.get("qty") or 0, "quantity", 0), reason="count", note="filled in")
            n += 1
        return {"set": n}

    @app.get("/api/sku")
    def sku_lookup(code: str = ""):
        """What a typed part number means: {item} when exactly one part matches, else {choices} (several) or neither (none)."""
        exact, close = store.find_sku(code)
        return {"item": exact[0]} if len(exact) == 1 else {"item": None, "choices": exact or close}

    @app.post("/api/bins/{key}/add")
    def add_to_bin(key: str, request: Request, body: dict = Body(...)):
        """{sku or item_id, qty}: put this many of a part into the bin, by its part number (WCP-1754, 1754, 21-3024…).  The quick way to
        stock a bin: type a part number and a quantity, save, next."""
        w = who(request)
        bid = bin_id(key)
        if body.get("item_id"):
            it = store.item(_int(body["item_id"], "item"))
        else:
            exact, close = store.find_sku(_text(body.get("sku"), 60))
            if len(exact) == 1:
                it = exact[0]
            elif exact or close:
                raise Conflict(f"no part is exactly {body.get('sku')}: pick one", {"choices": exact or close})
            else:
                raise HTTPException(404, f"no part numbered {body.get('sku') or '?'} in the catalog")
        qty = _int(body.get("qty") or 1, "quantity", 1)
        if it["track"] == "level":
            new = store.adjust(w, it["id"], bid, set_to=2, reason="add")
        else:
            new = store.adjust(w, it["id"], bid, delta=qty, reason="add")
        return {"item": {"id": it["id"], "name": it["name"], "sku": it["sku"], "vendor": it["vendor"], "track": it["track"]}, "added": qty,
                "in_bin": new}

    @app.get("/api/inventory")
    def inventory():
        return store.inventory()

    @app.get("/api/export/inventory.csv")
    def export_inventory():
        buf = io.StringIO()
        wr = csv.writer(buf)
        wr.writerow(["bin", "bin_name", "spot", "part_number", "vendor", "name", "category", "qty", "unit_cost", "value"])
        for r in store.inventory():
            lvl = r["track"] == "level"
            wr.writerow([r["bin"], r["bin_name"], r["spot"], r["sku"], r["vendor"], r["name"], r["category"] or "",
                         LEVELS.get(min(2, r["qty"]), "") if lvl else r["qty"], r["unit_cost"] or "",
                         "" if lvl or not r["unit_cost"] else round(r["qty"] * r["unit_cost"], 2)])
        return Response("﻿" + buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="gear2429_inventory_{time.strftime("%Y-%m-%d")}.csv"'})

    @app.post("/api/bins/{key}/check")
    def check_bin(key: str, request: Request, body: dict = Body(...)):
        """An inventory check: {found: [{item_id, qty}], note}.  What differs from the records is corrected and logged."""
        w = who(request)
        found = [{"item_id": _int(f.get("item_id"), "item"), "qty": _int(f.get("qty") or 0, "quantity", 0)} for f in body.get("found") or []]
        return store.check_bin(w, bin_id(key), found, _text(body.get("note"), 500))

    @app.get("/api/checks")
    def checks():
        return store.check_status()

    @app.put("/api/checks")
    def set_check_days(request: Request, body: dict = Body(...)):
        need(request, "admin")
        store.set_meta("check_days", _int(body.get("days"), "days", 1))
        return store.check_status()

    @app.post("/api/labels/printed")
    def labels_printed(request: Request, body: dict = Body(...)):
        need(request)
        store.labels_printed([bin_id(k) for k in body.get("bins") or []])
        return {"ok": True}

    @app.get("/api/next-code")
    def next_code(kind: str = "bin"):
        return {"code": store.next_code("bins", "B") if kind == "bin" else store.next_code("crates", "C")}

    @app.get("/api/crates")
    def crates():
        return store.crates()

    @app.post("/api/crates")
    def add_crate(request: Request, body: dict = Body(...)):
        who(request)
        code = _code(body.get("code"), "crate") or store.next_code("crates", "C")
        store.add_crate(code, _text(body.get("name"), 80), _text(body.get("notes"), 500))
        return {"code": code}

    @app.get("/api/crates/{code}")
    def crate(code: str):
        return store.crate(code.upper())

    @app.patch("/api/crates/{code}")
    def edit_crate(code: str, request: Request, body: dict = Body(...)):
        who(request)
        c = store.crate(code.upper())
        kw = {k: _text(body[k], 500) for k in ("name", "notes") if k in body}
        if "code" in body:
            kw["code"] = _code(body["code"], "crate") or c["code"]
        store.update_crate(c["id"], **kw)
        return store.crate(kw.get("code", c["code"]))

    @app.delete("/api/crates/{code}")
    def delete_crate(code: str, request: Request):
        need(request, "admin")
        store.delete_crate(store.crate(code.upper())["id"])
        return {"ok": True}

    # ------------------------------------------------------------------ stock
    @app.post("/api/stock")
    def adjust(request: Request, body: dict = Body(...)):
        """{item_id, bin, delta | set, reason, note}: take (-), return (+), count (set; a level is 2 plenty / 1 low / 0 out)."""
        w = who(request)
        reason = _text(body.get("reason"), 20) or "take"
        if reason not in REASONS:
            raise HTTPException(400, f"reason must be one of {', '.join(REASONS)}")
        set_to = body.get("set")
        qty = store.adjust(w, _int(body.get("item_id"), "item"), bin_id(body.get("bin")),
                           None if set_to is not None else _int(body.get("delta"), "change"),
                           _int(set_to, "count", 0) if set_to is not None else None, reason, _text(body.get("note"), 200))
        return {"qty": qty}

    @app.post("/api/stock/move")
    def move(request: Request, body: dict = Body(...)):
        """{from, to, items: [{item_id, qty}]} or a single {item_id, qty}: rearranging bins."""
        w = who(request)
        src, dst = bin_id(body.get("from")), bin_id(body.get("to"))
        moves = body.get("items") or [{"item_id": body.get("item_id"), "qty": body.get("qty")}]
        for m in moves:
            store.move(w, _int(m.get("item_id"), "item"), src, dst, _int(m.get("qty"), "quantity", 1))
        return {"ok": True, "moved": len(moves)}

    @app.get("/api/moves")
    def moves(item_id: int | None = None, bin: str = "", limit: int = 100):
        return store.moves(item_id, bin_id(bin) if bin else None, min(500, max(1, limit)))

    # ------------------------------------------------------------------ robots
    @app.get("/api/robots")
    def robots():
        return store.robots()

    @app.post("/api/robots")
    def add_robot(request: Request, body: dict = Body(...)):
        who(request)
        name = _text(body.get("name"), 60)
        if not name:
            raise HTTPException(400, "a robot needs a name")
        return {"id": store.add_robot(name, _text(body.get("season"), 20), _text(body.get("notes"), 500))}

    @app.get("/api/robots/{rid}")
    def robot(rid: int):
        return store.robot(rid)

    @app.patch("/api/robots/{rid}")
    def edit_robot(rid: int, request: Request, body: dict = Body(...)):
        who(request)
        kw = {k: _text(body[k], 500) for k in ("name", "season", "notes") if k in body}
        if "active" in body:
            kw["active"] = bool(body["active"])
        store.update_robot(rid, **kw)
        return store.robot(rid)

    @app.delete("/api/robots/{rid}")
    def delete_robot(rid: int, request: Request):
        need(request, "admin")
        store.delete_robot(rid)
        return {"ok": True}

    @app.post("/api/robots/{rid}/bom")
    def set_bom(rid: int, request: Request, body: dict = Body(...)):
        """{item_id, qty, subsystem}: how many of an item the robot uses (0 removes the line)."""
        who(request)
        store.robot(rid)
        store.set_bom(rid, _int(body.get("item_id"), "item"), _int(body.get("qty") or 0, "quantity", 0), _text(body.get("subsystem"), 40))
        return store.robot(rid)

    # ------------------------------------------------------------------ wish list
    @app.get("/api/wishes")
    def wishes(open_only: bool = False):
        return store.wishes(include_done=not open_only)

    @app.post("/api/wishes")
    def add_wish(request: Request, body: dict = Body(...)):
        w = who(request)
        fields = {k: f(body[k]) for k, f in WISH_FIELDS.items() if k in body}
        if not fields.get("description") and not fields.get("item_id"):
            raise HTTPException(400, "describe what is needed (or pick it from the catalog)")
        fields.setdefault("needed_by", w)
        return {"id": store.add_wish(w, **fields)}

    @app.patch("/api/wishes/{wid}")
    def edit_wish(wid: int, request: Request, body: dict = Body(...)):
        who(request)
        fields = {k: f(body[k]) for k, f in WISH_FIELDS.items() if k in body}
        if "dropped" in body:
            fields["dropped"] = bool(body["dropped"])
        store.update_wish(wid, **fields)
        return store.wish(wid)

    @app.delete("/api/wishes/{wid}")
    def delete_wish(wid: int, request: Request):
        w = who(request)
        if store.wish(wid)["who"] != w:
            need(request, "admin")                       # your own wish, or the mentor
        store.delete_wish(wid)
        return {"ok": True}

    @app.post("/api/wishes/order")
    def order_wishes(request: Request, body: dict = Body(...)):
        """{ids, vendor, reason}: the picked wishes become one order (the mentor's step: approve it, place it, mark it ordered)."""
        w = who(request)
        need(request, "admin")
        return {"id": store.order_wishes(w, [_int(i, "wish") for i in body.get("ids") or []], _text(body.get("vendor"), 60),
                                         _text(body.get("reason"), 500))}

    # ------------------------------------------------------------------ orders
    def clean_line(ln: dict) -> dict:
        return {"item_id": _opt_int(ln.get("item_id"), "item"), "description": _text(ln.get("description")), "sku": _text(ln.get("sku"), 80),
                "url": _text(ln.get("url"), 400), "qty": _int(ln.get("qty"), "quantity", 1), "unit_price": _money(ln.get("unit_price"), "price")}

    @app.get("/api/orders")
    def orders(status: str = ""):
        return store.orders(status)

    @app.post("/api/orders")
    def add_order(request: Request, body: dict = Body(...)):
        """A purchase request.  409 with the open orders it would duplicate, unless `confirm` (e.g. a second set on purpose)."""
        w = who(request)
        vendor = _text(body.get("vendor"), 60)
        if not vendor:
            raise HTTPException(400, "which vendor?")
        oid = store.add_order(w, vendor, [clean_line(ln) for ln in body.get("lines") or []], _text(body.get("reason"), 500),
                              _opt_int(body.get("robot_id"), "robot"), bool(body.get("confirm")))
        return {"id": oid}

    @app.get("/api/orders/{oid}")
    def order(oid: int):
        o = store.order(oid)
        with_links(o["documents"])
        return o

    @app.patch("/api/orders/{oid}")
    def edit_order(oid: int, request: Request, body: dict = Body(...)):
        w = who(request)
        kw = {}
        for k in ("vendor", "reason", "order_no", "tracking"):
            if k in body:
                kw[k] = _text(body[k], 500)
        for k in ("shipping", "tax"):
            if k in body:
                kw[k] = _money(body[k], k)
        if "robot_id" in body:
            kw["robot_id"] = _opt_int(body["robot_id"], "robot")
        if kw.keys() & {"shipping", "tax", "order_no"}:
            need(request, "admin")                       # the money side is the purchaser's
        store.update_order(w, oid, **kw)
        return order(oid)

    @app.post("/api/orders/{oid}/status")
    def order_status(oid: int, request: Request, body: dict = Body(...)):
        """approved / ordered: admin.  cancelled: admin, or the requester while it is still only requested.  shipped: anyone."""
        w = who(request)
        st = _text(body.get("status"), 20)
        o = store.order(oid)
        if st in ADMIN_STATUSES or (st == "cancelled" and not (o["status"] == "requested" and o["requested_by"] == w)) or \
                (st == "requested" and o["status"] != "requested"):
            need(request, "admin")
        store.set_status(w, oid, st)
        return order(oid)

    @app.post("/api/orders/{oid}/lines")
    def add_line(oid: int, request: Request, body: dict = Body(...)):
        w = who(request)
        store.add_line(w, oid, clean_line(body), bool(body.get("confirm")))
        return order(oid)

    @app.delete("/api/orders/{oid}/lines/{lid}")
    def delete_line(oid: int, lid: int, request: Request):
        store.delete_line(who(request), oid, lid)
        return order(oid)

    @app.post("/api/orders/{oid}/receive")
    def receive(oid: int, request: Request, body: dict = Body(...)):
        """{lines: [{line_id, qty, bin}]}: what arrived, and the bin each line went into."""
        w = who(request)
        got = [{"line_id": _int(g.get("line_id"), "line"), "qty": _int(g.get("qty") or 0, "quantity", 0), "bin_id": bin_id(g.get("bin"))}
               for g in body.get("lines") or [] if int(g.get("qty") or 0) > 0]
        if not got:
            raise HTTPException(400, "nothing received: give each arrived line a quantity and a bin")
        store.receive(w, oid, got)
        return order(oid)

    @app.delete("/api/orders/{oid}")
    def delete_order(oid: int, request: Request):
        need(request, "admin")
        store.delete_order(oid)
        return {"ok": True}

    @app.get("/api/budget")
    def budget():
        return store.budget()

    @app.put("/api/budget")
    def set_budget(request: Request, body: dict = Body(...)):
        need(request, "admin")
        store.set_meta("budget", {"season": _text(body.get("season"), 20), "amount": _money(body.get("amount"), "budget")})
        return store.budget()

    # ------------------------------------------------------------------ documents: invoices, receipts, quotes
    @app.get("/api/docs")
    def docs(q: str = "", kind: str = "", year: str = "", order_id: int | None = None):
        return with_links(store.documents(q, order_id, kind if kind in DOC_KINDS else "", year[:4]))

    @app.post("/api/docs")
    async def upload_doc(request: Request, file: UploadFile = File(...), kind: str = Form("receipt"), vendor: str = Form(""),
                         doc_date: str = Form(""), amount: str = Form("0"), title: str = Form(""), notes: str = Form(""),
                         order_id: str = Form("")):
        """A PDF, or a phone photo of a receipt (multipart form).  On an order (order_id) or on its own; a receipt on its own with an
        amount counts as money spent."""
        w = who(request)
        data = await file.read(s.max_upload_mb * 1024 * 1024 + 1)
        if len(data) > s.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"the file is over {s.max_upload_mb} MB")
        if not data:
            raise HTTPException(400, "the file is empty")
        mime = (file.content_type or mimetypes.guess_type(file.filename or "")[0] or "").lower()
        if mime not in DOC_TYPES:
            raise HTTPException(415, "a PDF or a photo (JPEG, PNG, HEIC), please")
        oid = _opt_int(order_id, "order")
        if oid is not None:
            store.order(oid)
        did = store.add_document(w, file.filename or "upload", data, mime, order_id=oid, kind=_choice(kind, DOC_KINDS, "kind", "receipt"),
                                 vendor=_text(vendor, 60), doc_date=_date(doc_date, "date"), amount=_money(amount, "amount"),
                                 title=_text(title, 120), notes=_text(notes, 1000))
        store.update_document(did, buyer=w)
        if s.read_docs:
            queue_read([did])
        return with_links([store.document(did)])[0]

    # ------------------------------------------------------------------ reading what was bought off invoices and receipts
    # One background thread works through a queue of documents: text (or OCR), the vendor's line items, and the vendor / date /
    # order number / total filled into the document where they were left empty.  A document corrected by hand is never
    # overwritten unless someone asks for it to be read again.
    reading: dict = {"queue": [], "current": None, "done": 0}
    read_cv = threading.Condition()

    def read_one(did: int, force: bool) -> None:
        d = store.document(did)
        blackout = s.redact_docs and d["redacted"] is None          # not looked at for phone numbers and addresses yet
        keep_lines = d["read_status"] == "edited" and not force     # corrected by hand: only the blacking out
        if keep_lines and not blackout:
            return
        try:
            if d["redacted"] and d["read_text"]:
                # the stored file is already blacked out (a PDF is now pictures of its pages): read the text kept from before
                text, how = d["read_text"], d["read_how"] or "pdf text"
            else:
                got = extract.read_in_child(store.docs_dir / d["stored"], d["mime"], blackout, s.data_dir / "tmp")
                text, how = got["text"], got["how"]
                kw0: dict = {"read_text": got["safe_text"]}
                if blackout:
                    if got["data"]:
                        pdf = d["mime"] == "application/pdf" or d["stored"].lower().endswith(".pdf")
                        png = d["mime"] == "image/png" or d["stored"].lower().endswith(".png")
                        store.replace_document_file(did, got["data"], "application/pdf" if pdf else "image/png" if png else "image/jpeg")
                    kw0["redacted"] = got["hits"]
                store.update_document(did, **kw0)
            r = extract.parse(text, d["vendor"])
        except Exception as e:                       # a broken file must not stop the others
            store.update_document(did, read_status="failed", read_note=f"could not read it: {str(e)[:150] or type(e).__name__}",
                                  read_at=time.time())
            return
        if keep_lines:
            store.update_document(did, read_status="edited")
            return
        store.set_purchases(did, r["lines"])
        kw = {"read_status": "check" if r["check"] and r["lines"] else ("done" if r["lines"] else "none"), "read_note": r["check"],
              "read_how": how, "read_at": time.time()}
        if not d["vendor"] and r["vendor"]:
            kw["vendor"] = r["vendor"]
        if not d["doc_date"] and r["date"]:
            kw["doc_date"] = r["date"]
        if not d["amount"] and r["total"]:
            kw["amount"] = r["total"]
        if not d["order_no"] and r["order_no"]:
            kw["order_no"] = r["order_no"][:40]
        if not d["buyer"]:
            kw["buyer"] = d["who"] or ""
        store.update_document(did, **kw)

    def reader() -> None:
        while True:
            with read_cv:
                while not reading["queue"]:
                    read_cv.wait()
                did, force = reading["queue"].pop(0)
                reading["current"] = did
            try:
                store.update_document(did, read_note="reading")     # still there after a crash: see the start-up below
                read_one(did, force)
            except NotFound:
                pass                                 # deleted while it waited
            except Exception:                        # never let the reader die
                pass
            try:
                if store.document(did)["read_note"] == "reading":       # finished without a note of its own
                    store.update_document(did, read_note="")
            except NotFound:
                pass
            with read_cv:
                reading["current"] = None
                reading["done"] += 1

    def queue_read(ids: list[int], force: bool = False) -> int:
        with read_cv:
            waiting = {d for d, _ in reading["queue"]}
            new = [i for i in ids if i not in waiting]
            for i in new:
                if force or store.document(i)["read_status"] != "edited":
                    store.update_document(i, read_status="queued")
                reading["queue"].append((i, force))
            read_cv.notify()
        return len(new)

    if s.read_docs:
        threading.Thread(target=reader, daemon=True, name="doc-reader").start()
        # a document still marked "reading" stopped the app last time (out of memory, say): do not try it again by itself
        for d in store.documents():
            if d["read_note"] == "reading":
                store.update_document(d["id"], read_status="failed",
                                      read_note="the reader stopped while reading this one (out of memory?): press Read it again")
        queue_read([d["id"] for d in store.documents() if d["read_status"] != "failed" and
                    (d["read_status"] in ("", "queued") or (s.redact_docs and d["redacted"] is None))])

    @app.get("/api/purchases")
    def purchases(q: str = "", year: str = ""):
        return store.purchases(q, year[:4])

    @app.get("/api/export/purchases.csv")
    def export_purchases(q: str = "", year: str = ""):
        buf = io.StringIO()
        wr = csv.writer(buf)
        wr.writerow(["date", "vendor", "order_no", "part_number", "description", "qty", "unit_price", "total", "bought_by", "document"])
        for r in store.purchases(q, year[:4]):
            wr.writerow([r["date"], r["vendor"], r["order_no"], r["sku"], r["description"], f"{r['qty']:g}", r["unit_price"], r["total"],
                         r["buyer"], r["filename"]])
        return Response("﻿" + buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="gear2429_purchased_{time.strftime("%Y-%m-%d")}.csv"'})

    @app.get("/api/docs/reading")
    def reading_state():
        with read_cv:
            return {"waiting": len(reading["queue"]) + (1 if reading["current"] else 0), "enabled": s.read_docs}

    @app.post("/api/docs/read-all")
    def read_all(request: Request, body: dict = Body(default={})):
        """Read every document not read yet (or, with {again: true}, every one except those corrected by hand)."""
        need(request, "admin")
        if not s.read_docs:
            raise HTTPException(409, "reading documents is turned off (READ_DOCS=0)")
        again = bool(body.get("again"))
        ids = [d["id"] for d in store.documents() if (again and d["read_status"] != "edited") or d["read_status"] in ("", "failed")
               or (s.redact_docs and d["redacted"] is None)]
        return {"queued": queue_read(ids)}

    @app.get("/api/docs/{did}/lines")
    def doc_lines(did: int):
        d = store.document(did)
        d.pop("read_text", None)
        return {"doc": with_links([d])[0], "lines": store.doc_purchases(did)}

    @app.put("/api/docs/{did}/lines")
    def save_doc_lines(did: int, request: Request, body: dict = Body(...)):
        """The mentor's corrections: the whole list of lines (and who bought it).  Marked 'edited' so no reading overwrites it."""
        need(request, "admin")
        lines = []
        for ln in body.get("lines") or []:
            if not (str(ln.get("sku") or "").strip() or str(ln.get("description") or "").strip()):
                continue
            qty = float(ln.get("qty") or 0)
            unit = _money(ln.get("unit_price") or 0, "price")
            total = ln.get("total")
            lines.append({"sku": _text(ln.get("sku"), 60), "description": _text(ln.get("description"), 300), "qty": qty, "unit_price": unit,
                          "total": _money(total, "total") if total not in (None, "") else round(qty * unit, 2)})
        store.set_purchases(did, lines)
        kw = {"read_status": "edited", "read_note": ""}
        if "buyer" in body:
            kw["buyer"] = _text(body["buyer"], 60)
        store.update_document(did, **kw)
        return doc_lines(did)

    @app.post("/api/docs/{did}/read")
    def read_again(did: int, request: Request):
        need(request, "admin")
        store.document(did)
        if not s.read_docs:
            raise HTTPException(409, "reading documents is turned off (READ_DOCS=0)")
        queue_read([did], force=True)
        return {"ok": True}

    @app.patch("/api/docs/{did}")
    def edit_doc(did: int, request: Request, body: dict = Body(...)):
        who(request)
        kw = {}
        for k in ("vendor", "title", "notes", "buyer", "order_no"):
            if k in body:
                kw[k] = _text(body[k], 1000)
        if "kind" in body:
            kw["kind"] = _choice(body["kind"], DOC_KINDS, "kind", "receipt")
        if "doc_date" in body:
            kw["doc_date"] = _date(body["doc_date"], "date")
        if "amount" in body:
            kw["amount"] = _money(body["amount"], "amount")
        if "order_id" in body:
            kw["order_id"] = _opt_int(body["order_id"], "order")
        store.update_document(did, **kw)
        return with_links([store.document(did)])[0]

    @app.delete("/api/docs/{did}")
    def delete_doc(did: int, request: Request):
        need(request, "admin")
        store.delete_document(did)
        return {"ok": True}

    # ------------------------------------------------------------------ trips: shop <-> pit
    @app.get("/api/trips")
    def trips():
        return {"trips": store.trips(), "active": store.active_trip()}

    @app.post("/api/trips")
    def add_trip(request: Request, body: dict = Body(...)):
        who(request)
        name = _text(body.get("name"), 60)
        if not name:
            raise HTTPException(400, "name the trip (the event, e.g. 2026 CAGLE)")
        return store.trip(store.add_trip(name))

    @app.get("/api/trips/{tid}")
    def trip(tid: int):
        return store.trip(tid)

    @app.post("/api/trips/{tid}/scan")
    def trip_scan(tid: int, request: Request, body: dict = Body(...)):
        return store.trip_scan(who(request), tid, bin_id(body.get("bin")), bool(body.get("undo")))

    @app.post("/api/trips/{tid}/item")
    def trip_item(tid: int, request: Request, body: dict = Body(...)):
        """A tool or part packed on its own (not in a travelling bin), or checked back in."""
        return store.trip_item(who(request), tid, _int(body.get("item_id"), "item"), bool(body.get("undo")))

    @app.post("/api/trips/{tid}/status")
    def trip_status(tid: int, request: Request, body: dict = Body(...)):
        who(request)
        return store.trip_status(tid, _text(body.get("status"), 20))

    @app.delete("/api/trips/{tid}/bins/{key}")
    def trip_drop(tid: int, key: str, request: Request):
        who(request)
        store.drop_from_trip(tid, bin_id(key))
        return store.trip(tid)

    # ------------------------------------------------------------------ import / export
    @app.get("/api/export/items.csv")
    def export_items():
        buf = io.StringIO()
        wr = csv.writer(buf)
        wr.writerow(["name", "kind", "track", "sku", "vendor", "category", "bin", "qty", "unit", "unit_cost", "reorder_at", "pit_min", "url", "notes"])
        where = store.stock_by_item()                       # one query, not one per part: the catalog holds thousands
        for it in store.items():
            spots = where.get(it["id"]) or [{"code": "", "qty": 0}]
            for st in spots:
                wr.writerow([it["name"], it["kind"], it["track"], it["sku"], it["vendor"], it["category"] or "", st["code"], st["qty"], it["unit"],
                             it["unit_cost"], it["reorder_at"], it["pit_min"], it["url"], it["notes"]])
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="gear2429_items.csv"'})

    @app.get("/api/export/orders.csv")
    def export_orders():
        buf = io.StringIO()
        wr = csv.writer(buf)
        wr.writerow(["order", "vendor", "status", "requested_by", "created", "robot", "reason", "order_no", "tracking", "item", "sku", "qty",
                     "received", "unit_price", "line_total", "shipping", "tax"])
        for o in store.orders():
            full = store.order(o["id"])
            for i, ln in enumerate(full["items"]):
                wr.writerow([o["id"], o["vendor"], o["status"], o["requested_by"], time.strftime("%Y-%m-%d", time.localtime(o["created"])),
                             o["robot"] or "", o["reason"], o["order_no"], o["tracking"], ln["description"], ln["sku"], ln["qty"], ln["received"],
                             ln["unit_price"], round(ln["qty"] * ln["unit_price"], 2), o["shipping"] if i == 0 else "", o["tax"] if i == 0 else ""])
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="gear2429_orders.csv"'})

    @app.get("/api/export/wishes.csv")
    def export_wishes():
        buf = io.StringIO()
        wr = csv.writer(buf)
        wr.writerow(["id", "state", "description", "purpose", "qty", "sku", "vendor", "unit_price", "total", "lead_days", "need_date", "order_by",
                     "needed_by", "priority", "order", "added_by", "added"])
        for w in store.wishes():
            wr.writerow([w["id"], w["state"], w["description"], w["purpose"], w["qty"], w["sku"], w["vendor"], w["unit_price"], w["total"],
                         w["lead_days"], w["need_date"], w["order_by"], w["needed_by"], w["priority"], w["order_id"] or "", w["who"],
                         time.strftime("%Y-%m-%d", time.localtime(w["created"]))])
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="gear2429_wishlist.csv"'})

    @app.get("/api/export/all.zip")
    def export_all(request: Request):
        """Everything, for the mentor's own records: the whole database as JSON (one list per table), the CSVs, and every stored
        invoice / receipt file under docs/.  Also fetched by the portal's one-click backup of every site, with BACKUP_KEY."""
        if not key_ok(request.headers, s.backup_key):
            need(request, "admin")
        buf = io.BytesIO()
        stamp = time.strftime("%Y-%m-%d")
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            tables = [r["name"] for r in store._all("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            dump = {"exported": stamp, "app": "Gear2429", "tables": {t: store._all(f"SELECT * FROM {t}") for t in tables}}
            z.writestr("gear2429.json", json.dumps(dump, indent=1, default=str))
            z.writestr("items.csv", export_items().body)
            z.writestr("orders.csv", export_orders().body)
            z.writestr("wishlist.csv", export_wishes().body)
            z.writestr("purchased_items.csv", export_purchases().body)
            z.writestr("inventory.csv", export_inventory().body)
            docs = 0
            for d in store.documents():
                f = store.docs_dir / d["stored"]
                if f.is_file():
                    z.write(f, "docs/" + d["stored"])
                    docs += 1
            # the database file itself (a consistent copy made with SQLite's backup, safe while the app is running)
            snap = s.data_dir / "tmp" / f"export_{stamp}.db"
            snap.parent.mkdir(parents=True, exist_ok=True)
            with store.lock:
                dst = sqlite3.connect(snap)
                store.db.backup(dst)
                dst.close()
            z.write(snap, "gear.db")
            snap.unlink(missing_ok=True)
            with skill_store.lock:                               # Skill2429's trees and sign-offs, the same way
                dst = sqlite3.connect(snap)
                skill_store.db.backup(dst)
                dst.close()
            z.write(snap, "skills.db")
            snap.unlink(missing_ok=True)
            with pit_store.lock:                                 # Pit2429's batteries, checklists and archives, the same way
                dst = sqlite3.connect(snap)
                pit_store.db.backup(dst)
                dst.close()
            z.write(snap, "pit.db")
            snap.unlink(missing_ok=True)
            with make_store.lock:                                # Make2429's parts and shop requests, the same way
                dst = sqlite3.connect(snap)
                make_store.db.backup(dst)
                dst.close()
            z.write(snap, "make.db")
            snap.unlink(missing_ok=True)
            for arc, path in make_store.all_files():            # and the parts' files (DXF, drawings...)
                z.write(path, arc)
            # the app's own code: only these kinds of file, and never the codes (.env), the link key or the data
            src = 0
            for arc, f in source_files(Path(__file__).resolve().parent.parent):
                z.write(f, arc)
                src += 1
            counts = {t: store._one(f"SELECT COUNT(*) AS n FROM {t}")["n"]
                      for t in ("items", "bins", "stock", "orders", "wishes", "documents", "purchases")}
            z.writestr("README.md", export_notes.readme(stamp, counts, docs, src))
            z.writestr("CLAUDE.md", export_notes.claude_md(store, stamp))
        return Response(buf.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="gear2429_export_{stamp}.zip"'})

    @app.post("/api/import/items")
    def import_items(request: Request, body: dict = Body(...)):
        """{csv: text} with the export's columns (name required; the rest optional).  An entry matching an existing one by part
        number (else exact name) is reused; a bin or category that does not exist yet is made; qty is added to that bin."""
        need(request, "admin")
        w = who(request)
        rows = list(csv.DictReader(io.StringIO(str(body.get("csv") or "")), restkey="_extra"))
        made = reused = stocked = 0
        problems = []
        by_sku, by_name = store.item_index()                # looked up once, kept current as rows add parts
        for n, r in enumerate(rows, 2):
            if r.get("_extra"):                      # a value with a comma that was not in quotes: the columns no longer line up
                problems.append(f"line {n}: more values than columns (put a value that contains a comma in \"quotes\")")
                continue
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str) or v is None}
            name = r.get("name", "")
            if not name:
                problems.append(f"line {n}: no name")
                continue
            try:
                cat = store.category_id(r.get("category", ""))
                hit = by_sku.get(r["sku"].lower()) if r.get("sku") else by_name.get(name.lower())
                if hit:
                    iid = hit
                    reused += 1
                else:
                    fields = {k: f(r[k]) for k, f in ITEM_FIELDS.items() if r.get(k) and k not in ("name", "category_id")}
                    iid = store.add_item(name, category_id=cat, **fields)
                    if fields.get("sku"):
                        by_sku.setdefault(fields["sku"].lower(), iid)
                    by_name.setdefault(name.lower(), iid)
                    made += 1
                qty = _int(r.get("qty") or 0, "qty", 0)
                code = _code(r.get("bin"), "bin")
                if code:
                    try:
                        bid = store.bin_row(code)["id"]
                    except NotFound:
                        store.add_bin(code, "", cat)
                        bid = store.bin_row(code)["id"]
                    if store.item(iid)["track"] == "level":
                        store.adjust(w, iid, bid, set_to=2 if qty or not r.get("qty") else 0, reason="add", note="import")
                        stocked += 1
                    elif qty:
                        store.adjust(w, iid, bid, qty, reason="add", note="import")
                        stocked += 1
            except (HTTPException, ValueError) as e:
                problems.append(f"line {n}: {getattr(e, 'detail', e)}")
        return {"new_items": made, "existing_items": reused, "stocked": stocked, "problems": problems[:50]}

    # ------------------------------------------------------------------ errors
    @app.exception_handler(NotFound)
    async def not_found(_request: Request, exc: NotFound):
        return JSONResponse({"detail": f"not found: {exc.args[0] if exc.args else ''}"}, status_code=404)

    @app.exception_handler(Conflict)
    async def conflict(_request: Request, exc: Conflict):
        return JSONResponse({"detail": str(exc), **exc.details}, status_code=409)

    @app.exception_handler(ValueError)
    async def bad_value(_request: Request, exc: ValueError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(sqlite3.IntegrityError)
    async def exists(_request: Request, exc: sqlite3.IntegrityError):
        return JSONResponse({"detail": "that code or name is already used" if "UNIQUE" in str(exc) else f"not allowed: {exc}"},
                            status_code=409)

    return app

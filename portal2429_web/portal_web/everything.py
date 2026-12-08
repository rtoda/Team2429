"""Download everything: one zip of every team site's data and code, for a mentor to keep, or to rebuild or change the sites from.

The portal holds little itself, so it asks each site for its own backup over the server's private Docker network (team2429), with
the BACKUP_KEY they share.  That key is never sent to a browser and works only inside the server: each site refuses it on a request
that came through the Cloudflare Tunnel (backup.key_ok).

The zip is sent while it is being made (Scope's logs alone can be gigabytes), so each site's backup goes in as it arrives, as that
site's own zip inside a folder of its own.  At the end come README.md (for a person) and CLAUDE.md (for whoever, a developer or an AI
coding assistant, rebuilds or changes the sites from this download).  Gear's and Scout's zips are also kept for a moment in tmp/, so
those two files can list what is inside them and the tables of their databases; Scope's is only counted.

    layout               what
    README.md            what is here, what came through, how to restore a site
    CLAUDE.md            the system, its conventions, where each site's code is, and every database's tables
    portal/              the portal's tiles (links.json), the Manuals shelf, the Sim Playground and the portal's code
    gear/  scout/  scope/  each site's own backup zip, exactly as that site's backup button makes it, with its code in source/
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path

CHUNK = 1024 * 1024

# (folder, what it is, the site's backup address, the zip's name in the folder, keep a copy to describe it)
SITES = [
    ("gear", "Gear2429 (with Skill2429, Pit2429 and Make2429)", "/api/export/all.zip", "gear2429_export.zip", True),
    ("scout", "Scout2429", "/api/backup.zip?source=1", "scout2429_backup.zip", True),
    ("scope", "Scope2429 Web", "/api/backup.zip?what=logs&source=1", "scope2429_backup_logs.zip", False),
]


def fetch(url: str, key: str):
    """The site's backup, a chunk at a time.  Raises if the site cannot be reached or refuses (urllib's HTTPError has the status)."""
    req = urllib.request.Request(url, headers={"X-Backup-Key": key, "User-Agent": "team2429-backup"})
    with urllib.request.urlopen(req, timeout=120) as r:
        while True:
            chunk = r.read(CHUNK)
            if not chunk:
                return
            yield chunk


def _why(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return {401: "the site refused the key (is BACKUP_KEY the same in both .env files?)",
                403: "the site refused the key (is BACKUP_KEY the same in both .env files?)",
                404: "the site has no backup there (an older version of it?)"}.get(e.code, f"the site answered {e.code}")
    if isinstance(e, urllib.error.URLError):
        return f"the site could not be reached ({e.reason})"
    return f"{type(e).__name__}: {e}"


def shelf_entries(shelf, folder: str):
    """A Manuals shelf (manuals or simulators) as its folder holds it: files/<id>/<name>, meta/<id>.json, and index.json."""
    items = shelf.all()
    yield f"{folder}/index.json", json.dumps(items, indent=1, ensure_ascii=False)
    for m in items:
        p = shelf.path(m)
        if p.is_file():
            yield f"{folder}/files/{m['id']}/{m['file']}", p
            yield f"{folder}/meta/{m['id']}.json", shelf.meta_dir / f"{m['id']}.json"


def describe_zip(path: Path, tmp: Path) -> dict:
    """What a site's backup zip holds: its top-level folders and files with counts and sizes, and each database's tables."""
    out = {"parts": {}, "databases": {}}
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            if i.is_dir():
                continue
            top = i.filename.split("/")[0] + ("/" if "/" in i.filename else "")
            n, size = out["parts"].get(top, (0, 0))
            out["parts"][top] = (n + 1, size + i.file_size)
        for name in (n for n in z.namelist() if n.endswith(".db") and "/" not in n):
            db = tmp / f"schema_{uuid.uuid4().hex}.db"
            try:
                with z.open(name) as src, open(db, "wb") as dst:
                    shutil.copyfileobj(src, dst, CHUNK)
                con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
                try:
                    tables = {}
                    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
                        cols = [r[1] for r in con.execute(f'PRAGMA table_info("{t}")')]
                        rows = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                        tables[t] = (cols, rows)
                    out["databases"][name] = tables
                finally:
                    con.close()
            finally:
                db.unlink(missing_ok=True)
    return out


def entries(*, links: list, shelves: dict, portal_root: Path, source_files, key: str, urls: dict, tmp: Path, who: str,
            fetcher=fetch):
    """(name in the zip, content) for backup.stream_zip: the portal's part, then each site's backup as it arrives, then the notes."""
    stamp = time.strftime("%Y-%m-%d %H:%M")
    yield "portal/links.json", json.dumps(links, indent=1, ensure_ascii=False)
    for folder, shelf in shelves.items():
        yield from shelf_entries(shelf, f"portal/{folder}")
    yield from source_files(portal_root, "portal/source/")

    tmp.mkdir(parents=True, exist_ok=True)
    report, kept = {}, {}
    for folder, title, path, zname, keep in SITES:
        if not key:
            report[folder] = "left out: BACKUP_KEY is not set in the portal's .env"
            continue
        try:                                                     # connect first: a site that refuses leaves no empty file behind
            it = iter(fetcher(urls[folder].rstrip("/") + path, key))
            first = next(it, b"")
        except Exception as e:  # noqa - any failure of one site is written down and the others still come
            report[folder] = "left out: " + _why(e)
            continue
        copy = tmp / f"everything_{folder}_{uuid.uuid4().hex}.zip" if keep else None
        state = {"bytes": 0, "error": ""}

        def chunks(first=first, it=it, copy=copy, state=state):
            out = open(copy, "wb") if copy else None
            try:
                for chunk in ([first] if first else []):
                    state["bytes"] += len(chunk)
                    out and out.write(chunk)
                    yield chunk
                for chunk in it:
                    state["bytes"] += len(chunk)
                    out and out.write(chunk)
                    yield chunk
            except Exception as e:  # noqa
                state["error"] = _why(e)
            finally:
                out and out.close()

        yield f"{folder}/{zname}", chunks()
        if state["error"]:
            report[folder] = f"BROKE OFF after {state['bytes'] / 1e6:.1f} MB ({state['error']}): {folder}/{zname} is incomplete"
        else:
            report[folder] = f"included: {folder}/{zname}, {state['bytes'] / 1e6:.1f} MB"
            if copy:
                kept[folder] = copy

    described = {}
    for folder, copy in kept.items():
        try:
            described[folder] = describe_zip(copy, tmp)
        except Exception as e:  # noqa
            described[folder] = {"error": f"{type(e).__name__}: {e}"}
        finally:
            copy.unlink(missing_ok=True)
    yield "README.md", readme(stamp, who, report, shelves)
    yield "CLAUDE.md", claude_md(stamp, report, described)


def readme(stamp: str, who: str, report: dict, shelves: dict) -> str:
    rows = "\n".join(f"| `{f}/` | {t} | {report.get(f, '')} |" for f, t, *_ in SITES)
    counts = ", ".join(f"{len(s.all())} {name}" for name, s in shelves.items())
    return f"""# Team2429: everything, {stamp}

One download of every team site's data and code, made from the portal (team.frc2429.org) by {who}.

**Keep it private.** It holds the team's own data: the roster (names and club e-mails), scouting notes, purchases with their
invoices, the shop's parts. Store it where only mentors can open it, and never in a public place or a public Git repository.

## What is inside

| Folder | Site | This download |
|---|---|---|
| `portal/` | Team2429 portal | included: the tiles (`links.json`), the Manuals shelf and the Sim Playground ({counts}), and the portal's code in `source/` |
{rows}

Each site's folder holds that site's own backup zip, exactly as its own backup button makes it. Unzip it where it is; inside is a
README that says how to put that site back, and the site's code in `source/`.

- **Gear2429** (`gear/`): the inventory, wish list, orders, invoices and receipts, and the databases of Skill2429 (the team's list
  of people and their skills), Pit2429 (batteries, checklists) and Make2429 (part numbers, shop requests, CAD files), as SQLite files
  and as JSON and CSV copies. Its own `README.md` and `CLAUDE.md` describe every table.
- **Scout2429** (`scout/`): every event's match and pit scouting, pick lists and robot photos (`scout.db`, plus a JSON copy).
- **Scope2429 Web** (`scope/`): every match's details and the uploaded robot logs and clips. The rendered reports and videos are not
  included: the site makes them again from the logs (open a match, press Render).

## Not in this download

- The `.env` file of each site on the server: the sign-in settings and keys (Cloudflare, The Blue Alliance, Nexus, match13, the roster
  and backup keys). Keep a copy of those somewhere safe yourself; they are never sent to a browser.
- The server's own notes (addresses, users, paths) and its nightly backups.
- Scope2429's rendered MP4s and the downloaded YouTube videos (made again when needed).

## Putting a site back

1. Unzip that site's zip.
2. Follow its README: in short, stop the site (`docker compose down` in its folder on the server), copy the files into its data
   folder (`DATA_PATH` in its `.env`), and start it again (`docker compose up -d --build`).
3. The portal's Manuals shelf and Sim Playground: copy `portal/manuals/` and `portal/sims/` into `manuals/` and `sims/` of the
   portal's data folder (`MANUALS_PATH`). The tiles: `portal/links.json` is `portal_web/links.json`.

To rebuild or change the sites, read `CLAUDE.md`.
"""


def claude_md(stamp: str, report: dict, described: dict) -> str:
    out = [f"""# CLAUDE.md: Team2429's web apps, from the download of {stamp}

This download is FRC Team 2429's web apps with all their data. Use it to rebuild the sites, to restore one, or to change them.
The code lives in Git as well; this copy is what was running on the server when the download was made.

## The system

Four FastAPI apps (Python 3.12) with plain HTML / JavaScript pages and no build step, each its own Docker image, on one server
behind Cloudflare Access (sign-in with a club e-mail) and one Cloudflare Tunnel. The tunnel and the apps share a private Docker
network (`team2429`) and reach each other by container name; the apps' ports are open to the server itself only.

| Site | Container:port | Code in this download | Data |
|---|---|---|---|
| Team2429 portal, team.frc2429.org | `portal:8030` | `portal/source/` | `portal/manuals/`, `portal/sims/`, `portal/links.json` (no database) |
| Gear2429, gear.frc2429.org (also `/skills`, `/pit`, `/make`) | `gear:8020` | `source/` in `gear/gear2429_export.zip` | `gear.db`, `skills.db`, `pit.db`, `make.db`, `docs/` (invoices), `make_files/` |
| Scout2429, scout.frc2429.org | `scout:8010` | `source/` in `scout/scout2429_backup.zip` | `scout.db`, `photos/` |
| Scope2429 Web, scope.frc2429.org | `scope:8000` | `source/` in `scope/scope2429_backup_logs.zip` | `meta/<id>.json` per match, `logs/<id>/` |

How they connect:
- **Names:** the team's one list of people is Skill2429's (`skills.db`, table `people`, keyed by e-mail). The portal, Scout and Scope
  read it from Gear over the private network with `ROSTER_KEY` (`roster.py`, a copy in each).
- **Sign-in:** one Cloudflare Access application (`team`) covers all four sites, and its policies alone decide who gets in (the club
  e-mail domain, plus single addresses in `members and parents`). Every app checks Cloudflare's signed token itself (Gear and Scout
  `cf_access.py`, Scope `auth.py`, the portal `app.py`); admins are `ADMIN_EMAILS` in each `.env`. Shared codes (`TEAM_CODE`, `ADMIN_CODE`, `SCOUT_CODE`) are only for running
  without Cloudflare.
- **This download:** the portal fetches each site's backup with `BACKUP_KEY` (`backup.py`, a copy in each app: `key_ok`,
  `stream_zip`, `source_files`; the portal's `everything.py` writes these notes).

## How the code is laid out (each app)

- `<app>/<pkg>/app.py` has `create_app(settings=None, ...)`, a factory; `config.py` is a `Settings` dataclass read from the
  environment (`.env`); `.env.example` lists every setting with a comment (secrets left empty).
- Outside services (Statbotics, The Blue Alliance, match13, Nexus) are passed in, so tests give fakes; their answers are cached and
  the last good answer is used when a service fails.
- One SQLite file per app (Gear has four), created and upgraded by the app on start: a new column goes in the store's upgrade step,
  never a manual migration.
- Pages: plain JS in `static/`, one file per site, no framework. Every value put into HTML goes through `esc()`. Colors are CSS
  variables with a dark mode, and every page works at phone width (students use iPhones). Each site's top row lists only its own pages
  and starts with a `← Team2429` link back to the portal.
- Tests: `pytest` in each app's `tests/`, with made-up data and no network. Run an app's whole suite after a change.
- Run on a laptop: `ALLOW_NO_AUTH=1 python -m uvicorn gear_web.app:create_app --factory --port 8020` (the portal: `LOCAL_MODE=1`).

## Rules that keep the team safe

- Secrets only in `.env` on the server, never in code, tests or docs.
- No real people's data in code, tests or a public repository: tests use `example.org` and made-up names. **The data in this download
  is real** (names, e-mails, scouting notes, invoices): never commit it, paste it into an issue, or use it as test data.
- Gear blacks out phone numbers and street addresses in stored invoices; the roster has no phone numbers. Keep it that way.

## Starting from this download

1. Unzip each site's zip into a folder of its own (`gear/`, `scout/`, `scope/`); its code is in `source/`, its data next to it.
2. To run a site with its data: copy the data files into a folder, set `DATA_DIR` to it (every app reads it; on the server
   `DATA_PATH` in `.env` is the folder Docker mounts there), and start it as above.
3. Gear's own `CLAUDE.md` (inside its zip) describes each of its tables and columns in words; the lists below are read from the
   databases themselves.

## What came through
"""]
    out += [f"- `{f}/`: {report.get(f, 'not asked')}" for f, *_ in SITES]
    for folder, d in described.items():
        out.append(f"\n## Inside `{folder}/`\n")
        if "error" in d:
            out.append(f"Could not be read: {d['error']}")
            continue
        out.append("| Part | Files | Size |\n|---|---|---|")
        out += [f"| `{p}` | {n} | {size / 1e6:.1f} MB |" for p, (n, size) in sorted(d["parts"].items())]
        for db, tables in d["databases"].items():
            out.append(f"\n### `{db}`\n")
            out += [f"- `{t}` ({rows} rows): {', '.join(cols)}" for t, (cols, rows) in tables.items()]
    return "\n".join(out) + "\n"

# CLAUDE.md

Guidance for Claude Code working in this repository. [README.md](README.md) is the map of the apps and how they fit together;
each app's own README has its features and settings. This file is about how to work here.

## What this is

FRC Team 2429's web apps, each a FastAPI program (Python 3.12) with plain HTML / JavaScript pages and no build step, run in Docker
on the team server behind Cloudflare Access and a Cloudflare Tunnel.

| Folder | App | Notes |
|---|---|---|
| `portal2429_web/` | Team2429 portal (port 8030) | tiles, roster, manuals, Sim Playground (`/sims`: uploaded HTML runs only in a CSP sandbox), `/help` (open without sign-in: never show anything private there) |
| `gear2429_web/` | Gear2429 (8020) | inventory; also serves **Skill2429** (`/skills`, `gear_web/skills.py`, `skills.db`), **Pit2429** (`/pit`, `gear_web/pit.py`, `pit.db`) and **Make2429** (`/make`, `gear_web/make.py`, `make.db`) |
| `scout2429_web/` | Scout2429 (8010) | scouting from Statbotics / TBA / match13 plus scouts' judgement |
| `scope2429_web/` | Scope2429 Web (8000) | match-log archive and replays |
| `scope2429/` | copy of the desktop Scope2429 | **do not edit here**: change it in FRC2429_2026 and run `tools/sync_scope2429.py` |
| `scope2429_robots/` | the robot finder for Scope2429 Web (`worker.py`, its own image, compose profile `robots`) | runs AGPL-3.0 models: none of its code or models may go into `scope2429/` or `scope2429_web/` (a test checks); they share only `<data>/robots_jobs`. `helpers/` and `camera_refs/` are copies, like `scope2429/` |
| `tunnel2429/` | the team's one Cloudflare Tunnel (`cloudflared`) | reaches each app by container name (`portal:8030`, `gear:8020`, `scout:8010`, `scope:8000`) on the external Docker network `team2429`; app ports are published to `127.0.0.1` only |
| `tools/` | `pack.sh` (pack for the server), `sync_scope2429.py`, `team2429-snapshot` (copy of the server's nightly backup script) | |

## Commands

Environments: the root `.venv` (root `requirements.txt`) serves the portal, Gear and Scout; Scope2429 Web needs its own
`scope2429_web/.venv` (older NumPy / OpenCV). Scout's tests also run in Scope's venv. If the root `.venv` is missing, create it
as the README's "Working on it" says (`python -m venv .venv`, then install `requirements.txt`). The test tools (pytest, httpx) are only in the root
`requirements.txt`, never in an app's own: those build the server images.

```bash
cd gear2429_web && ../.venv/Scripts/python -m pytest tests -q          # likewise portal2429_web, scout2429_web
cd scope2429_web && .venv/Scripts/python -m pytest tests -q
cd gear2429_web && ../.venv/Scripts/python -m pytest tests/test_pit.py -q -k battery   # one file / one test
ALLOW_NO_AUTH=1 python -m uvicorn gear_web.app:create_app --factory --reload --port 8020   # laptop only; portal: LOCAL_MODE=1
```

Run the app's whole test suite after every change and report the count. Tests use no network and made-up data.

Deploying needs the user's SSH on the server: give them the commands, never run them.

```bash
tools/pack.sh gear2429_web scout2429_web     # leaves out .env, data, venvs, vendors/, *.tgz
scp /tmp/team2429.tgz <user>@<server>:/tmp/  # then on the server: tar -xzf ..., docker compose up -d --build per app
```

## The server

Addresses, accounts and paths are in the git-ignored `NAS_NOTES.local.md`: read it before giving deploy commands.

- **Never edit live code on the server.** Change it in git, then deploy.
- **Never overwrite a server `.env`, and keep each at mode `600`:** other accounts can read the code folder.
- **Scope:** `docker compose --profile robots up -d --build`; without the profile the robot finder is not updated. The server's
  `.env` sets `COMPOSE_FILE` to add `docker-compose.gpu.yml`. `-f docker-compose.yml` alone silently puts the finder on the CPU.
- **The GPU is shared, and only the robot finder uses it** (rendering is on the CPU). Check `nvidia-smi` before long jobs.
- **Backups:** a new app's data folder must be added to the `for app in ...` line of the nightly `team2429-snapshot`, on the
  server and in its copy in `tools/`.

## How the code is laid out

- **Each app:** `<app>/<pkg>/app.py` has `create_app(settings=None, ...)`, a factory; `config.py` is a `Settings` dataclass read
  from the environment (`.env`). Dataclass defaults suit tests; `.env.example` holds the server's values with a comment for each.
- **Outside services are injected:** `create_app(..., http=fake)` (Scout), `pit_fetch=` (Gear's Pit2429). Tests pass fakes; never let a
  test reach the internet. Answers from Statbotics, TBA, match13 and Nexus are cached, and the last good answer is used when a
  service fails (`scout_web/sources.py` `_cached`, which also stops asking Statbotics for 5 minutes after a server error).
- **Data:** one SQLite file per app (Gear: `gear.db`, `skills.db`, `pit.db`, `make.db`), created and upgraded by the app on start: add a
  column in the store's upgrade step, never require a manual migration. New tables of Skill2429 / Pit2429 / Make2429 go in their own
  database, so a problem there cannot touch the inventory.
- **Sign-in:** one Cloudflare Access application, the portal's (`team`), covers all four sites, and its policies alone decide who
  gets in: the apps never keep their own allow-list of e-mails (no `EXTRA_EMAILS`), so a new site joins that application rather than
  getting one of its own. Every app checks Cloudflare Access's signed token itself (`cf_access.py` in Gear and Scout, `auth.py` in Scope,
  the portal's `app.py`); admins are `ADMIN_EMAILS`. Gear's routes get the person from `level_of(request)` and `who(request)`.
  Shared codes (`TEAM_CODE`, `ADMIN_CODE`, `SCOUT_CODE`) are only for running without Cloudflare.
- **Copied files:** `cf_access.py` (Gear, Scout), `roster.py` (portal, Scout, Scope) and `backup.py` (all four: the streamed
  zip, `key_ok`, `source_files`) are copies, because each app is its own Docker image. Change one, change the others to match.
- **Download everything:** the portal's `everything.py` builds one zip of every site: it fetches each site's backup over the
  private network with `BACKUP_KEY` (`backup.key_ok` refuses it through Cloudflare) and writes a README.md and a CLAUDE.md into it.
  A new table or data file in any app must show up in that app's backup, or it is missing from this download.
- **Names:** the team's one list of people is Skill2429's (in Gear); the others read it with `ROSTER_KEY` (`roster.py`).
- **Docker:** Gear, Scout and Scope build with the repo root as context (`context: ..`), so the folders stay side by side.

## Pages (front end)

- Plain JS in `static/`, one file per site (`app.js`, `skills.js`, `pit.js`...), no framework, no build. Colors are CSS variables
  with a dark mode; layouts must work at phone width (students use iPhones).
- **Every value put into HTML goes through `esc()`** (also inside `data-` attributes and SVG text). Tooltips set `textContent`.
- **Navigation:** each site's top row lists only its own pages, and every page starts with the `← Team2429` chip
  (`<a class="portal" href="https://team.frc2429.org">`) back to the portal. The portal is where people move between sites, so
  do not add links from one site's top row to another site.
- Charts are inline SVG (no library), one series in the accent color, our team (2429) labelled, a hover tooltip.
- To look at a page: run the app with `ALLOW_NO_AUTH=1` and a throw-away `data_dir`, then headless Chrome `--screenshot`, and
  open the picture. Stop such a server by its port (look up the PID listening on it); never kill processes broadly.

## Gear's built-in catalog

`gear_web/seed/catalog_*.json` load into every database on start (only missing parts are added and empty fields filled; a
changed file reloads by itself). `catalog_vendors.json` is generated: fetch with `docs/catalog_src/fetch_*.py` into
`docs/catalog_src/vendors/` (git-ignored), then `build_all.py vendors ../../gear_web/seed/catalog_vendors.json`. The fetchers
read only what each store's robots.txt allows (never `remote.php` on REV / goBILDA), one page every few seconds. Details:
[`docs/catalog_src/README.md`](gear2429_web/docs/catalog_src/README.md).

## Rules

- **Secrets only in `.env`** on the server: API keys (TBA, Nexus, match13), Cloudflare values, `ROSTER_KEY`, `BACKUP_KEY`. Never in code,
  tests, docs or `.env.example` (leave the value empty there). A key is used only on the server; the browser may learn only
  whether it is set.
- **No personal information in the repository:** no real people's e-mail addresses, names, phone numbers or home addresses (tests
  use `example.org` and made-up names), and no server address, user name or path (those live in the git-ignored
  `NAS_NOTES.local.md`). Commits are signed with the owner's GitHub noreply address, never a personal one.
- **Redaction stays on:** Gear blacks out phone numbers and street addresses in stored invoices; the roster has no phone numbers.
- **Names, not e-mails, on pages:** a page shows other people by name (first name, last initial; `stand_in()` when none is
  set), never by e-mail, and the JSON a page loads carries no other person's address. Only mentors see e-mails (roster,
  Skill2429's mentor page); everyone else's Skill2429 page gets aliases (`SkillStore.alias`).
- **Our own code:** Gearbox (FRC 1648; Skill Tree, pit app) is AGPL. Its ideas and Skill2429's tree-file layout are used, never its
  code.
- **Keep the READMEs true:** when a feature, setting or command changes, update that app's README (and the top README's map if it
  is affected) in the same change.
- **Git:** commit only when asked. Text files are LF in the repository (`.gitattributes`); keep a file's existing line endings.

## Working on Windows here

The shell is Git Bash on Windows. For edits that contain backslashes, regexes or quotes, write a small Python script to a file
and run it, rather than a heredoc or `sed`; check that each replacement matched exactly once (`assert s.count(old) == 1`).

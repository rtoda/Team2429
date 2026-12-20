# Team2429

The web apps of FRC Team 2429: a portal, a parts inventory, a skills tracker, a pit app, a scouting site and a
match-replay archive. They run in Docker on the team server and are reached through a Cloudflare Tunnel, so the server has no open
ports. Team members sign in once, with a one-time code e-mailed to their `@lacanadaengineeringclub.org` address (Cloudflare Access).

The robot code and the desktop tools are in the [FRC2429_2026](https://github.com/aesatchien/FRC2429_2026) repository. These apps
were moved out of its `gui/` folder into this one.

## The apps

| Folder | Site | Port | What it is |
|---|---|---|---|
| [`portal2429_web/`](portal2429_web) | [team.frc2429.org](https://team.frc2429.org) | 8030 | **Team2429 portal.** A tile for each site, the team roster, manuals, the Sim Playground, a Help page and an intro video |
| [`gear2429_web/`](gear2429_web) | [gear.frc2429.org](https://gear.frc2429.org) | 8020 | **Gear2429.** Parts and tools: bins, stock, wish list, orders, invoices, pit packing |
| (inside Gear) | [gear.frc2429.org/skills](https://gear.frc2429.org/skills) | 8020 | **Skill2429.** Each student's skills as trees that mentors sign off |
| (inside Gear) | [gear.frc2429.org/pit](https://gear.frc2429.org/pit) | 8020 | **Pit2429.** Batteries, pit checklists and a match monitor for events |
| (inside Gear) | [gear.frc2429.org/make](https://gear.frc2429.org/make) | 8020 | **Make2429.** Our own parts' numbers and revisions, and the requests to the shop |
| [`scout2429_web/`](scout2429_web) | [scout.frc2429.org](https://scout.frc2429.org) | 8010 | **Scout2429.** Match and pit scouting, match briefs, strategy and the pick list |
| [`scope2429_web/`](scope2429_web) | [scope.frc2429.org](https://scope.frc2429.org) | 8000 | **Scope2429 Web.** Match replays from the robot's logs, reports and MP4s |
| [`scope2429/`](scope2429) | | | A copy of the desktop Scope2429, which Scope2429 Web uses to read logs and draw the dashboard |
| [`tunnel2429/`](tunnel2429) | | | **The team's one Cloudflare Tunnel**: carries every site above to its container |
| [`tools/`](tools) | | | Scripts to pack the apps for the server and to refresh the `scope2429/` copy |

Each app is its own FastAPI program (Python 3.12) with a plain HTML / JavaScript front end and no build step. Each has its own
`README.md`, `.env.example`, `Dockerfile`, `docker-compose.yml`, `requirements.txt` and tests. The app's own README is the place
for its full feature list, settings and setup steps; this page is the map. One Cloudflare Tunnel ([`tunnel2429/`](tunnel2429))
reaches every app by its container name on a private Docker network, `team2429`; no app's port is open to the server's network (each
is published to the server itself only, for health checks).

### Team2429 portal

The front door, and the one place to move between sites: each site's top row lists only its own pages, with a **← Team2429**
button back to the portal. It shows one tile per site (the list is
[`portal_web/links.json`](portal2429_web/portal_web/links.json)), the team roster, a shelf of manuals (by category, several files per item) and the Sim Playground (simulators the team built, each a web page with a note, run in a
sandbox). Its `/help` page explains signing in and what each site is for, and plays a short intro video. `/help` is open
without a sign-in, so that a new student who cannot sign in yet can read it.

### Gear2429

The shop's and the pit's inventory, built to stop duplicate orders on a tight budget.

- **Bins and stock:** what is in each bin and how many are left, with printed QR labels that a phone scans.
- **Catalog:** about 7,900 parts, every product of WCP, REV, AndyMark and ThriftyBot (REV's tube lengths and plate sizes each
  with its own part number), filed in WCP's category tree. The scripts that build and refresh it are in
  [`docs/catalog_src/`](gear2429_web/docs/catalog_src).
- **Wish list and orders:** students add wishes; the mentor turns them into orders and tracks them to arrival. While someone
  types, the page shows anything similar that is already in stock, on order or wished for.
- **Invoices and receipts:** uploaded PDFs and photos are read on the server (PDF text, or OCR on the CPU), their line items
  are listed, and phone numbers and street addresses are blacked out in the stored file.
- **Inventory checks:** bins that have not been checked within the set interval are listed as due.

It keeps one SQLite file plus a folder of stored documents.

### Skill2429

Served by the Gear app at `/skills`, with its own database (`skills.db`) so that a problem there cannot touch the inventory.
Skills are arranged as trees → categories → skills; a mentor signs each one off. The tree file uses the same layout as
Gearbox's Skill Tree (FRC 1648), so teams can pass tree files to each other. Its list of people is also the team's one list
of names (see [Names](#how-they-fit-together)).

### Pit2429

Served by the Gear app at `/pit`, with its own database (`pit.db`). Batteries (charging, charged, next, in the robot, used, with QR
labels), the pit checklists with issues and archived runs, and a monitor of our next match: a countdown to queuing from Nexus
(frc.nexus) and results and rank from The Blue Alliance. Our own code; the idea follows Gearbox's pit app.

### Make2429

Served by the Gear app at `/make`, with its own database (`make.db`). The parts we cut, print or machine get part numbers from the
app (`27-INT-014`, season-subsystem-number) with a revision letter (A, B...), a process, a material and an Onshape link; anyone can
ask the shop to make some, and the shop board moves each request from requested to making, finishing and done, with comments.
Ideas from Chief Delphi threads on part numbering and shop tracking; our own code.

### Scout2429

Scouting for a team that can spare one or two people in the stands. Public data (Statbotics EPA, The Blue Alliance, match13)
does the counting, and scouts add judgement.

- **Super-scouting:** one scout watches a whole alliance and ranks its three robots; the rankings become ratings.
- **Defense from the data:** a regression over every played match finds the robots whose opponents score less than predicted.
- **Pit scouting:** a visit list and, for each team, the questions that team's own data raises.
- **Briefs, strategy and picks:** a card for each match, a plan for our next match, and a pick list with an
  alliance-selection simulation.
- **Bad venue wifi:** submissions are saved on the phone first and sent when there is signal, or handed to another phone by QR
  code.
- **Before an event:** until more than half the teams have an EPA this season, the Teams page shows last season's strength, with
  a strength histogram and a teleop vs auto chart. When Statbotics is down it falls back to The Blue Alliance and match13.

It keeps one SQLite file. An optional GPU worker ([`worker/`](scout2429_web/worker)) measures how robots play from the match
video; its pipeline is in place, but it still needs a trained robot detector and a field calibration for each event.

### Scope2429 Web

An archive of match logs. Upload a `.wpilog` (with its CTRE `.hoot` and the robot's console log) and the server builds the match
report and renders the dashboard as an MP4. Each match can be replayed in the browser next to its YouTube video, in sync.

- **Two lists:** anyone can add and change *Practice* logs; only admins can change *Important* ones.
- **Pit display** (`/pit`): a full-screen loop of the latest Important match, for a screen in the pit.
- **Battery report** (`/batteries`): compares every battery across the processed matches.
- **Match odds:** a forecast from match13 for each qualification and playoff match.

It is behind the team sign-in like the other sites (`REQUIRE_LOGIN`), and tells search engines not to index it. Its `/login`
path (the Admin button) has its own Cloudflare Access application for admins. A match waits until its `.wpilog`, `.hoot` and
console log are all uploaded (`REQUIRE_ALL_FILES`); the battery comes from the robot's console log (`BATTERY:` lines). Rendered
MP4s stay on the server.

### scope2429 (the desktop app's copy)

Scope2429 Web reuses the desktop app's log reader and dashboard renderer, so the site shows what the desktop app shows. The
desktop app lives in FRC2429_2026 (`gui/scope2429`); this folder is a copy, so that the web app builds from this repository
alone. **Do not edit it here.** Change it in FRC2429_2026 and run `tools/sync_scope2429.py`.
[`SYNCED_FROM.txt`](scope2429/SYNCED_FROM.txt) records which commit the copy came from.

## How they fit together

```
phone / laptop
      |
Cloudflare Access   one-time code by e-mail; one sign-in (1-month global session) covers every site
      |
Cloudflare Tunnel   one tunnel (tunnel2429/), dials out from the server, so the router needs no open ports
      |
team server (Docker network "team2429": the tunnel reaches each site by its container name)
  ├─ portal :8030 ─┐
  ├─ scout  :8010 ─┼─ read names from Gear over the server's network (ROSTER_URL + ROSTER_KEY);
  │               │  the portal's Download everything fetches each site's backup the same way (BACKUP_KEY)
  ├─ scope  :8000 ─┘
  └─ gear   :8020     holds the team's list of names (Skill2429's people)
```

- **Sign-in:** one Cloudflare Access application, the portal's (`team`), covers the portal, Gear (with Skill2429, Pit2429 and
  Make2429), Scout and Scope, with a 1-month session, so a code entered on any site opens every other site for a month. **Who gets
  in is decided only by its two policies** (`club members`: the club e-mail domain; `members and parents`: single addresses): to let
  a mentor in, add their address there, nothing else. Each app checks Cloudflare's signed token itself (`cf_access.py`, Scope's
  `auth.py`), so a request that reaches a port without going through Cloudflare proves nothing. Admins are
  listed by e-mail in each app's `.env` (`ADMIN_EMAILS`). The Cloudflare setup is described step by step in the
  [portal's README](portal2429_web/README.md).
- **Names:** the team's one list of people is Skill2429's, in Gear
  ([`gear_web/skills.py`](gear2429_web/gear_web/skills.py)): one name per sign-in e-mail, plus the roster details. The portal,
  Scout and Scope read it over the server's network with a shared `ROSTER_KEY` (`roster.py`). When the list cannot be read, a
  name falls back to a first name and last initial made from the e-mail (`stand_in()`), never the address.
- **Files shared by copying:** `cf_access.py` (Gear, Scout), `roster.py` (portal, Scout, Scope) and `backup.py` (all four) are copied into each app,
  because each app is its own Docker image. When you change one copy, change the others to match.
- **Docker builds:** Gear, Scout and Scope build with the repository root as the Docker context (`context: ..` in their
  `docker-compose.yml`), so the folders must stay side by side.
- **Logos:** [`portal2429_web/docs/make_logo.py`](portal2429_web/docs/make_logo.py) draws the team's blockhead logo in each
  site's color and writes every app's icons.
- **Guides and videos:** each app's `docs/` holds its PDF guides, its tutorial video and the scripts that build them.

## Working on it

The root [`requirements.txt`](requirements.txt) sets up one environment for the portal, Gear and Scout. Scope2429 Web pins an
older NumPy and OpenCV that cannot be installed next to Gear's, so it gets its own:

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt                 # .venv/bin/python on a Mac or Linux

python -m venv scope2429_web/.venv
scope2429_web/.venv/Scripts/python -m pip install -r scope2429_web/requirements.txt pytest httpx
```

Each app runs on a laptop with sign-in turned off. From the app's folder, with its environment active (bash syntax; on Windows
use Git Bash):

```bash
# portal2429_web
LOCAL_MODE=1 python -m uvicorn portal_web.app:create_app --factory --port 8030
# gear2429_web
ALLOW_NO_AUTH=1 python -m uvicorn gear_web.app:create_app --factory --reload --port 8020
# scout2429_web
ALLOW_NO_AUTH=1 EVENT_KEY=2027cacha python -m uvicorn scout_web.app:create_app --factory --port 8010
# scope2429_web
ALLOW_NO_AUTH=1 python -m uvicorn scope_web.app:create_app --factory --reload
```

`LOCAL_MODE` and `ALLOW_NO_AUTH` let anyone in. Use them only on a laptop, never on the server.

Tests run per app, need no network and use made-up data:

```bash
cd gear2429_web && python -m pytest tests -q
```

After the desktop Scope2429 changes in FRC2429_2026, refresh the copy, run Scope2429 Web's tests and commit:

```bash
python tools/sync_scope2429.py              # expects FRC2429_2026 next to this folder, or pass its path
cd scope2429_web && python -m pytest tests -q
```

## Putting it on the server

```bash
tools/pack.sh                               # every app, or: tools/pack.sh gear2429_web scout2429_web
scp /tmp/team2429.tgz <user>@<server>:/tmp/
```

Then on the server, in the code folder:

```bash
sudo tar -xzf /tmp/team2429.tgz
cd gear2429_web && sudo docker compose up -d --build      # and the same in each app that changed
```

`pack.sh` leaves out `.env`, data, virtual environments and large working files, so the server's settings and data are not
touched. Gear's database upgrades itself on start.

The first time, copy each app's `.env.example` to `.env` on the server and fill it in; the comments in the file explain every
setting. The settings that must agree between apps are:

| Setting | Where | Note |
|---|---|---|
| `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD` | every app | From the one Cloudflare Access application (`team`): the same in all four |
| `ADMIN_EMAILS` | portal, Gear, Scout, Scope | Admins, by e-mail |
| `ROSTER_KEY` | every app | The same long random value in all four |
| `BACKUP_KEY` | every app | Another long random value, the same in all four: the portal's **Download everything** fetches each site's backup with it (only inside the server, never through Cloudflare) |
| `ROSTER_URL` | portal, Scout, Scope | Gear on the private Docker network, not through Cloudflare: `http://gear:8020` |
| `TUNNEL_TOKEN` | `tunnel2429/` only | The Cloudflare Tunnel's token (never in an app's `.env`) |
| `TBA_AUTH_KEY` | Gear (Pit2429), Scout, Scope | The Blue Alliance read key; Gear also takes `NEXUS_API_KEY`, Scout and Scope `MATCH13_API_KEY` |

**Backups:** each app's data is one folder on the server (`DATA_PATH`): copy or snapshot it. On the team's server a nightly
script does that ([`tools/team2429-snapshot`](tools/team2429-snapshot) is a copy of it). For a copy of your own, a mentor
presses **Download everything** on the portal's home page: one zip of every site's data and code, with a `README.md` (what is in
it, how to put a site back) and a `CLAUDE.md` (the system, its conventions and every database's tables, for rebuilding or changing
the sites). Each site's folder in it holds that site's own backup zip: Gear's **Export everything**, Scout's and Scope's backups
(Scope's logs, without the rendered videos), each with its code in `source/`. It needs `BACKUP_KEY` in all four `.env` files; a
site without it is listed as left out. The zip holds the team's real data (names, e-mails, scouting notes, invoices): keep it
private.

## What is not in this repository

- **Secrets:** every `.env` is git-ignored. Never commit one.
- **Server addresses, users and paths:** see `NAS_NOTES.local.md` (git-ignored, `*.local.md`) on the admin's laptop.
- **Data:** databases, uploaded logs, invoices and rendered videos live on the server only.
- **Large files that are rebuilt or fetched again:** downloaded vendor catalogs, video build folders, the worker's training
  dataset and model weights.

Text files are kept with LF line endings ([`.gitattributes`](.gitattributes)), because the Linux containers and shell scripts
need them.

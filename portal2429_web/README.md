# Team2429 portal

`team.frc2429.org`: one page with a tile for each team site (Gear2429, Skill2429, Pit2429, Make2429, Scout2429, Scope2429), plus the team
roster, the manuals shelf and the Sim Playground. It is the one place to move between sites: each site's top row lists only its own
pages, with a **← Team2429** button back here (the portal's own Help, Roster, Manuals and Sim Playground pages have it too). Team members sign in
with a one-time code sent to their **@lacanadaengineeringclub.org** address, through Cloudflare Access. One sign-in covers every
team site (see "One sign-in for every site" below).

The app checks Cloudflare's signed token itself as well. A request that skipped Cloudflare (someone on the server's network going
straight to port 8030) gets "Not signed in". Who may sign in at all is decided only by the Access application's policies (below).

## 1. Cloudflare Access (once, in the Cloudflare dashboard)

**Zero Trust → Settings → Authentication → Login methods:** make sure **One-time PIN** is there (it is by default).

**Zero Trust → Access → Applications → Add an application → Self-hosted:**

- Name: `team`. Session duration: **1 month** (scouting phones must not be signed out mid-event).
- Public hostnames: `team.frc2429.org`, `gear.frc2429.org` (Skill2429, Pit2429 and Make2429 are its `/skills`, `/pit` and
  `/make`), `scout.frc2429.org`, `scope.frc2429.org`. This is the team's **only** sign-in application: no site has one of its own,
  and its policies are the one list of who gets in (the sites check only that Cloudflare signed the request).
- Login methods: **One-time PIN** only. Turn off "Instant Auth" choices you do not use.

Policies, in this order:

| Policy | Action | Rule |
|---|---|---|
| `open paths` | **Bypass** | Include → Everyone. Then give this policy its own path-limited application (below). |
| `club members` | **Allow** | Include → **Emails ending in** `@lacanadaengineeringclub.org` |
| `members and parents` | **Allow** | Include → **Emails** → each address that has no club e-mail |

A Bypass policy applies to a whole application, so make a **second** self-hosted application named `team open paths` with
these public hostnames and paths, and only the Bypass policy:

- `team.frc2429.org/apple-touch-icon.png` (iOS fetches the home-screen icon without the sign-in cookie)
- `team.frc2429.org/healthz`
- `team.frc2429.org/help` (the Help page and its video: a new student who cannot sign in yet has to be able to open it;
  the path covers `/help/intro.mp4` and `/help/intro.vtt` too)

Then open the `team` application's **Overview** and copy the **Application Audience (AUD) Tag**, and note your team domain
(`<team>.cloudflareaccess.com`). Both go into `.env`.

**One sign-in for every site.** All four sites are in this one application, and **Access controls → Access settings → global
session duration** is 1 month, so a code entered on any site opens the others. Once a month the first site opened asks for a code
again. **To let someone in** (a mentor or parent without a club address): add their address to `members and parents`. Nothing
else, no `.env`.

**Networks → Tunnels → the team's tunnel → Public hostnames → Add:** `team.frc2429.org` → `http://portal:8030`. The tunnel is
[`tunnel2429/`](../tunnel2429) (one for every site); it reaches the portal by its container name on the `team2429` Docker network.

## 2. The server

```
docker network create team2429          once per server (the network the team's tunnel reaches every site on)
cp .env.example .env        then fill in CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD
docker compose up -d --build
```

Copying a new version up works like the other apps: pack the folder (without `.env`), copy it to the server, unpack it in
`/path/to/code`, and run `docker compose up -d --build` in `portal2429_web`.

## Tiles

`portal_web/links.json`: the team's sites, each with a name, an address, a color and one line. They are shown A to Z whatever the order
in the file. Edit it and rebuild, or mount your own copy (see `docker-compose.yml`) and restart.

Skill2429, Pit2429 and Make2429 are tiles of their own, though all three are served by Gear2429 (`gear.frc2429.org/skills`, `/pit`,
`/make`).

**Team Roster**, **Manuals** and **Sim Playground** always make a row of their own under the sites: they are pages of this app
(`BUILTIN_TILES` in `portal_web/app.py`), so a mounted `links.json` cannot leave them out.

## Manuals (`/manuals`)

A shelf of manuals for the team's tools, parts and gear, **by category**. Each **item** has a title, one category, a short note, and
any number of files: the manual, its tutorial video, its slides, a text file of settings.

- **Finding one:** the shelf is a tree at the top of the page. Each category is a colored row with its count, closed until tapped
  (**Open all** / **Close all** do every row); inside, one line per item (its title and the kinds of file it holds), A to Z. Tapping an
  item opens it: its note, its files (click one to read it; PDFs, videos and photos open in the browser) with **Download**, and who
  added it when. The search box (title, note, file names, who added it) opens every category with a match. Links can be shared:
  `/manuals?q=bandsaw` opens the page searched, `/manuals#m-<id>` opens that item.
- **Adding:** below the shelf, anyone signed in fills in the title, picks a category, types a note and drops the files on the box (or
  presses **choose files**): all the files dropped together become one item (no title: the first file's name), which then shows open
  in the tree.
- **Changing:** inside an opened item, whoever added it and any mentor see **Add files**, **Edit** (title, category, note),
  **Delete**, and a **×** on each file (removing the last file deletes the item); nobody else sees these buttons. A mentor also sees
  **Export everything (zip)** at the bottom.
- **Categories:** the trees of Skill2429 (Safety, Build, Design, Electrical, Programming, Competition, Team), so a manual sits where
  its skills are learned, plus Other; the game manual and rules go in Competition. They are a fixed copy of Skill2429's starter trees
  (`CATEGORIES` in `portal_web/manuals.py`; change them there): editing the trees in Skill2429 does not change the shelf. Their colors
  are `COLORS` in `static/manuals.js` (a category missing there is grey). An item filed under an earlier category name (Shop Tools &
  Machines, Game & Rules...) moves to its tree the first time it is read (`RENAMED`); one under a name nobody knows shows under Other
  until someone files it again.
- **Older manuals:** a manual from before items held several files (one file per entry) becomes a one-file item in **Other**, titled
  after its file, the first time the app reads it (on start, or after unpacking an old export); its old link still opens its file.

- **Kinds taken:** pdf, mp4/m4v/mov/webm, png/jpg/gif/webp, txt, csv, md, doc(x), xls(x), ppt(x), zip. Each is checked by its first
  bytes and sent back as the type its extension says, never as the uploader claimed; nothing that can run script in the page (html,
  svg, js) is taken. The same file twice is refused, in any item ("already here as ... in ...").
- **Size:** `MANUALS_MAX_MB` (default 100). Cloudflare refuses uploads over 100 MB on its free plan, so a bigger number only works over
  Tailscale. An upload is written to disk as it arrives, so a big video never sits in memory. `MIN_FREE_GB` (default 1) stops uploads
  when the disk is nearly full.
- **Where it lives:** the folder `MANUALS_PATH` in `.env`, mounted as `/data` in the container; the shelf is its `manuals/` folder:
  `files/<id>/<file>` (an item's files share its folder) and `meta/<id>.json` (title, category, note, who, when, and each file's
  name, size and checksum). **Make that folder a dataset that user 1000 can write to
  before the first start**, or Docker creates it owned by root and every upload fails with 500.
- **Mentors:** "mentor" is whoever Gear2429's roster says is one (the same list as the roster page), checked by asking Gear, plus
  anyone in `ADMIN_EMAILS` (who keep these rights even when Gear cannot be reached).
  **Export everything** downloads one zip: every item's files, its `.json` and an `index.json`, with a README inside. To rebuild the shelf,
  unpack the zip into the `manuals/` folder of the data folder; nothing needs restarting. Snapshotting the `MANUALS_PATH` dataset
  does the same job.

On the NAS (first time only): create the dataset, make it writable by user 1000, add `MANUALS_PATH=/mnt/<pool>/<dataset>` to `.env`,
then update as usual (`tar` the folder without `.env` and `data`, copy it up, `docker compose up -d --build`).

## Sim Playground (`/sims`)

Simulators the team has built, each a single standalone web page (a Claude artifact saved as an `.html` file is exactly that). Anyone
signed in drops `.html` files on the box (or chooses them); each waits under **Ready to add** with a note box of its own (what it
simulates, how to use it; **a note is required**), and nothing is sent until **Add to playground**, which then says what was added (or
why not). Each shows as a card with the page's own title, the note, and who added it when. **Open** runs it in a new tab; **Download** saves the file.
Whoever added a simulator, and any mentor or admin, can edit its note or delete it (an obsolete or inappropriate one). A mentor also
sees **Export everything (zip)**.

- **The sandbox:** a simulator is a page that runs its own script, so it is never served as part of this site. `/sims/run/<id>` sends it
  with a `Content-Security-Policy: sandbox` (scripts, forms, pop-ups and downloads allowed, **not** `allow-same-origin`): it runs in an
  origin of its own, so it cannot read anyone's sign-in cookie, the portal's pages or the team sites' data, nor send anything to them as
  the viewer. It can still load libraries from the internet (a CDN), as artifacts do. The cost: no browser storage, so a simulator that
  saves settings with `localStorage` forgets them (most artifacts already cope with that).
- **Taken:** `.html` / `.htm` that is text with an HTML tag in its first 64 KB. `SIMS_MAX_MB` (default 20).
- **Copies:** the same file twice is *not* refused (two people often save the same artifact): both are kept, and each card says
  "Same file as ..." until a mentor or admin deletes the one not needed. (The manuals shelf still refuses copies.)
- **Where it lives:** the same data folder as the manuals, in `sims/` (`files/<id>/<file>`, `meta/<id>.json`); the export rebuilds it
  the same way (unpack into `sims/`).

## Team roster (`/roster`)

Everyone's name, Slack display name (shown with an `@`; spaces are fine) and interest, and for leaders their role and which trees they sign off. You edit your own; mentors edit anyone's. No phone numbers.
Team e-mail addresses show only to mentors (a student sees their own in Edit mine). Pages across the sites name people the
same way: who added a manual or a simulator shows by name, and the data sent to the page carries no e-mail address.
The list itself is Skill2429's people, in Gear2429; this page reads and edits it there with `ROSTER_KEY`.

## Download everything (mentors)

The home page shows mentors (Gear's list, or `ADMIN_EMAILS`) a **Download everything** button: one zip, sent while it is made, of

- `README.md`: what is inside, what came through from each site, how to put a site back
- `CLAUDE.md`: the system, its conventions, where each site's code is, and the tables of every database in the download (read from
  the databases themselves), for whoever rebuilds or changes the sites, a developer or an AI coding assistant
- `portal/`: the tiles (`links.json`), the Manuals shelf and the Sim Playground as their folders hold them, and the portal's code
- `gear/`, `scout/`, `scope/`: each site's own backup zip (Gear's Export everything; Scout's backup; Scope's logs without the
  rendered videos), each with its code in `source/`

The portal fetches them over the private Docker network with `BACKUP_KEY` (the same value in every site's `.env`; each site refuses
it on a request that came through Cloudflare). `BACKUP_GEAR_URL`, `BACKUP_SCOUT_URL` and `BACKUP_SCOPE_URL` default to
`http://gear:8020`, `http://scout:8010` and `http://scope:8000`. A site that cannot be reached, or refuses the key, is listed in
the README as left out, and the rest still come. Code: `portal_web/everything.py`.

## A new site behind the same sign-in

Add the site's hostname to the `team` application (and its `/apple-touch-icon.png` and `/healthz` to the open-paths one), give
the app a `cf_access.py` like Gear's and Scout's so it checks the token itself, and add a tile to `links.json`.

## Laptop preview and tests

```
LOCAL_MODE=1 python -m uvicorn portal_web.app:create_app --factory --port 8030      (anyone sees the page; never on the server)
python -m pytest tests -q
```

## Help page and intro video

`/help` explains signing in, what to do when it fails, and what each site is for, and plays a short intro video
(`static/team2429_intro.mp4`, captions `.vtt`). It is open without a sign-in, so it must never show anything private.
`docs/make_portal_video.py` rebuilds the video (under 3 minutes; it uses the tools and demo server of Gear2429's tutorial in
`gear2429_web/docs/video_src`). The four descriptions on the page are `APP_NOTES` in `portal_web/app.py`.

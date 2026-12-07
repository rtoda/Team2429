# Scout2429: scouting for a team with few scouters

A phone-first scouting site for 2429 that runs on the team server next to scope2429_web. It is built for a team that can spare one or two
people in the stands, not twelve. The idea, taken from Chief Delphi's low-manpower threads (1792 dropped fuel counting, and the advice for
small teams is "public data plus a few qualitative notes"): **let the data count, and let people judge.**

## What makes it different from a usual scouting app

1. **No one counts fuel.** Statbotics' EPA breakdown already gives every team's fuel per hub shift, auto and tower points, from match
   one, for every team at the event. Scouters never tally balls.
2. **Defense from the data.** If opponents keep scoring less than their pre-match EPAs predicted when a certain robot is on the other
   alliance, that robot is suppressing them. A ridge regression over every played match turns this into "points per match taken off
   opponents". At 2026 Glendale it flags 1148, 6995, 7323 and 6000. Scouts confirm defenders; they don't have to find them.
   (In REBUILT a robot that hoards the shared fuel also suppresses opponents. That is still worth knowing.)
3. **Super-scouting: one person watches three robots.** Instead of one form per robot, a scouter watches a whole alliance, ranks its
   robots 1-2-3 on driving, defense and feeding, and taps a few facts per robot (role, climb, broke down). Rankings from many matches and
   scouters become ratings with a Bradley–Terry model, so different scouters' habits wash out.
4. **A plan for where to look.** The Plan page points each scouter at the alliance worth watching in each upcoming match: strong robots
   we know least about, robots in our next matches counting double.
5. **Every score shows its evidence.** Role scores (offense, auto, climb, feed, defense, driving) are event percentiles blended from
   EPA, scouting, super-scout ratings, the data defense model, pit visits, TBA's per-robot climb, and video analysis. The dots in the
   table show how many sources stand behind each number.
6. **The pick list knows what we need and who'll be gone.** Weights are adjustable, and "Complement 2429" raises the weight of roles
   our own robot is weak at. An alliance-selection simulation (400 runs, other captains picking by EPA with disagreement) shows how
   likely each team is to still be available at our pick, and, if we are not a captain, who is likely to pick us.
7. **Match briefs.** For any match: both alliances' role scores, Statbotics and match13 odds, ranking-point odds, and plain notes ("6036
   carries 57% of their fuel EPA: worth a defender during their active shift").
8. **Works on bad venue wifi.** Submissions are saved on the phone first (IndexedDB, room for hundreds of pit photos) and sent when
   there is signal; a failed save is reported on the spot, and a submission the server refuses is kept ("not sent"), never dropped.
   Pages and data are cached by a service worker; the server falls back to the last good TBA/Statbotics answer when the venue's uplink
   drops.
9. **Hand-over without signal.** Settings > On this phone > *Hand over by QR* shows a phone's waiting submissions as QR codes (compressed,
   cycling through parts when there are many; 40 forms fit in about 3); the scouting lead's phone scans them under *Receive*, queues them
   and sends them with its own code, under the scout's name. Scanning twice adds nothing. Photos are too big for QR: *Save as file* carries
   everything, for AirDrop / Nearby Share. QR drawing: `static/qrcode.js` (qrcode-generator, MIT); reading: `static/jsQR.js` (Apache-2.0,
   the same copy as gear2429_web) or the browser's own BarcodeDetector.
10. **Before an event, and when Statbotics is down.** Until more than half of an event's teams have an EPA this season, the Teams
   page shows each team's strength from the season before (Statbotics' season EPA, or The Blue Alliance's best event OPR when
   Statbotics is down), marked as last season's and kept out of this season's role scores. When Statbotics does not answer, the site
   shows the event from The Blue Alliance plus match13's expected points instead, with a banner, and leaves Statbotics alone for
   5 minutes rather than waiting on it at every page.
11. **Shares with allies.** Export JSON, and import another team's export (their scouters are stored as `<team>:<name>`). That's a
   scouting alliance without a shared server.

## Pages

| Page | For |
|---|---|
| Teams | every team: EPA, trend vs the field, six role scores with evidence dots, flags (rising, suppresses opponents, broke down, failed climbs); above the list, a histogram of team strength and a teleop vs auto scatter, with 2429 marked |
| Team | one team: role bars with sources, EPA breakdown by hub shift, our scouting summary and notes, pit, video metrics, matches with video links |
| Matches / brief | schedule (ours only, or all) → per-match strategy card |
| Plan | where to send 1–6 scouters for the next N matches |
| Scout | the form: whole alliance (super-scout) or one robot; generated from `scoring.SCOUT_FIELDS` |
| Pit | for younger pit scouts: a visit list (our next partners first, then pick-list teams; busy teams marked "come back after Qx"; "I'm on it" so two scouts don't double up), and per team a "say this" script, a robot photo, the questions that team's own data raises (a climb claimed but never seen, a breakdown our scouts saw, a flaky auto, a big EPA jump, "would you defend in the playoffs?"), then the tap-only standard form. Answers feed the Strategy page (auto lanes, roles they'll play) and "pit vs field" flags on Teams / Picks. Logic: [scout_web/pitplan.py](scout_web/pitplan.py) |
| Picks | weights, complement toggle, ranked list with DNP / taken / notes, alliance-selection forecast |
| Strategy | the plan for our next match, for the queue on an iPad or phone: best shoot / feed / defend split (all 19 tried, tap to compare), each partner's auto reliability and best start lane, climb-or-keep-scoring per robot, opponent threats, "copy plan as text". Model: [scout_web/strategy.py](scout_web/strategy.py) |
| Crew | the scouting crew: roster, the rotation (who watches what in each match), each scout's accuracy against TBA and their weight |
| Settings | event, our team, your name, the team code, CSV / JSON export, import, data-source check |

## Running a crew (4 scouts)

With a roster on the Crew page every qualification match in the window (default: the first 80%) gets one scout on red, one on blue
(every robot, every match), the rest following one robot each (strong robots and our next opponents/partners, chosen automatically),
and one on break. Slots shift every few matches, so everyone works both colours and rests. Scouts just open Scout: their assignment is
filled in. Every robot's climb is checked against TBA's per-robot `endGameTower` / `autoTower`, which gives each scout an accuracy and
a weight (0.25-1) that scales their entries in the averages and the super-scout rankings. Logic: [scout_web/crew.py](scout_web/crew.py).

## Guides

[docs/Scout2429_Scout_Guide.pdf](docs/Scout2429_Scout_Guide.pdf) (4 pages, for scouts) and
[docs/Scout2429_Admin_Guide.pdf](docs/Scout2429_Admin_Guide.pdf) (9 pages, for the scouting / strategy lead). Sources are in `docs/src`;
rebuild by printing each HTML file to PDF from Edge or Chrome (headless: `msedge --headless=new --no-pdf-header-footer
--print-to-pdf=out.pdf file:///.../scout_guide.html`). The screenshots are from 2026cagle with a seeded demo crew.

## A new season

Edit the top of [scout_web/scoring.py](scout_web/scoring.py) only: `SCOUT_FIELDS`, `RANK_CATEGORIES`, `PIT_FIELDS` and `ROLE_SOURCES`
(which EPA breakdown field means what; Statbotics names them per game: `auto_fuel`, `first_shift_fuel`, `endgame_tower`…). The forms,
the tables and the API follow. Also check `EPA_FLOOR` (noise floors) and the brief's tips in `brief()`.

## Run it

The default event is `EVENT_KEY` in `.env` (2027: `2027cacha`, then `2027caasv`); any other can be picked in Settings.

Laptop (uses the scope2429_web virtualenv, which already has FastAPI):

```bash
cd scout2429_web
ALLOW_NO_AUTH=1 EVENT_KEY=2027cacha ../scope2429_web/.venv/Scripts/python -m uvicorn scout_web.app:create_app --factory --port 8010
# http://localhost:8010
```

Tests (synthetic event, no network):

```bash
../scope2429_web/.venv/Scripts/python -m pytest tests -q -p no:cacheprovider
```

NAS: copy `.env.example` to `.env` and fill it in (its comments explain each setting: Cloudflare sign-in, `ADMIN_EMAILS`,
`EVENT_KEY`, `TBA_AUTH_KEY`, `MATCH13_API_KEY`, `ROSTER_URL` / `ROSTER_KEY`), then from this folder `docker compose up -d --build` (once per server first: `docker network create team2429`). Port 8010 is open to
the server itself only; `SCOUT_BIND=0.0.0.0` in `.env` opens it to the network (over Tailscale, say).

The team's address is **https://scout.frc2429.org**: a public hostname on the team's Cloudflare Tunnel, [`tunnel2429/`](../tunnel2429) (Zero Trust > Networks >
Tunnels > the tunnel > Public Hostname: `scout` . `frc2429.org`, service `HTTP` `scout:8010`), behind the team's
Cloudflare Access sign-in. Without Cloudflare sign-in it needs `SCOUT_CODE` set: otherwise anyone who finds the address can read
the pick list. Ten wrong codes from one address in ten minutes block that address
for ten minutes. HTTPS also turns on the offline mode (the service worker), which browsers refuse over plain http.

GPU worker: see [worker/README.md](worker/README.md). The pipeline and metrics are in place; a robot detector still has to be trained.

## Access

- **Cloudflare sign-in** (on the server): people sign in with their club e-mail, the same sign-in as the portal; admins are
  `ADMIN_EMAILS`. `ADMIN_CODE` is then only the GPU video worker's key.
- **Without Cloudflare** (a laptop, or Tailscale only): `SCOUT_CODE` (each phone, typed once in Settings) to read and submit;
  `ADMIN_CODE` (strategy lead, video worker) to change the pick list, delete, import and post video metrics.

## Data

One SQLite file, `DATA_DIR/scout.db`: scouting, pit, video metrics, the pick list, and the cache of TBA / Statbotics / match13 answers.
Back it up by copying the file, or with the admin's backup zip (`/api/backup.zip`: `scout.db`, the robot photos and a JSON copy).
The portal's **Download everything** includes that zip with the code in `source/`, fetched with `BACKUP_KEY` over the server's
private network only.

## Not verified yet

- TBA's component-OPR field names for last season's auto / teleop split (used only when Statbotics is down): the code takes the
  fields whose names say auto / teleop points, preferring a "total" one; checked against made-up data only.
- TBA's 2026 per-robot field names: the parser matches any `...Robot1/2/3` field with tower/climb/endgame in the name, but no TBA key
  was available to check a real 2026 answer.
- match13 per-match calls are written like scope2429_web's, but not run here (no key in this environment).
- The video worker's detection, OCR and field-mapping stages have not run on real video. See worker/README.md.
- The Plan page was only tested on a synthetic event, since every real 2026 event is over. Try it on a week-0 event before relying on it.

# Scope2429 Web

A website and archive (behind the team sign-in: anyone not signed in is sent to `/login`, set `REQUIRE_LOGIN=0` for the old open site) for Scope2429 match logs: upload a `.wpilog` (with its CTRE `.hoot` and the robot's console log), and it
becomes a row in a newest-first table with the match report and the rendered dashboard video; open it to replay the dashboard, and link the
match's YouTube video so it plays in sync. It reuses the desktop app's own log reader and dashboard renderer
(`scope2429/` next to this folder: a copy of FRC2429_2026's `gui/scope2429`, refreshed by `tools/sync_scope2429.py`), so what you see here is what Scope2429 shows.

It can be embedded in the team website with an `<iframe>`.

## How it is hosted

```
browser --> Cloudflare (Access e-mail login) --> Cloudflare Tunnel --> cloudflared (tunnel2429/) --> scope container (this app) --> /data on the NAS
```

- The site runs in Docker on the team server. The tunnel dials **out**, so the router needs no open ports.
- The site is behind the team sign-in: the portal's Cloudflare Access application (`team`) covers `scope.frc2429.org` like the other
  sites, so one code on any team site opens Scope too (`REQUIRE_LOGIN=1` also turns away anything that skipped Cloudflare). Every signed-in member can look at every match and add or change Practice logs; the **Admin** button (top right)
  is for `ADMIN_EMAILS`. The app checks Cloudflare's signed token itself and then gives the browser its own signed session cookie
  (30 days for members and admins, like the Cloudflare Access session), so a typed-in header proves nothing. Every answer carries
  `X-Robots-Tag: noindex` and `/robots.txt` turns search engines away.
- Cost: a domain name (about $10/year). Tunnel and Access (up to 50 users) are free at team scale.

## Setup

1. **Domain.** Put a domain on Cloudflare (register one there or move DNS). Example: `yourteam.org`.
2. **Tunnel.** The team's one tunnel is [`tunnel2429/`](../tunnel2429) (its README sets it up; its `.env` holds the token). Add a
   public hostname to it, for example `scope.yourteam.org`, service `HTTP`, URL `scope:8000`.
3. **Access.** Add `scope.yourteam.org` (no path) to the portal's Access application `team` (see portal2429_web's README); make no
   application of Scope's own. Add `scope.yourteam.org/apple-touch-icon.png` and `/healthz` to `team open paths`. Put that
   application's **AUD tag** and your **team domain** (the `<team>` of `<team>.cloudflareaccess.com`) in `.env`, the same as the other
   sites. Who gets in is the application's policies; who is an admin is the app's `ADMIN_EMAILS`.
4. **NAS.** Create a dataset for the data. The container runs as user `1000`, so that user must be able to write to it
   (or change `user:` in `docker-compose.yml`).
5. **Configure.** `cp .env.example .env` and fill it in (`CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD`, `DATA_PATH`,
   `FRAME_ANCESTORS`). `.env` holds secrets and is git-ignored.
7. **Run.** Once per server `docker network create team2429`; then from this folder `docker compose up -d --build`. Then open
   `https://scope.yourteam.org`.

To update: `git pull` and `docker compose up -d --build`. To back up: copy the `DATA_PATH` dataset (logs and metadata; the MP4s can be
re-rendered).

Without Cloudflare Access you can set `ADMIN_PASSWORD` instead (`TEAM_PASSWORD` still works as the same thing). The server refuses to start with no admin
sign-in configured, unless `ALLOW_NO_AUTH=1` (local development only: everyone is an admin).

## Admins and visitors

**Visitors** (nobody signed in) can open every match, replay it, read the report and watch the MP4, and can add, process, change and delete
**Practice** logs. The server limits a visitor to `UPLOAD_LIMIT_PER_HOUR` uploads per hour from one address (default 20; 0 = no limit).

**Admins** press **Admin** at the top right of any page, which opens `/login`: an address Cloudflare Access has signed in that is
listed in `ADMIN_EMAILS` (comma-separated) becomes an admin; the button then shows the address and **Log out**. Log out ends the app's
session and the Cloudflare Access one, so the next sign-in asks for a new PIN. An address that gets through Access but is not listed is
just a visitor. An admin can also change or delete Important logs (and their report, MP4, hoot and console files), promote and demote,
and upload a match clip. The admin session is a signed cookie; its key is `SESSION_SECRET` or, when empty, a random key kept in the data
folder (`.session_key`), so a restart does not sign anyone out.

**Backups:** an admin downloads `/api/backup.zip?what=meta|logs|all` (the match details; plus the uploaded logs; plus the reports and
MP4s), laid out like the data folder. The portal's **Download everything** includes the `logs` backup with the code in `source/`,
fetched with `BACKUP_KEY` (the same value as in the portal's `.env`) over the server's private network only.

Password mode (no Cloudflare): set `ADMIN_PASSWORD`; the **Admin** button asks the browser for it (HTTP Basic). Browsers cannot forget a Basic
password on demand, so **Log out** there is best effort.

## Limits that protect the server

The site takes files from every signed-in member (and from anyone if `REQUIRE_LOGIN=0`), so it limits what a visitor can use up. Each is a setting in `.env`:

| Setting | Default | What it does |
|---|---|---|
| `UPLOAD_LIMIT_PER_HOUR` | 20 | Robot logs one visitor may upload per hour |
| `ATTACH_LIMIT_PER_HOUR` | 60 | `.hoot` and console files one visitor may add to matches per hour |
| `MIN_FREE_GB` | 2 | Uploads and video downloads are refused (answer 507, for admins too) when the data disk has less free |
| `CONSOLE_MAX_MB` | 20 | Largest console log taken |
| `HOOT_TIMEOUT_S` | 600 | owlet is stopped after this long on one hoot file, so one bad file cannot stall the queue |

Admins are not rate-limited. A match holds at most 4 hoot files and 4 console logs. A YouTube video longer than 14 hours (a whole
day of an event's stream, with room) or one that is still live is not downloaded; that limit is `MAX_VIDEO_HOURS` in the desktop
app's `helpers/core.py`. The server's secrets are removed from its environment once they are read, so owlet, ffmpeg and the other
programs it starts on uploaded files are not handed them, and the tunnel's token is not in this app at all (it is `tunnel2429/`'s; an old `.env` that still holds it is blanked for the
container).

## Two lists: Important and Practice

Every match is **Practice** or **Important** (tabs above the table). Anyone can upload, process, re-render and delete a *Practice* log.
An *Important* log (real matches, kept shop practices), with its report, MP4, hoot and console files, can only be changed or deleted by an admin;
everyone can still open and replay it. Uploads always start as Practice (unless an admin files one as Important); an admin promotes or demotes with
the **Promote / Demote** button in the table or the list selector on the match page. A log from before this feature has no tier and counts as Important.

**Other robots on the field:** the replay and the MP4 can show every robot's team number and its last 2 seconds of movement on the dashboard's
field. **Find the other robots** on the match page asks the robot finder, a separate program on the server
([`scope2429_robots/`](../scope2429_robots/README.md)), to find them in the match video. Render the MP4 again afterwards. The button is only there
while that program runs. The models it uses are AGPL-3.0, so nothing of it is in this site, which only gets positions. An admin can also
upload a `.robots.json` made with the desktop Scope2429; a file made from another robot log is refused.

**Match clip (admins):** for a match with no video of its own on TBA / YouTube (for example Q13 at SoCal Showdown), cut the clip with the desktop
Scope2429 and upload it from the match page (Admin card > Upload match clip). Render and Auto-sync then use it instead of a YouTube download,
with the match start offset from the page.

## Pit display (`/pit`)

A full-screen, looping view of the latest **Important** match, for a screen in the pit (a Raspberry Pi 4 running Chromium works). "Latest" is by
the time the match was played (the log's time), not when its video was rendered, and the sound is on by default (a browser that blocks autoplay
with sound starts muted and unmutes on the first touch; the kiosk flag below avoids that).
Every minute it asks `/api/pit` (a few hundred bytes) for the last 10 processed Important matches; a match later than any seen starts after the current loop.
Each video is downloaded once (`/api/logs/<id>/video?local=1`) and kept in the browser's Cache Storage, so looping, reloading and rebooting cost no
bandwidth and it keeps playing if the internet drops. Touch, move the mouse or press a key for the 10 buttons (keys 1 to 9 and 0 also work); a
match picked from the buttons plays until a new match is processed or 3 minutes pass, then the display goes back to the newest. Cache Storage needs
https (the site's address) or `localhost`; over plain http the display streams the video instead of keeping a copy.

On the Pi, start it at login (Raspberry Pi OS desktop), for example in `~/.config/autostart/pit.desktop`:

```
[Desktop Entry]
Type=Application
Name=Scope2429 pit display
Exec=chromium-browser --kiosk --noerrdialogs --disable-infobars --autoplay-policy=no-user-gesture-required https://scope.yourteam.org/pit
```

## Match odds (match13.com)

Set `MATCH13_API_KEY` (a key from match13.com/account) and each qualification / playoff match gets a forecast from match13: the alliances (from The
Blue Alliance), predicted score, win chance, ranking-point odds and each robot's xP. It shows as an **Odds** column in the archive and a **Match odds**
card on the match page (**Refresh odds** asks again). It is fetched once after upload; the key never reaches the browser. Practice matches have no forecast.
Without `TBA_AUTH_KEY` the robots are listed without their alliance.

## Batteries

Each match page has a **Battery in the robot** box (Details card). Type or pick the battery's id (2026-A ... 2026-I are offered; a new id
typed on one log is offered on the others). Leave it empty when nobody wrote it down: nothing is ever guessed. Saving rebuilds the report,
whose **Battery** section gives the lowest voltage, the time below 9 V / 8 V / the brownout level (6.75 V), the voltage at 150 A from a
voltage-current fit (so a hard match does not make a battery look worse), resting voltage before and after, peak and RMS current, and, for
logs whose CTRE hoot has the drive Krakens at 100 Hz (from 2026-10-25), the step-response internal resistance. Re-render the MP4 to show
the battery and its numbers in the dashboard's PDH panel. **Battery report** (top of the archive, `/batteries`) compares every processed
match: resistance per battery against the fleet median, voltage at 150 A, lowest voltage against RMS current, resting voltage. Logs
processed before this existed get their numbers in the background the first time the page is opened.

## Embedding in the team website

```html
<iframe src="https://scope.yourteam.org/?embed=1" width="100%" height="800" style="border:0"></iframe>
<!-- one match: -->
<iframe src="https://scope.yourteam.org/view/<match id>?embed=1" width="100%" height="800" style="border:0"></iframe>
```

- Put the site that hosts the iframe in `FRAME_ANCESTORS` (space separated). Only those sites may embed it.
- Embed from a site on the **same parent domain** (`www.yourteam.org` showing `scope.yourteam.org`). Browsers block third-party
  cookies, so a different parent domain (for example a Google Sites page) may show the Cloudflare login inside the frame and fail.
- Visitors need no login (only the Admin button does), so the frame can show the site as it is.

## Using it

- **The archive** (home page) lists every match, newest first, with links to its report, its rendered video and its YouTube video. Search
  it or filter by event. Rows update on their own while a video is being made.
- **Upload** a `.wpilog` on the home page, with its CTRE `.hoot` and the robot's `console_*.log`: all three are on the SystemCore's USB drive in one folder, so select them together. The home page names whichever is missing, and the match is processed only when all three are here (`REQUIRE_ALL_FILES=0` turns this off; **Process anyway** on a match skips a file that does not exist).
  Identical logs are stored once. A hoot or console file can also be added later from the match's page (**Data files**).
- **Processing** then runs on the server by itself, one match at a time: the hoot is converted with CTRE's `owlet` (downloaded on first use
  into `/data/home/.scope2429/bin`) and lined up with the log; the report is built and stored; The Blue Alliance is asked for the video; and
  the dashboard MP4 is rendered (only with `AUTO_RENDER=1`; off by default, so the MP4 is rendered once the match video is lined up). The match's page says what worked and why anything failed.
- **Replay:** slider, play/pause, speed, quality; arrow keys and space work.
- **Report:** the same report Scope2429 produces.
- **MP4:** renders the dashboard in the background (one render at a time). Tick **Include the YouTube match video** to download the linked
  video (yt-dlp + Deno are in the image) and put it in the dashboard, synced with the offset you set. YouTube sometimes refuses a server's
  address: the render then fails with the reason, and the dashboard-only render still works. The MP4 stays on the NAS. A render with the match video also reads the broadcast's fuel counter, and the report is then rebuilt
  with it: balls fired while 2429's hub is inactive count as feeding, not shots, and the fuel scored while 2429 shoots is shared with the
  partners scoring at the same time (Cycles section: accuracy, accuracy with 2429 alone, fed). Until then the report has no accuracy, and
  its hub shifts come from the log's game data, which was often wrong in the 2026 season logs.
- **Auto-sync:** under the video, **Auto-sync** downloads the YouTube video and finds where autonomous starts, using the same
  `webcast.sync_video` as the desktop app's Auto-sync: the field sounds give a rough place, then the broadcast's match clock (0:20 -> 0:19) and
  the two yellow **hub arrows** it lights when the match starts give the exact one. Where the arrows and the clock agree the frame-exact arrows
  are used; where the clock cannot be read (a video that starts just before the match) the arrows replace the sound alone; where they disagree
  the clock is kept and the difference is shown. The message says which was used. Fine-tune with the nudge buttons.
- **A whole event at once (admins):** the archive's **A whole event at once** card does the per-match buttons for every match of one
  event (the event filter's name; only logs with a match start): **Find video** (The Blue Alliance; a link or clip already there is kept),
  **Auto-sync**, **Find robots** and **Render MP4** with the match video. Steps already done are skipped (a finished sync or a typed offset,
  robots already found, an MP4 that already has the match video); **Redo finished steps** does them again, replacing hand-set offsets. An
  MP4 is rendered again when its robots were found again. It first finds and syncs every video, then queues every robot search, then renders
  each match as soon as its robots are in, so the robot finder (GPU) and the renderer (CPU) work at the same time; a 40-match event still
  takes hours, and each match's YouTube video (100 MB or more) is kept in the cache. A failed step is shown on its match (with the reason)
  and the batch goes on. One batch at a time; **Stop** ends it after the step in hand and takes back the robot searches not yet done. The
  batch lives in the server's memory: a restart ends it, and what it finished stays with each match (`scope_web/batch.py`).
- **YouTube:** the match video plays next to the replay. Paste its link in the details form (the Blue Alliance lookup fills it in) and run
  Auto-sync, or set the offset by hand. **Include the YouTube match video** then puts it in the rendered MP4 with that offset.

## Tutorial video

The archive page's **How to use** card plays a student tutorial (about 3.5 minutes, with captions): `docs/Scope2429_Student_Tutorial.mp4`
and `.vtt`, served as `/guide/tutorial.mp4` and `/guide/tutorial.vtt` (the `.srt` is for YouTube). `docs/video_src/make_scope_video.py`
makes all three: it runs this site on a temporary copy of a real match (the team's SoCal Showdown Q7 log, as an Important match),
uploads a short shop log on camera as a Practice match, drives Chrome through the pages, and narrates each step with the same local
voice as Gear's videos. The script's docstring says what it needs: this folder's own environment plus `playwright` (Chrome),
`piper-tts`, `imageio-ffmpeg` and `pillow`, the piper voice, and the two demo files from the FRC2429_2026 repository
(`SCOPE_VIDEO_DATA`, `SCOPE_VIDEO_LOG`). Edit the `narr` text of a scene and run it again (`--only sc_03_replay` remakes one scene).
The video shows a real match, so look at it before posting it outside the team.

## Development

```
pip install -r requirements.txt pytest httpx
ALLOW_NO_AUTH=1 uvicorn scope_web.app:create_app --factory --reload
python -m pytest tests -q
```

The desktop modules are found at `../scope2429` (override with `SCOPE2429_DIR`).

## Status and limits

- Tested: the server and its API with pytest (synthetic logs, fake core renderer), and manually against a real robot log
  (replay, report and an MP4 render). **Not tested:** the Dockerfile, `docker-compose.yml`, the Cloudflare Tunnel/Access setup, and
  iframe behaviour behind Access. Expect to fix small things on first deployment.
- The MP4's match video uses the offset on the page: run Auto-sync (or set it by hand) before rendering with the video.
- Downloading the match video is untested on the NAS; yt-dlp needs updating now and then (rebuild with `docker compose build --no-cache`).
- Hoot conversion downloads `owlet` from CTRE the first time a hoot arrives (the NAS must be online). That download, and owlet running inside the
  container, are untested; the report is still built without the hoot if it fails, and the match's page shows the reason.
- Replay streams JPEG frames, so smoothness depends on the viewer's connection; lower the quality setting if it stutters.

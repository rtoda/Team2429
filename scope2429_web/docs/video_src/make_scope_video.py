"""Scope2429 student tutorial: a narrated 1920x1080 MP4 of about 4 minutes, recorded from a demo copy of the real site in Chrome at laptop size
(a title strip on top, the browser below).  Scope2429 Web has its own Python environment (it pins an older NumPy and OpenCV than Gear's), so
this script does not import make_video.py; the few helpers it shares (voice, captions, fonts, the tap circle) are copied here.

    python make_scope_video.py [--only sc_03_replay]       (scenes are rebuilt; a voice file is reused when its text did not change)

The demo shows a REAL match: the team's own SoCal Showdown Q7 log (its CTRE hoot file and rendered dashboard MP4) as the Important match,
and a short shop "Practice drive" log that is uploaded on camera.  Both come from the other repository on this machine, so point at them:

    SCOPE_VIDEO_DATA   a Scope2429 Web data folder holding that match (default: ../../FRC2429_2026/gui/scope2429_web/data, next to Team2429)
    SCOPE_VIDEO_LOG    the practice .wpilog to upload (default: FRC2429_2026/comp_system_core/logs/WPILIB_20261025_234206.wpilog)
    GEAR_VIDEO_WORK    holds voices/ (the piper voice, as for Gear's video) and build/ (frames, clips); keep it outside the app folder

The data folder is copied to a temporary one first and nothing is written back.  Buttons that need the internet or change the server
(Find on The Blue Alliance, Auto-sync, Render MP4) are only pointed at with the tap circle, never pressed.

Writes ../Scope2429_Student_Tutorial.mp4, .srt (YouTube) and .vtt (the captions the site's How-to-use card plays).
"""
import asyncio, base64, hashlib, json, logging, os, re, shutil, subprocess, sys, tempfile, threading, time, wave
from pathlib import Path

logging.disable(logging.WARNING)
HERE = Path(__file__).resolve().parent
APP = HERE.parents[1]                                    # scope2429_web
REPO = APP.parent                                        # Team2429
OTHER = REPO.parent / "FRC2429_2026"
DEMO_DATA = Path(os.environ.get("SCOPE_VIDEO_DATA") or OTHER / "gui" / "scope2429_web" / "data")
DEMO_LOG = Path(os.environ.get("SCOPE_VIDEO_LOG") or OTHER / "comp_system_core" / "logs" / "WPILIB_20261025_234206.wpilog")
WORK = Path(os.environ.get("GEAR_VIDEO_WORK") or HERE)
OUT = WORK / "build_scope"; OUT.mkdir(parents=True, exist_ok=True)
PY = sys.executable
sys.path.insert(0, str(APP))
os.environ.setdefault("SCOPE2429_DIR", str(REPO / "scope2429"))
import imageio_ffmpeg
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
VOICE = WORK / "voices" / "en_US-ryan-high.onnx"
PAUSE = "0.75"                      # seconds of silence between sentences (the same as the Gear and Skill videos)
W, H = 1920, 1080
STRIP = 108                         # the title strip on top; the screen recording fills the rest: 1920 x 972 = a 1280 x 648 browser at 1.5x
SCR_W, SCR_H = W, H - STRIP
FONT = "C:/Windows/Fonts/segoeui.ttf"; FONTB = "C:/Windows/Fonts/segoeuib.ttf"
BLUE, RED, INK, DIM, BG = (31, 111, 235), (155, 42, 18), (24, 28, 34), (95, 102, 112), (243, 245, 248)
LEAD, TAIL = 0.5, 0.9

# ---------------------------------------------------------------------------------------------------------------- the script
# Actions are tied to a sentence of the narration (act(r): `await r.at(i)` waits until the i-th sentence starts), so editing the words keeps
# the pictures in step as long as the sentences stay in the same order.
SCENES = [
    dict(id="sc_01_intro", kind="intro",
         narr="Hi, team twenty-four twenty-nine! This is Scope twenty-four twenty-nine, where we keep every match our robot plays. "
              "Each match is a log from the robot, and here you can replay it, read its report, and watch its dashboard video. "
              "In a few minutes you will learn how to find a match, replay it, add a new one, and line up the match video."),
    dict(id="sc_02_find", kind="screen", step="1", title="Find a match",
         narr="Open the team page, team dot F R C twenty-four twenty-nine dot org, and tap Scope twenty-four twenty-nine. "
              "You do not need to sign in to look around. "
              "The archive lists every match, newest first. "
              "Use the search box to find one, or filter by event and by type. "
              "Report opens the one-page match report, and Watch M P four plays the finished video. "
              "Click the match name to open the interactive replay."),
    dict(id="sc_03_replay", kind="screen", step="2", title="Replay a match",
         narr="The replay shows what the robot saw and did, one moment at a time. "
              "Press play to watch the match. "
              "Drag the slider to jump to any moment, like the start of autonomous. "
              "Pick half speed to slow down a busy moment, or double speed to skim. "
              "If the replay stutters on a slow connection, choose Fast quality. "
              "The arrow keys and the space bar work too."),
    dict(id="sc_04_report", kind="screen", step="3", title="Report and video",
         narr="The Match report tab is the one-page report that the Scope desktop app makes. "
              "It lists what needs attention first, then the battery, the C A N buses, the swerve modules and our scoring cycles. "
              "Scroll down for the details. "
              "The M P four video tab plays the finished dashboard as an ordinary video, so you can watch it on your phone. "
              "Download M P four saves a copy."),
    dict(id="sc_05_add", kind="screen", step="4", title="Add a match",
         narr="To add a match, drop its W P I log file on the box, or press choose files. "
              "If you have the C T R E hoot file and the robot's console log, add them together. "
              "They can also come later, and find their match by themselves. "
              "The site then does the rest on its own: it builds the report, and the dashboard video. "
              "A new match goes on the Practice list, where anyone can change it."),
    dict(id="sc_06_sync", kind="screen", step="5", title="Add the match video",
         narr="To show the broadcast video next to the replay, open the match from the table. "
              "In step one, press Find on The Blue Alliance, or paste the YouTube link. "
              "In step two, press Auto-sync. "
              "It lines the video up with the log, using the field sounds and the match clock on the screen. "
              "If it is a little off, nudge it with the buttons, or set it by hand. "
              "Then tick include the match video, and press Render M P four. "
              "Rendering takes a few minutes, and the new video replaces the old one."),
    dict(id="sc_07_lists", kind="screen", step="6", title="Two lists",
         narr="Matches live on two lists, the tabs above the table. "
              "Practice is for anything you upload: anyone can change or delete a practice log. "
              "Important is for real competition matches, and shop practices worth keeping. "
              "Everyone can watch them, but only an admin can change or delete them, so nobody loses one by accident. "
              "A mentor moves a log between the lists with the Promote button, after signing in with Admin at the top right. "
              "At the top are two more pages: the Battery report compares every battery, and the Pit display loops the newest match on a screen in the pit."),
    dict(id="sc_08_outro", kind="rules",
         narr="That is it! Three things to remember. "
              "Add the log after every match, with its hoot file if you have one. "
              "Line up the match video, so the replay and the video show the same moment. "
              "And practice on the Practice list, and leave the Important list to the mentors. "
              "Now open Scope twenty-four twenty-nine, and replay a match!"),
]
SAID = (("team dot F R C twenty-four twenty-nine dot org", "team.frc2429.org"), ("Scope twenty-four twenty-nine", "Scope2429"),
        ("twenty-four twenty-nine", "2429"), ("W P I log", ".wpilog"), ("C T R E", "CTRE"), ("C A N", "CAN"), ("M P four", "MP4"))


def written(text):
    """Captions show names and file types the usual way (the narration spells them out for the voice)."""
    for a, b in SAID:
        text = text.replace(a, b)
    return text


def sentences(narr):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", narr) if s.strip()]


def timings(narr, dur):
    """[(start, end)] in seconds from the start of the narration, one per sentence.  The voice's silence (PAUSE) comes only BETWEEN
    sentences (measured: none after the last one); the rest of the time is speech, shared out by each sentence's spoken characters."""
    said = sentences(narr)
    speech = dur - float(PAUSE) * (len(said) - 1)
    n = sum(len(s) for s in said); t = 0.0; out = []
    for s in said:
        d = speech * len(s) / n; out.append((t, t + d)); t += d + float(PAUSE)
    return out


def captions(narr, dur, start):
    """One cue per sentence, keeping its own ? or !; each stays up through the pause after it."""
    said = sentences(narr); tm = timings(narr, dur)
    return [(start + a, start + (tm[i + 1][0] if i + 1 < len(tm) else b), written(s)) for i, (s, (a, b)) in enumerate(zip(said, tm))]


def srt_time(t):
    ms = int(round(t * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


# ---------------------------------------------------------------------------------------------------------------- voice
def voice(scene) -> tuple[Path, float]:
    key = hashlib.sha1((scene["narr"] + VOICE.name + PAUSE).encode()).hexdigest()[:10]
    wav = OUT / f"{scene['id']}_{key}.wav"
    if not wav.exists():
        subprocess.run([PY, "-m", "piper", "-m", str(VOICE), "-f", str(wav), "--sentence-silence", PAUSE], input=scene["narr"].encode(),
                       check=True, capture_output=True, cwd=str(VOICE.parent))
    with wave.open(str(wav)) as w:
        return wav, w.getnframes() / w.getframerate()


# ---------------------------------------------------------------------------------------------------------------- pictures
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(REPO / "portal2429_web" / "docs"))
from make_logo import SITES, draw as draw_logo            # the team logo, drawn from shapes: clean at any size
LOGO_COLOR = SITES["scope2429_web"][0]


def font(size, bold=False):
    return ImageFont.truetype(FONTB if bold else FONT, size)


def base():
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    lg = draw_logo(LOGO_COLOR, 52)
    im.paste(lg, (W - 330, 34), lg)
    f = font(36, True)
    d.text((W - 266, 38), "Scope", font=f, fill=INK); d.text((W - 266 + d.textlength("Scope", font=f), 38), "2429", font=f, fill=BLUE)
    return im, d


def strip(scene) -> Path:
    """The title strip over a screen recording (the recording is laid over the rest of the picture)."""
    im, d = base()
    d.ellipse([40, 14, 120, 94], fill=BLUE); d.text((80, 55), scene["step"], font=font(48, True), fill="white", anchor="mm")
    d.text((150, 55), scene["title"], font=font(58, True), fill=INK, anchor="lm")
    p = OUT / f"{scene['id']}_bg.png"; im.save(p); return p


def card(scene) -> Path:
    im, d = base()
    if scene["kind"] == "intro":
        lg = draw_logo(LOGO_COLOR, 260)
        im.paste(lg, (W // 2 - 130, 190), lg)
        f = font(150, True); w1 = d.textlength("Scope", font=f); w2 = d.textlength("2429", font=f)
        d.text((W / 2 - (w1 + w2) / 2, 500), "Scope", font=f, fill=INK); d.text((W / 2 - (w1 + w2) / 2 + w1, 500), "2429", font=f, fill=BLUE)
        d.text((W / 2, 720), "Student tutorial: find, replay, add and sync a match", font=font(52), fill=DIM, anchor="mm")
        d.text((W / 2, 800), "FRC Team 2429", font=font(44, True), fill=RED, anchor="mm")
    else:
        d.text((W / 2, 170), "Three things", font=font(90, True), fill=INK, anchor="mm")
        y = 300
        for n, a, b in (("1", "Add every match.", "its .wpilog, and the .hoot if you have it"),
                        ("2", "Line up the video.", "Find on The Blue Alliance, then Auto-sync"),
                        ("3", "Practice, leave Important alone.", "a mentor promotes the real matches")):
            d.ellipse([300, y, 410, y + 110], fill=BLUE); d.text((355, y + 55), n, font=font(64, True), fill="white", anchor="mm")
            d.text((460, y + 2), a, font=font(64, True), fill=INK); d.text((462, y + 78), b, font=font(40), fill=DIM)
            y += 190
        d.text((W / 2, 930), "scope.frc2429.org  ·  open to everyone", font=font(46, True), fill=RED, anchor="mm")
        d.text((W / 2, 1000), "Admins sign in with the Admin button, top right", font=font(34), fill=DIM, anchor="mm")
    p = OUT / f"{scene['id']}_card.png"; im.save(p); return p


# ---------------------------------------------------------------------------------------------------------------- the demo site
import httpx, uvicorn
from scope_web.app import create_app
from scope_web.config import Settings

PORT = 8791
B = f"http://127.0.0.1:{PORT}"
Q7 = "031ef7a8381952cb"                                   # the real match's id in the demo data
_srv = None


def start_site():
    """A temporary copy of the demo data (the real Q7 match, filed as Important), served by the real app with its worker running."""
    global _srv
    data = Path(tempfile.mkdtemp(prefix="scope_demo_"))
    shutil.copytree(DEMO_DATA, data, dirs_exist_ok=True)
    mp = data / "meta" / f"{Q7}.json"
    meta = json.loads(mp.read_text(encoding="utf-8-sig"))
    meta.update(tier="important", uploaded_by="anonymous")        # a real match is kept on the Important list
    mp.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    for c in (meta.get("hoot") or {}).get("converted") or []:
        if not os.path.exists(c):
            print("WARNING: the hoot conversion", c, "is missing; the server will try to convert the hoot again (needs the internet)")
    _srv = uvicorn.Server(uvicorn.Config(create_app(Settings(data_dir=data, admin_password="demo-not-used", upload_limit_per_hour=0)),
                                         host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=_srv.run, daemon=True).start()
    for _ in range(60):
        try:
            if httpx.get(B + "/healthz", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise SystemExit("the demo site did not start")


def practice_id() -> str:
    """The id of the uploaded practice drive; uploads it first (off camera) when an earlier scene has not."""
    with httpx.Client(base_url=B, timeout=120) as api:
        r = api.post("/api/upload", files={"log": (DEMO_LOG.name, DEMO_LOG.read_bytes(), "application/octet-stream")})
        r.raise_for_status()
        lid = r.json()["id"]
        for _ in range(60):
            if (api.get(f"/api/logs/{lid}").json().get("report") or {}).get("status") == "ready":
                return lid
            time.sleep(1)
    raise SystemExit("the practice log was not processed")


# ---------------------------------------------------------------------------------------------------------------- recording
TAP_JS = """
window.__tap = (x, y) => { const d = document.createElement('div');
  d.style.cssText = `position:fixed;left:${x - 22}px;top:${y - 22}px;width:44px;height:44px;border-radius:50%;background:rgba(31,111,235,.35);
    border:3px solid rgba(31,111,235,.9);z-index:99999;pointer-events:none;transition:transform .45s,opacity .45s;`;
  document.body.appendChild(d); requestAnimationFrame(() => { d.style.transform = 'scale(1.7)'; d.style.opacity = '0'; });
  setTimeout(() => d.remove(), 600); };
// the How-to-use card holds this very tutorial: it is left out of the recording
document.addEventListener('DOMContentLoaded', () => document.querySelectorAll('video.tutorial').forEach((v) => {
  const p = v.nextElementSibling; v.remove(); if (p && p.tagName === 'P') p.remove(); }));
"""


class Rec:
    """Times the actions to the narration (by sentence) and shows a circle where a finger or a mouse click would land."""
    def __init__(self, pg, dur, narr):
        self.pg, self.dur, self.t0 = pg, dur, None
        self.starts = [a for a, _ in timings(narr, dur)]

    def start(self):
        self.t0 = time.time()

    async def at(self, i, off=0.0):                     # wait until sentence i is being spoken (plus off seconds)
        wait = self.t0 + self.starts[i] + off - time.time()
        if wait > 0:
            await asyncio.sleep(wait)

    async def _ring(self, loc):
        await loc.scroll_into_view_if_needed()
        bb = await loc.bounding_box()
        await self.pg.evaluate(f"__tap({bb['x'] + bb['width'] / 2}, {bb['y'] + bb['height'] / 2})")
        await asyncio.sleep(0.3)
        return bb

    async def show(self, sel, nth=0):                   # point at something without pressing it
        await self._ring(self.pg.locator(sel).nth(nth))

    async def tap(self, sel, nth=0):
        # The click is a DOM click event, not a real mouse click: headless Chrome gives the match pages that hold a rendered MP4 no real mouse
        # or keyboard input at all (checked: not one mousemove arrives), while DOM events work everywhere.
        loc = self.pg.locator(sel).nth(nth)
        await self._ring(loc)
        await loc.dispatch_event("click")

    async def type(self, sel, text, delay=110):         # (the archive's search box: real typing works on that page)
        await self.tap(sel)
        await self.pg.locator(sel).first.type(text, delay=delay)

    async def scroll(self, y, steps=12, of=None):       # of = a selector whose own content scrolls (an iframe's page); else the page does
        for _ in range(steps):
            if of:
                await self.pg.evaluate(f"document.querySelector({of!r}).contentWindow.scrollBy(0, {y / steps})")
            else:
                await self.pg.evaluate(f"window.scrollBy(0, {y / steps})")
            await asyncio.sleep(0.04)

    async def slide(self, sel, frac):                   # move a range input to this share of its length, as if dragged
        await self.pg.evaluate(f"""(() => {{ const s = document.querySelector({sel!r}); s.value = +s.min + (+s.max - +s.min) * {frac};
            s.dispatchEvent(new Event('input', {{bubbles: true}})); s.dispatchEvent(new Event('change', {{bubbles: true}})); }})()""")


async def act_find(r: Rec):
    pg = r.pg
    await r.at(2); await r.tap("#howto summary")                              # fold the how-to away: the table moves up
    await r.scroll(180)
    await r.at(3); await r.type("#search", "Q7", delay=200)
    await pg.wait_for_timeout(500); await pg.locator("#kindfilter").select_option("qual")
    await pg.wait_for_timeout(900)
    await r.at(4); await r.show("#rows a:has-text('Report')"); await r.show("#rows a:has-text('Watch MP4')")
    await r.at(5); await r.tap("#rows td a b")                                # the match name opens the replay
    await pg.wait_for_timeout(1500)


async def act_replay(r: Rec):
    pg = r.pg
    await r.at(0); await r.tap("button[data-pane=replay]"); await pg.wait_for_timeout(1500)
    await r.at(1); await r.tap("#play")
    await r.at(2)
    bb = await pg.locator("#slider").bounding_box(); y = bb["y"] + bb["height"] / 2
    for frac in (0.30, 0.62, 0.45):                                           # drag the slider to a few moments
        await pg.evaluate(f"__tap({bb['x'] + bb['width'] * frac}, {y})"); await r.slide("#slider", frac); await pg.wait_for_timeout(1300)
    await r.at(3); await r.show("#rate"); await pg.locator("#rate").select_option("0.5"); await pg.wait_for_timeout(2200)
    await pg.locator("#rate").select_option("2")
    await r.at(4); await r.show("#quality"); await pg.locator("#quality").select_option("960")
    await r.at(5)
    for _ in range(2):                                                        # the arrow keys step the replay (the page listens on the document)
        await pg.evaluate("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true}))"); await pg.wait_for_timeout(500)
    await pg.evaluate("document.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', code: 'Space', bubbles: true}))")


async def act_report(r: Rec):
    pg = r.pg
    await r.at(0); await r.tap("button[data-pane=replay]"); await r.tap("button[data-pane=report]"); await pg.wait_for_timeout(1500)
    await r.at(2); await r.scroll(420, of="#reportframe"); await pg.wait_for_timeout(500); await r.scroll(420, of="#reportframe")
    await r.at(3); await r.tap("#mp4tab"); await pg.wait_for_timeout(900)
    await r.tap("#videobox video"); await pg.wait_for_timeout(500)
    await r.at(4); await r.show("#videobox a.btn")


async def act_add(r: Rec):
    pg = r.pg
    await r.tap("#howto summary")
    await r.at(0); await r.show("label[for=logfile]"); await r.show("#drop")
    await r.at(3); await pg.locator("#logfile").set_input_files(str(DEMO_LOG))                # the real upload: it is processed in a second or two
    await pg.wait_for_timeout(1500)
    await r.at(4); await r.tap("button[data-tier=practice]"); await pg.wait_for_timeout(800)
    await r.scroll(200)


async def act_sync(r: Rec):
    pg = r.pg
    await r.tap("#howto summary"); await r.tap("button[data-tier=practice]"); await pg.wait_for_timeout(500)
    await r.at(0); await r.tap("#rows td a b"); await pg.wait_for_timeout(2500)
    await r.at(1); await r.show("#tba")
    await r.at(2); await r.show("#autosync")
    await r.at(3); await r.scroll(260)
    await r.at(4); await r.show("#nudges button", 3); await r.scroll(300)
    await r.at(5); await r.show("#withvideo"); await r.scroll(300); await r.show("#render")


async def act_lists(r: Rec):
    pg = r.pg
    await r.tap("#howto summary"); await r.scroll(180)
    await r.at(1); await r.tap("button[data-tier=practice]")
    await r.at(2); await r.tap("button[data-tier=important]")
    await r.at(4); await pg.evaluate("window.scrollTo(0, 0)"); await pg.wait_for_timeout(500); await r.show("#authbox button, #authbox a")
    await r.at(5); await r.show("header a[href='/batteries']"); await r.show("header a[href='/pit']")


# scene id -> (page to open first, action, practice drive needed first)
ACTS = {"sc_02_find": ("/", act_find, False), "sc_03_replay": (f"/view/{Q7}", act_replay, False), "sc_04_report": (f"/view/{Q7}", act_report, False),
        "sc_05_add": ("/", act_add, False), "sc_06_sync": ("/", act_sync, True), "sc_07_lists": ("/", act_lists, True)}


def record(scene, dur) -> tuple[Path, float]:
    """The browser, captured straight from Chrome at 1.5x (1920 x 972) whenever it changes, made into a 30 fps video."""
    return asyncio.run(_record(scene, dur))


async def _record(scene, dur):
    from playwright.async_api import async_playwright
    start, act, needs_practice = ACTS[scene["id"]]
    if needs_practice:
        practice_id()
    fdir = OUT / ("frames_" + scene["id"]); fdir.mkdir(exist_ok=True)
    for f in fdir.glob("*"):
        f.unlink()
    frames = []
    async with async_playwright() as p:
        br = await p.chromium.launch(channel="chrome", headless=True)
        ctx = await br.new_context(viewport={"width": 1280, "height": 648}, device_scale_factor=1.5)
        await ctx.add_init_script(TAP_JS)
        pg = await ctx.new_page()
        await pg.goto(B + start); await pg.wait_for_timeout(2500)
        if start.startswith("/view/"):                 # a match with a finished MP4 opens on its MP4 tab once its details have loaded: wait for that
            try:
                await pg.wait_for_selector("#pane-video.on", timeout=20000)
            except Exception:
                pass
            await pg.wait_for_timeout(800)
        cdp = await ctx.new_cdp_session(pg)

        def on_frame(ev):
            frames.append((time.time(), base64.b64decode(ev["data"])))
            asyncio.ensure_future(cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]}))
        cdp.on("Page.screencastFrame", on_frame)
        await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": SCR_W, "maxHeight": SCR_H, "everyNthFrame": 1})
        await pg.wait_for_timeout(400)
        r = Rec(pg, dur, scene["narr"]); r.start()
        await act(r)
        await r.at(len(r.starts) - 1, off=dur * 0.0)
        end = r.t0 + dur + 0.6
        if end > time.time():
            await asyncio.sleep(end - time.time())
        await cdp.send("Page.stopScreencast")
        t_end = time.time()
        await br.close()
    lines = []                                         # a concat list: each frame shown until the next one arrived
    for i, (ts, data) in enumerate(frames):
        f = fdir / f"{i:05d}.jpg"; f.write_bytes(data)
        nxt = frames[i + 1][0] if i + 1 < len(frames) else t_end
        lines.append(f"file '{f.as_posix()}'\nduration {max(nxt - ts, 0.001):.4f}\n")
    lines.append(f"file '{(fdir / f'{len(frames) - 1:05d}.jpg').as_posix()}'\n")
    (fdir / "list.txt").write_text("".join(lines))
    vid = OUT / f"screen_{scene['id']}.mp4"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(fdir / "list.txt"),
                    "-vf", f"fps=30,scale={SCR_W}:{SCR_H}:flags=lanczos,format=yuv420p", "-c:v", "libx264", "-crf", "16", "-preset", "fast", str(vid)],
                   check=True)
    return vid, r.t0 - frames[0][0]


# ---------------------------------------------------------------------------------------------------------------- putting it together
def render(scene, wav, dur, bg, video=None, offset=0.0) -> Path:
    total = LEAD + dur + TAIL
    out = OUT / f"{scene['id']}.mp4"
    audio = ["-i", str(wav)]
    af = f"[{2 if video else 1}:a]adelay={int(LEAD * 1000)}:all=1,apad,atrim=0:{total:.3f},aresample=48000[a]"
    if video:
        vf = (f"[1:v]fps=30,scale={SCR_W}:{SCR_H}:flags=lanczos,setsar=1,tpad=start_mode=clone:start_duration={LEAD}:stop_mode=clone:stop_duration=30[ph];"
              f"[0:v][ph]overlay=0:{STRIP}:shortest=0,format=yuv420p[v]")
        inputs = ["-loop", "1", "-framerate", "30", "-i", str(bg), "-ss", f"{offset:.3f}", "-i", str(video)] + audio
    else:
        vf = "[0:v]fps=30,format=yuv420p[v]"
        inputs = ["-loop", "1", "-framerate", "30", "-i", str(bg)] + audio
    cmd = [FFMPEG, "-y", "-loglevel", "error"] + inputs + ["-filter_complex", vf + ";" + af, "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", "30", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    return out


def main():
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    for need, what in ((DEMO_DATA / "meta" / f"{Q7}.json", "SCOPE_VIDEO_DATA"), (DEMO_LOG, "SCOPE_VIDEO_LOG"), (VOICE, "the piper voice (GEAR_VIDEO_WORK/voices)")):
        if not need.exists():
            raise SystemExit(f"missing {need}: set {what}")
    start_site()
    parts, cues, clock = [], [], 0.0
    for sc in SCENES:
        wav, dur = voice(sc)
        mp4 = OUT / f"{sc['id']}.mp4"
        if not only or only == sc["id"] or not mp4.exists():
            if sc["kind"] == "screen":
                vid, off = record(sc, dur)
                render(sc, wav, dur, strip(sc), vid, off)
            else:
                render(sc, wav, dur, card(sc))
            print(f"{sc['id']}: {dur:.1f}s narration")
        parts.append(mp4)
        cues += captions(sc["narr"], dur, clock + LEAD)
        clock += LEAD + dur + TAIL
    lst = OUT / "list.txt"; lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    docs = HERE.parent
    final = docs / "Scope2429_Student_Tutorial.mp4"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(final)],
                   check=True)
    (docs / "Scope2429_Student_Tutorial.srt").write_text(
        "".join(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{s}\n\n" for i, (a, b, s) in enumerate(cues, 1)), encoding="utf-8")
    (docs / "Scope2429_Student_Tutorial.vtt").write_text(
        "WEBVTT\n\n" + "".join(f"{srt_time(a).replace(',', '.')} --> {srt_time(b).replace(',', '.')}\n{s}\n\n" for a, b, s in cues), encoding="utf-8")
    print(f"total {clock:.1f}s = {int(clock // 60)}:{int(clock % 60):02d}  ->  {final}")


if __name__ == "__main__":
    main()

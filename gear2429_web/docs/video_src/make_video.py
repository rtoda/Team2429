"""Gear2429 student tutorial: a narrated 1920x1080 MP4 under 5 minutes, recorded from a demo copy of the real app on an iPhone-sized
screen.  Signing in is the club e-mail through Cloudflare Access: scene 2 shows the team's real sign-in page with a made-up student
address typed in (the "Send login code" button is never pressed), an illustration of the code step, then the demo app signed in as
that student.  Nothing real is shown, so the video can be posted publicly.

    python make_video.py [--only 04_count]      (scenes are rebuilt; the voice files are reused when their text did not change)

GEAR_VIDEO_WORK (default: video_src itself) holds voices/ (the piper voice) and build/ (frames, voice clips): point it outside the
app folder so none of that ends up in a deploy.
"""
import asyncio, base64, hashlib, io, json, logging, os, re, subprocess, sys, tempfile, threading, time, wave
from pathlib import Path

logging.disable(logging.WARNING)
HERE = Path(__file__).parent
APP = Path(__file__).resolve().parents[2]           # gear2429_web
sys.path.insert(0, str(APP))
WORK = Path(os.environ.get("GEAR_VIDEO_WORK") or HERE)
OUT = WORK / "build"; OUT.mkdir(parents=True, exist_ok=True)
PY = sys.executable
import imageio_ffmpeg
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
VOICE = WORK / "voices" / "en_US-ryan-high.onnx"
W, H = 1920, 1080
PH_H = 960; PH_W = round(390 / 844 * PH_H); PH_X, PH_Y = 150, 60        # where the phone screen goes in the frame
FONT = "C:/Windows/Fonts/segoeui.ttf"; FONTB = "C:/Windows/Fonts/segoeuib.ttf"
BLUE, RED, INK, DIM, BG = (31, 111, 235), (155, 42, 18), (24, 28, 34), (95, 102, 112), (243, 245, 248)

# ---------------------------------------------------------------------------------------------------------------- the script
SCENES = [
    dict(id="01_intro", kind="card", title="Gear2429", sub="our parts and tools app: how to use it",
         narr="Hi, team twenty-four twenty-nine! This is Gear twenty-four twenty-nine, our app for every part and tool in the shop and in the pit. "
              "It tells you what we have, which bin it is in, and what is already ordered, so we never buy the same thing twice. "
              "In the next few minutes you will learn to sign in, scan a bin, count what is inside, keep the counts right, "
              "find parts, and ask for the parts our robot needs."),
    dict(id="02_signin", kind="phone", step="1", title="Sign in (once a month)",
         bullets=["Open gear.frc2429.org", "Your club e-mail:", "  …@lacanadaengineeringclub.org", "Type the 6-digit code from your inbox",
                  "Settings: your real name", "Never share your login code"],
         narr="First, sign in. Open gear dot F R C twenty-four twenty-nine dot org, or the team page, team dot F R C twenty-four twenty-nine dot org. "
              "A Cloudflare page asks for your e-mail. Type your club address, the one ending in at la canyada engineering club dot org, "
              "and tap Send login code. Open your club e-mail, find the six-digit code, and type it in. "
              "That's it. You stay signed in for a month, on Gear, Scout and Scope. "
              "Now open Settings and type your real name, first name and last initial, because every change you make is signed with it. Tap Save. "
              "Add Gear to your home screen, so it opens like an app. And never share your login code with anyone."),
    dict(id="03_scan", kind="card_label", step="2", title="Scan a bin",
         bullets=["Open the phone's Camera", "Point it at the label", "Tap the link that appears", "The bin opens in the app"],
         narr="Every bin has a label like this one: a Q R code, the bin number, and what it holds. "
              "Open your phone's camera, point it at the code, and tap the link that pops up. "
              "The bin opens right in the app. You can also tap Scan inside the app."),
    dict(id="04_count", kind="phone", step="3", title="Count a bin (first time)",
         bullets=["Type the part number from the bag", "WCP: the 4 digits are enough", "Enter, how many, Enter", "Next part. Wrong? tap undo"],
         narr="Our bins are already set up, but in the app they start out empty. Your first job is the first count: "
              "open a bin and enter what is really inside. In Add parts to this bin, type the part number printed on the bag. "
              "For W C P parts, the four digits are enough. A green check shows the part's name, so you know it is the right one. "
              "Press enter, type how many, and press enter again. It is added, and the box is ready for the next part. "
              "Made a mistake? Tap undo. Keep going until the whole bin is done."),
    dict(id="05_check", kind="phone", step="4", title="Check every 60 days",
         bullets=["Check page: the bins that are due", "Look inside the bin", "Tap the check button on each right row", "Fix a wrong number, Save"],
         narr="Counts drift. Parts get used, moved, or lost. So every bin gets checked at least once every sixty days. "
              "The Check page shows which bins are due. Open one and look inside. "
              "Tap the check mark on each row that is right. If a number is wrong, fix it. Then tap Save. "
              "Every check is logged with your name."),
    dict(id="06_share", kind="card_share", step="5", title="Share the checking",
         bullets=["Each student gets a few bins", "Check yours every few weeks", "Nobody has to do it all"],
         narr="Many bins, sixty days: so we share the work. Your mentor gives each of you a few bins, for example one shelf each. "
              "Check your bins every few weeks, and the whole shop stays right without anyone doing it all. "
              "The Check page shows how many bins are done, so everyone can see the progress."),
    dict(id="07_find", kind="phone", step="6", title="Find what we have",
         bullets=["Find: tap down the categories", "Or type: 36t hex", "See how many, and which bin", "Untick to see the whole catalog"],
         narr="Before you ask for a part, see what we already have. Open Find. "
              "Tap down through the categories, like Belts, Chain and Gears, then Belts and Pulleys, then H T D Pulleys. "
              "Or just type what you need, like thirty six T hex. Every part shows how many we have, and which bin it is in. "
              "Only what we have is ticked, so you see real stock. Untick it to search the whole W C P and REV catalog."),
    dict(id="08_wish", kind="phone", step="7", title="Wish list for the robot",
         bullets=["Wish list: Add a wish", "What, what for, how many", "Part number and price", "Read the yellow box!", "Mentors order. You don't."],
         narr="Need something we do not have for the robot build? Put it on the wish list. "
              "Say what it is, what it is for, like twenty twenty-seven drivetrain, how many, the part number, and the price. "
              "Watch the yellow box. It tells you if we already have it in a bin, if it is already ordered, or if a teammate already asked for it. "
              "Here, we already have two Krakens, so we only ask for two more. Tap Add. "
              "Mentors turn wishes into orders, so never order on your own."),
    dict(id="09_outro", kind="card_rules", title="Three rules",
         narr="That is it! Three rules. Take something out of a bin? Log it. Need something? Put it on the wish list, and never order it yourself. "
              "And search before you ask. Check your bins every sixty days, and Gear twenty-four twenty-nine will always know what we have. "
              "Now go build something great!"),
]


# ---------------------------------------------------------------------------------------------------------------- voice
PAUSE = "0.75"        # seconds of silence between sentences: the voice's pace is fine, but listeners need time for each sentence to sink in


def voice(scene) -> tuple[Path, float]:
    key = hashlib.sha1((scene["narr"] + VOICE.name + PAUSE).encode()).hexdigest()[:10]
    wav = OUT / f"{scene['id']}_{key}.wav"
    if not wav.exists():
        subprocess.run([PY, "-m", "piper", "-m", str(VOICE), "-f", str(wav), "--sentence-silence", PAUSE], input=scene["narr"].encode(),
                       check=True, capture_output=True, cwd=str(VOICE.parent))
    with wave.open(str(wav)) as w:
        return wav, w.getnframes() / w.getframerate()


# ---------------------------------------------------------------------------------------------------------------- pictures
from PIL import Image, ImageDraw, ImageFont, ImageFilter

sys.path.insert(0, str(APP.parent / "portal2429_web" / "docs"))
from make_logo import SITES, draw as draw_logo            # the team logo, drawn from shapes: clean at any size
LOGO_COLOR = SITES["gear2429_web"][0]                     # Gear's yellow; the portal's video sets the team red


def logo(size: int, color=None) -> Image.Image:
    return draw_logo(color or LOGO_COLOR, size)


def font(size, bold=False):
    return ImageFont.truetype(FONTB if bold else FONT, size)


BRAND = "Gear"                     # make_skill_video.py sets "Skill": the name in the corner of every frame


def base(title_step=None):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    lg = logo(52)
    im.paste(lg, (W - 330, 34), lg)
    d.text((W - 266, 38), BRAND, font=font(36, True), fill=INK)
    d.text((W - 266 + d.textlength(BRAND, font=font(36, True)), 38), "2429", font=font(36, True), fill=BLUE)
    return im, d


def phone_bg(scene) -> Path:
    im, d = base()
    # the phone: a dark bezel around where the screen recording goes
    d.rounded_rectangle([PH_X - 18, PH_Y - 18, PH_X + PH_W + 18, PH_Y + PH_H + 18], radius=52, fill=(20, 22, 26))
    d.rounded_rectangle([PH_X - 2, PH_Y - 2, PH_X + PH_W + 2, PH_Y + PH_H + 2], radius=30, fill=(255, 255, 255))
    x = PH_X + PH_W + 120
    d.ellipse([x, 150, x + 96, 246], fill=BLUE)
    d.text((x + 48, 196), scene["step"], font=font(58, True), fill="white", anchor="mm")
    d.text((x + 125, 196), scene["title"], font=font(66, True), fill=INK, anchor="lm")
    y = 320
    for b in scene["bullets"]:
        if b.startswith("  "):                       # a continuation of the bullet above: no dot, a little closer
            d.text((x + 50, y - 22), b.strip(), font=font(40, True), fill=BLUE)
            y += 64
            continue
        d.ellipse([x + 8, y + 22, x + 26, y + 40], fill=RED if b.lower().startswith(("never", "mentors")) else BLUE)
        d.text((x + 50, y), b, font=font(44), fill=INK)
        y += 86
    p = OUT / f"{scene['id']}_bg.png"; im.save(p); return p


def card(scene, label_png=None) -> Path:
    im, d = base()
    k = scene["kind"]
    if k == "card":
        lg = logo(260)
        im.paste(lg, (W // 2 - 130, 190), lg)
        t1, t2 = "Gear", "2429"
        f = font(150, True); w1 = d.textlength(t1, font=f); w2 = d.textlength(t2, font=f)
        d.text((W / 2 - (w1 + w2) / 2, 500), t1, font=f, fill=INK); d.text((W / 2 - (w1 + w2) / 2 + w1, 500), t2, font=f, fill=BLUE)
        d.text((W / 2, 720), "Student tutorial: sign in, scan, count, check, find, wish", font=font(52), fill=DIM, anchor="mm")
        d.text((W / 2, 800), "FRC Team 2429", font=font(44, True), fill=RED, anchor="mm")
    elif k == "card_label":
        lab = Image.open(label_png).convert("RGB")
        lw = 1040; lab = lab.resize((lw, round(lab.height * lw / lab.width)), Image.NEAREST)
        # a bin lid with the label on it
        d.rounded_rectangle([100, 250, 100 + lw + 120, 250 + lab.height + 260], radius=30, fill=(40, 120, 220))
        d.rounded_rectangle([130, 280, 130 + lw + 60, 280 + lab.height + 200], radius=20, fill=(60, 140, 235))
        im.paste(lab, (160, 380))
        d.text((160, 300), "the label on a bin", font=font(40, True), fill="white")
        x = 1300
        d.ellipse([x, 150, x + 96, 246], fill=BLUE); d.text((x + 48, 196), scene["step"], font=font(58, True), fill="white", anchor="mm")
        d.text((x + 125, 196), scene["title"], font=font(66, True), fill=INK, anchor="lm")
        y = 320
        for b in scene["bullets"]:
            d.ellipse([x + 8, y + 20, x + 26, y + 38], fill=BLUE); d.text((x + 50, y), b, font=font(36), fill=INK); y += 76
    elif k == "card_share":
        x0 = 140
        d.ellipse([x0, 120, x0 + 96, 216], fill=BLUE); d.text((x0 + 48, 166), scene["step"], font=font(58, True), fill="white", anchor="mm")
        d.text((x0 + 125, 166), scene["title"], font=font(66, True), fill=INK, anchor="lm")
        rows = [("Rack 1", "Ana R", "B-001  B-002", 1.0), ("Rack 2", "Ben K", "B-010  B-020", 0.5), ("Rack 3", "Chris M", "B-021", 1.0),
                ("Rack 4", "Dana P", "B-030", 0.0)]
        y = 290
        d.text((x0, y), "Shelf", font=font(36, True), fill=DIM); d.text((x0 + 300, y), "Checked by", font=font(36, True), fill=DIM)
        d.text((x0 + 650, y), "Bins", font=font(36, True), fill=DIM); d.text((x0 + 1100, y), "Done this cycle", font=font(36, True), fill=DIM)
        y += 70
        for shelf, who, bins, done in rows:
            d.rounded_rectangle([x0 - 20, y - 14, W - 140, y + 76], radius=16, fill="white")
            d.text((x0, y), shelf, font=font(44, True), fill=INK); d.text((x0 + 300, y), who, font=font(44), fill=INK)
            d.text((x0 + 650, y), bins, font=font(40), fill=INK)
            d.rounded_rectangle([x0 + 1100, y + 12, x0 + 1560, y + 48], radius=18, fill=(225, 229, 235))
            if done:
                d.rounded_rectangle([x0 + 1100, y + 12, x0 + 1100 + int(460 * done), y + 48], radius=18, fill=(26, 127, 55))
            y += 120
        d.text((x0, y + 30), "Every bin: checked at least once every 60 days.", font=font(48, True), fill=RED)
        d.text((x0, y + 100), "(names and shelves are an example: your mentor decides)", font=font(34), fill=DIM)
    elif k == "card_rules":
        d.text((W / 2, 170), "Three rules", font=font(90, True), fill=INK, anchor="mm")
        rules = [("1", "Take something out? Log it.", "scan the bin, tap −"), ("2", "Need something? Wish list.", "never order on your own"),
                 ("3", "Search before you ask.", "Find, or Full inventory list")]
        y = 300
        for n, a, b in rules:
            d.ellipse([300, y, 410, y + 110], fill=BLUE); d.text((355, y + 55), n, font=font(64, True), fill="white", anchor="mm")
            d.text((460, y + 2), a, font=font(64, True), fill=INK); d.text((462, y + 78), b, font=font(40), fill=DIM)
            y += 190
        d.text((W / 2, 930), "Check your bins every 60 days  ·  gear.frc2429.org", font=font(46, True), fill=RED, anchor="mm")
        d.text((W / 2, 1000), "Sign in with your @lacanadaengineeringclub.org e-mail  ·  all team sites: team.frc2429.org", font=font(34), fill=DIM,
               anchor="mm")
    p = OUT / f"{scene['id']}_card.png"; im.save(p); return p


# ---------------------------------------------------------------------------------------------------------------- the demo app
import httpx, uvicorn
from gear_web.app import create_app
from gear_web.config import Settings

STUDENT = "ana.r@lacanadaengineeringclub.org"     # made up: the demo's student
MENTOR = "coach@lacanadaengineeringclub.org"
ROSTER_KEY = "demo-roster-key-0123456789"          # the demo's shared key: Skill2429's video uses it to make a student leader
STUDENT_H = {"Cf-Access-Jwt-Assertion": STUDENT}   # the demo app takes the e-mail as its own token (no Cloudflare in the demo)
data = Path(tempfile.mkdtemp())
srv = uvicorn.Server(uvicorn.Config(create_app(Settings(data_dir=data, cf_team_domain="demo", cf_aud="demo", admin_emails=MENTOR, roster_key=ROSTER_KEY,
                                                        public_url="https://gear.frc2429.org", read_docs=False), verifier=lambda t: t),
                                    host="127.0.0.1", port=8790, log_level="warning"))
threading.Thread(target=srv.run, daemon=True).start(); time.sleep(3)
B = "http://127.0.0.1:8790"
A = {"Cf-Access-Jwt-Assertion": MENTOR, "X-Gear-Who": "Coach"}
api = httpx.Client(base_url=B, timeout=60, headers=A)
api.put("/api/skills/me", json={"name": "Coach R"}).raise_for_status()     # names come from the team list, not from a phone
cats = {c["name"]: c["id"] for c in api.get("/api/categories").json()}
BINS = [("B-001", "Hex Bore Gears", "Hex Bore Gears", "rack 1, shelf 1"), ("B-002", "Specialty Gears", "Specialty Gears", "rack 1, shelf 1"),
        ("B-010", "#25 Sprockets", "Sprockets", "rack 1, shelf 2"), ("B-020", "HTD Belts", "HTD Belts", "rack 1, shelf 3"),
        ("B-021", "HTD Pulleys", "HTD Pulleys", "rack 1, shelf 3"), ("B-030", "Kraken Motors", "Motors & Electronics", "rack 1, shelf 4")]
for code, name, cat, spot in BINS:
    api.post("/api/bins", json={"code": code, "name": name, "category_id": cats[cat], "spot": spot})
uid = {b["code"]: b["uid"] for b in api.get("/api/bins").json()}


def stock_the_rest():
    """Off camera, between scenes: the other bins have had their first count too."""
    for code, parts in {"B-001": [("0709", 3), ("0188", 2), ("0720", 2)], "B-010": [("0576", 4)], "B-020": [("0618", 3), ("0625", 2), ("0511", 4)]}.items():
        for sku, n in parts:
            api.post(f"/api/bins/{code}/add", json={"sku": sku, "qty": n})
    if not any(i["name"].startswith("Kraken X60") for i in api.get("/api/items", params={"q": "kraken"}).json()):
        api.post("/api/items", json={"name": "Kraken X60 motor (Talon FX)", "sku": "WCP-0940", "vendor": "WCP", "unit_cost": 199.99,
                                     "category_id": cats["Motors & Electronics"], "bin": "B-030", "qty": 2})


# ---------------------------------------------------------------------------------------------------------------- recording
TAP_JS = """
window.__tap = (x, y) => { const d = document.createElement('div');
  d.style.cssText = `position:fixed;left:${x - 22}px;top:${y - 22}px;width:44px;height:44px;border-radius:50%;background:rgba(31,111,235,.35);
    border:3px solid rgba(31,111,235,.9);z-index:99999;pointer-events:none;transition:transform .45s,opacity .45s;`;
  document.body.appendChild(d); requestAnimationFrame(() => { d.style.transform = 'scale(1.7)'; d.style.opacity = '0'; });
  setTimeout(() => d.remove(), 600); };
"""


class Rec:
    """Times the actions to the narration and shows a circle where a finger would tap."""
    def __init__(self, pg, dur):
        self.pg, self.dur, self.t0 = pg, dur, None

    def start(self):
        self.t0 = time.time()

    async def at(self, frac):               # wait until this share of the narration has been spoken
        wait = self.t0 + frac * self.dur - time.time()
        if wait > 0:
            await asyncio.sleep(wait)

    async def tap(self, sel, nth=0):
        loc = self.pg.locator(sel).nth(nth)
        await loc.scroll_into_view_if_needed()
        bb = await loc.bounding_box()
        await self.pg.evaluate(f"__tap({bb['x'] + bb['width'] / 2}, {bb['y'] + bb['height'] / 2})")
        await asyncio.sleep(0.25)
        await loc.click()

    async def type(self, sel, text, delay=110):
        await self.tap(sel)
        await self.pg.locator(sel).first.type(text, delay=delay)

    async def scroll(self, y, steps=12):
        for _ in range(steps):
            await self.pg.mouse.wheel(0, y / steps); await asyncio.sleep(0.04)


CODE_PAGE = """<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{margin:0;background:#fafafa;font:17px -apple-system,system-ui,'Segoe UI',sans-serif;color:#1d1d1f}
.mail{margin:22px 16px;padding:14px 16px;background:#fff;border:1px solid #e3e3e3;border-radius:14px;box-shadow:0 2px 8px rgba(0,0,0,.06)}
.mail small{color:#777}.mail b{letter-spacing:.18em;font-size:24px}
.box{margin:28px 16px;padding:26px 22px;background:#fff;border:1px solid #e3e3e3;border-radius:14px}
h2{margin:0 0 6px;font-size:24px}p{color:#666;margin:0 0 18px}
input{width:100%;box-sizing:border-box;font-size:28px;letter-spacing:.3em;padding:12px;border:1px solid #ccc;border-radius:10px;text-align:center}
button{margin-top:16px;width:100%;padding:14px;font-size:18px;color:#fff;background:#1f6feb;border:0;border-radius:10px}
.tag{margin:0 16px;color:#888;font-size:13px}</style></head><body>
<div class="tag">illustration: your club inbox, then the code box</div>
<div class="mail"><small>Your club e-mail</small><br>Your login code is <b>482917</b></div>
<div class="box"><h2>Enter the code</h2><p>sent to ana.r@lacanadaengineeringclub.org</p><input id="code" inputmode="numeric" maxlength="6">
<button id="go">Sign in</button></div>
<script>""" + TAP_JS + """</script></body></html>"""


async def act_signin(r: Rec):
    pg = r.pg
    await r.at(0.17); await r.type("input[type=email]", STUDENT, delay=70)
    await r.at(0.30)                                   # the tap is shown, never made: no login code is really sent
    bb = await pg.locator("button").first.bounding_box()
    await pg.evaluate(f"__tap({bb['x'] + bb['width'] / 2}, {bb['y'] + bb['height'] / 2})")
    await pg.wait_for_timeout(600)
    await pg.set_content(CODE_PAGE)
    await r.at(0.42); await r.type("#code", "482917", delay=160)
    await r.at(0.50); await r.tap("#go")
    await pg.set_extra_http_headers(STUDENT_H)
    await pg.goto(B + "/#settings"); await pg.wait_for_timeout(900)
    await r.at(0.63); await r.type("input[name=name]", "Ana R")
    await r.at(0.72); await r.tap("form#me button.primary")
    await r.at(0.86); await pg.goto(B + "/#home"); await pg.wait_for_timeout(600)


async def act_count(r: Rec):
    pg = r.pg
    for i, (sku, n) in enumerate((("1754", "4"), ("0565", "2"), ("1420", "3"))):
        await r.at([0.30, 0.62, 0.80][i])
        await r.type("#qsku", sku, delay=170)
        await pg.wait_for_timeout(900)
        await pg.keyboard.press("Enter"); await pg.wait_for_timeout(250)
        await pg.keyboard.type(n, delay=150); await pg.wait_for_timeout(300)
        await pg.keyboard.press("Enter"); await pg.wait_for_timeout(700)
    await r.at(0.90); await r.scroll(520)


async def act_check(r: Rec):
    pg = r.pg
    await r.at(0.30); await r.scroll(320)
    await r.at(0.42); await r.tap("a[href='#bincheck/B-021'] button")
    await pg.wait_for_timeout(800)
    await r.at(0.58); await r.tap("button[data-ok='0']")
    await r.at(0.65); await r.tap("button[data-k='1'][data-d='-1']")
    await r.at(0.72); await r.tap("button[data-ok='2']")
    await r.at(0.80); await r.tap("#save")
    await pg.wait_for_timeout(500)


async def act_find(r: Rec):
    pg = r.pg
    await r.at(0.18); await r.tap(".chips a:has-text('Belts, Chain & Gears')")
    await r.at(0.26); await r.tap(".chips a:has-text('Belts & Pulleys')")
    await r.at(0.34); await r.tap(".chips a:has-text('HTD Pulleys')")
    await pg.wait_for_timeout(600); await r.scroll(260)
    await r.at(0.52); await pg.goto(B + "/#items"); await pg.wait_for_timeout(500)
    await r.type("#q", "36t hex", delay=150)
    await pg.wait_for_timeout(1400)
    await pg.locator("table").first.scroll_into_view_if_needed(); await r.scroll(180)
    await r.at(0.85); await r.tap("#stk"); await pg.wait_for_timeout(900); await r.scroll(300)


async def act_wish(r: Rec):
    pg = r.pg
    await r.at(0.14); await r.type("input[name=description]", "Kraken X60 motor", delay=120)
    await r.at(0.26); await r.type("input[name=purpose]", "2027 drivetrain", delay=100)
    await r.at(0.36); await pg.locator("input[name=qty]").fill(""); await r.type("input[name=qty]", "2")
    await r.type("input[name=unit_price]", "199.99", delay=100)
    await r.at(0.44); await r.type("input[name=sku]", "WCP-0940", delay=110)
    await r.at(0.50); await pg.locator("#sim").scroll_into_view_if_needed()
    await r.at(0.82); await r.tap("#nw button.primary")
    await pg.wait_for_timeout(900)


ACTS = {"02_signin": ("https://gear.frc2429.org/", act_signin, False), "04_count": ("/x/{B-021}", act_count, True), "05_check": ("#check", act_check, True),
        "07_find": ("#items", act_find, True), "08_wish": ("#wish", act_wish, True)}


def record(scene, dur) -> tuple[Path, float]:
    """The phone screen, captured straight from Chrome at 2x (780 x 1688) whenever it changes, made into a 30 fps video."""
    return asyncio.run(_record(scene, dur))


async def _record(scene, dur):
    from playwright.async_api import async_playwright
    start, act, signed_in = ACTS[scene["id"]]
    fdir = OUT / ("frames_" + scene["id"]); fdir.mkdir(exist_ok=True)
    for f in fdir.glob("*"):
        f.unlink()
    frames = []
    async with async_playwright() as p:
        br = await p.chromium.launch(channel="chrome", headless=True)
        dev = {k: v for k, v in p.devices["iPhone 13"].items() if k != "default_browser_type"}
        dev["device_scale_factor"] = 2
        ctx = await br.new_context(**dev)
        init = "localStorage.setItem('g2429.theme', JSON.stringify('light'));" + (
            "localStorage.setItem('g2429.name', JSON.stringify('Ana R'));" if signed_in is True else "")
        await ctx.add_init_script(init + TAP_JS)
        if signed_in:                                  # every request carries the sign-in, as Cloudflare would add it: the student's,
            await ctx.set_extra_http_headers(signed_in if isinstance(signed_in, dict) else STUDENT_H)     # or the headers given
        pg = await ctx.new_page()
        url = start if start.startswith("http") else B + "/" + (start if start.startswith("#") else start.replace("{B-021}", uid["B-021"]).lstrip("/"))
        await pg.goto(url); await pg.wait_for_timeout(1200)
        cdp = await ctx.new_cdp_session(pg)

        def on_frame(ev):
            frames.append((time.time(), base64.b64decode(ev["data"])))
            asyncio.ensure_future(cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]}))
        cdp.on("Page.screencastFrame", on_frame)
        await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": 780, "maxHeight": 1688, "everyNthFrame": 1})
        await pg.wait_for_timeout(400)
        r = Rec(pg, dur); r.start()
        await act(r)
        await r.at(1.0); await pg.wait_for_timeout(1500)
        await cdp.send("Page.stopScreencast")
        t_end = time.time()
        await br.close()
    # a concat list: each frame shown until the next one arrived
    lines = []
    for i, (ts, data) in enumerate(frames):
        f = fdir / f"{i:05d}.jpg"; f.write_bytes(data)
        nxt = frames[i + 1][0] if i + 1 < len(frames) else t_end
        lines.append(f"file '{f.as_posix()}'\nduration {max(nxt - ts, 0.001):.4f}\n")
    lines.append(f"file '{(fdir / f'{len(frames) - 1:05d}.jpg').as_posix()}'\n")
    (fdir / "list.txt").write_text("".join(lines))
    vid = OUT / f"phone_{scene['id']}.mp4"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(fdir / "list.txt"),
                    "-vf", "fps=30,scale=780:1688:flags=lanczos,format=yuv420p", "-c:v", "libx264", "-crf", "16", "-preset", "fast", str(vid)], check=True)
    return vid, r.t0 - frames[0][0]


# ---------------------------------------------------------------------------------------------------------------- tape label for scene 3
def label_png() -> Path:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True); ctx = br.new_context(extra_http_headers=STUDENT_H)
        pg = ctx.new_page(); pg.goto(B + "/#home"); pg.wait_for_timeout(800)
        b64 = pg.evaluate("""async (u) => { const [blob] = await tapeImages([{qr: `/qr/bin/${u}.svg`, big: "B-021", name: "HTD Pulleys"}],
            "gear.frc2429.org"); const b = new Uint8Array(await blob.arrayBuffer()); let s = ""; for (const x of b) s += String.fromCharCode(x);
            return btoa(s); }""", uid["B-021"])
        br.close()
    p = OUT / "label.png"; p.write_bytes(base64.b64decode(b64)); return p


# ---------------------------------------------------------------------------------------------------------------- putting it together
LEAD, TAIL = 0.5, 0.9


def render(scene, wav, dur, bg, video=None, offset=0.0) -> Path:
    total = LEAD + dur + TAIL
    out = OUT / f"{scene['id']}.mp4"
    audio = ["-i", str(wav)]
    af = f"[{2 if video else 1}:a]adelay={int(LEAD * 1000)}:all=1,apad,atrim=0:{total:.3f},aresample=48000[a]"
    if video:
        vf = (f"[1:v]fps=30,scale={PH_W}:{PH_H}:flags=lanczos,setsar=1,tpad=start_mode=clone:start_duration={LEAD}:stop_mode=clone:stop_duration=30[ph];"
              f"[0:v][ph]overlay={PH_X}:{PH_Y}:shortest=0,format=yuv420p[v]")
        inputs = ["-loop", "1", "-framerate", "30", "-i", str(bg), "-ss", f"{offset:.3f}", "-i", str(video)] + audio
    else:
        vf = "[0:v]fps=30,format=yuv420p[v]"
        inputs = ["-loop", "1", "-framerate", "30", "-i", str(bg)] + audio
    cmd = [FFMPEG, "-y", "-loglevel", "error"] + inputs + ["-filter_complex", vf + ";" + af, "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", "30", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    return out


def written(text):
    """Captions read better with numbers and names written the usual way (the narration spells them out for the voice)."""
    for a, b in (("gear dot F R C twenty-four twenty-nine dot org", "gear.frc2429.org"),
                 ("team dot F R C twenty-four twenty-nine dot org", "team.frc2429.org"),
                 ("at la canyada engineering club dot org", "@lacanadaengineeringclub.org"), ("six-digit", "6-digit"),
                 ("twenty-four twenty-nine", "2429"),
                 ("twenty twenty-seven", "2027"), ("thirty six T hex", "36t hex"), ("Q R", "QR"), ("W C P", "WCP"), ("H T D", "HTD"),
                 ("sixty days", "60 days")):
        text = text.replace(a, b)
    return text


def captions(narr, dur, start, write=written):
    """One cue per sentence, keeping its own ? or !, timed by its share of the SPOKEN characters (the voice says "twenty-four
    twenty-nine", the caption shows "2429": timing by the written text would run ahead of the voice)."""
    said = [s.strip() for s in re.split(r"(?<=[.!?])\s+", narr) if s.strip()]
    n = sum(len(s) for s in said); t = start; cues = []
    for s in said:
        d = dur * len(s) / n; cues.append((t, t + d, write(s))); t += d
    return cues


def srt_time(t):
    ms = int(round(t * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def main():
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    lab = label_png()
    parts, cues, clock = [], [], 0.0
    stocked = False
    for sc in SCENES:
        wav, dur = voice(sc)
        if sc["id"] >= "05_check" and not stocked:
            stock_the_rest(); stocked = True
        mp4 = OUT / f"{sc['id']}.mp4"
        if not only or only == sc["id"] or not mp4.exists():
            if sc["kind"] == "phone":
                bg = phone_bg(sc); vid, off = record(sc, dur)
                render(sc, wav, dur, bg, vid, off)
            else:
                render(sc, wav, dur, card(sc, lab))
            print(f"{sc['id']}: {dur:.1f}s narration")
        parts.append(mp4)
        cues += captions(sc["narr"], dur, clock + LEAD)
        clock += LEAD + dur + TAIL
    lst = OUT / "list.txt"; lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    final = HERE.parent / "Gear2429_Student_Tutorial.mp4"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(final)],
                   check=True)
    (HERE.parent / "Gear2429_Student_Tutorial.srt").write_text(
        "".join(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{s}\n\n" for i, (a, b, s) in enumerate(cues, 1)), encoding="utf-8")
    (HERE.parent / "Gear2429_Student_Tutorial.vtt").write_text(          # the same captions for the app's Help page (<track>)
        "WEBVTT\n\n" + "".join(f"{srt_time(a).replace(',', '.')} --> {srt_time(b).replace(',', '.')}\n{s}\n\n" for a, b, s in cues),
        encoding="utf-8")
    print(f"total {clock:.1f}s = {int(clock // 60)}:{int(clock % 60):02d}  ->  {final}")


if __name__ == "__main__":
    main()

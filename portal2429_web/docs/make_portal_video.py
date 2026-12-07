"""Team2429 intro for new students: a narrated 1920x1080 MP4 under 3 minutes: how to sign in, and what each team site is for.

It reuses the tools of Gear2429's tutorial (gear2429_web/docs/video_src/make_video.py: voice, phone frame, recorder, ffmpeg) and its
demo Gear/Skill server, and runs a demo copy of this portal next to it.  The sign-in scene opens the team's real Cloudflare page
(so it needs the internet) and types a made-up student address without pressing "Send login code".  Nothing real is shown.

    python make_portal_video.py [--only tm_02_signin]        (same needs and GEAR_VIDEO_WORK folder as make_video.py)

Writes ../static/team2429_intro.mp4 and .vtt (the portal's /help page plays them) and ../docs/team2429_intro.srt (YouTube).
"""
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORTAL, GUI = HERE.parent, HERE.parent.parent
sys.path[:0] = [str(GUI / "gear2429_web" / "docs" / "video_src"), str(PORTAL)]

import uvicorn
from PIL import Image

import make_video as mv
import make_skill_video as sk                    # its seed(): six made-up students with some skills signed off
from portal_web.app import Settings, create_app

mv.BRAND, mv.LOGO_COLOR = "Team", mv.SITES["portal2429_web"][0]       # the team red
W, H, INK, DIM, BLUE, RED, font = mv.W, mv.H, mv.INK, mv.DIM, mv.BLUE, mv.RED, mv.font
P = "http://127.0.0.1:8792"
srv = uvicorn.Server(uvicorn.Config(create_app(Settings({"CF_ACCESS_TEAM_DOMAIN": "demo", "CF_ACCESS_AUD": "demo"}), verifier=lambda t: t),
                                    host="127.0.0.1", port=8792, log_level="warning"))
threading.Thread(target=srv.run, daemon=True).start(); time.sleep(2)

SCENES = [
    dict(id="tm_01_intro", kind="intro",
         narr="Welcome to team twenty-four twenty-nine! Our team runs its own web apps, for parts, skills, scouting and match replays. "
              "They all start from one page, our main portal: team dot F R C twenty-four twenty-nine dot org. "
              "This video shows you how to sign in, and what each app is for."),
    dict(id="tm_02_signin", kind="phone", step="1", title="Sign in at the main portal",
         bullets=["Open team.frc2429.org", "Your club e-mail:", "  …@lacanadaengineeringclub.org", "Type the 6-digit code from your inbox",
                  "Signed in for a month, on every site", "Never share your login code"],
         narr="Open team dot F R C twenty-four twenty-nine dot org on your phone. A Cloudflare page asks for your e-mail. "
              "Type your club address, the one ending in at la canyada engineering club dot org, and tap Send login code. "
              "A personal or school address will not work. Now open your club e-mail, find the six-digit code, and type it in. "
              "That is all. There is no password to remember. You stay signed in for a month, on every team site. "
              "This is the main portal: one tile for each app. Add it to your home screen, and never share your login code."),
    dict(id="tm_03_gear", kind="phone", step="2", title="Gear2429: parts and tools",
         bullets=["What we have, and which bin", "Scan a bin's label", "Log what you take", "Wish list for the robot", "Mentors order. You don't."],
         narr="Gear twenty-four twenty-nine knows every part and tool in the shop and in the pit. Scan the label on a bin to see what is inside. "
              "When you take a part, log it. When the robot needs something we do not have, put it on the wish list. Mentors place the orders."),
    dict(id="tm_04_skill", kind="phone", step="3", title="Skill2429: what you can do",
         bullets=["Your skills, as trees", "Safety comes first", "Learn it, show a mentor", "They sign it off", "See what to learn next"],
         narr="Skill twenty-four twenty-nine shows the skills you can learn here, as trees: safety, build, design, electrical, programming and more. "
              "Finish Safety first. It opens the other trees. Learn a skill, show a mentor, and they sign it off."),
    dict(id="tm_05_scout", kind="app", step="4", title="Scout2429: scouting", logo=mv.SITES["scout2429_web"][0], color=(47, 168, 107),
         bullets=["At competitions, on your phone", "Record what each robot does", "Interview teams in their pits", "Works with a weak signal",
                  "Feeds the match briefs and the pick list"],
         narr="Scout twenty-four twenty-nine is for competitions. You watch a match and record what each robot did, right on your phone, "
              "even with a weak signal. Your notes become the match briefs for our drive team, and the pick list for alliance selection."),
    dict(id="tm_06_scope", kind="app", step="5", title="Scope2429: match replays", logo=mv.SITES["scope2429_web"][0], color=(47, 125, 225),
         bullets=["Our robot's matches, replayed", "From the robot's own logs", "Next to the match video", "Battery reports", "A display for the pit"],
         narr="Scope twenty-four twenty-nine replays our robot's matches from its own logs, next to the match video. "
              "You can see what the robot saw and did, find out what went wrong, and check how each battery held up."),
    dict(id="tm_07_outro", kind="outro",
         narr="That is the tour! Gear and Skill each have a Help page, with a short video of their own. "
              "Always start at the main portal, team dot F R C twenty-four twenty-nine dot org. If signing in does not work, open its Help page, or ask a mentor. "
              "Welcome to the team!"),
]
SAID = (("team dot F R C twenty-four twenty-nine dot org", "team.frc2429.org"), ("at la canyada engineering club dot org", "@lacanadaengineeringclub.org"),
        ("Gear twenty-four twenty-nine", "Gear2429"), ("Skill twenty-four twenty-nine", "Skill2429"), ("Scout twenty-four twenty-nine", "Scout2429"),
        ("Scope twenty-four twenty-nine", "Scope2429"), ("twenty-four twenty-nine", "2429"), ("six-digit", "6-digit"))


def written(text):
    for a, b in SAID:
        text = text.replace(a, b)
    return text


# ---------------------------------------------------------------------------------------------------------------- the cards
def card(scene):
    im, d = mv.base()
    k = scene["kind"]
    if k == "intro":
        lg = mv.logo(260); im.paste(lg, (W // 2 - 130, 170), lg)
        f = font(150, True); w1 = d.textlength("Team", font=f); w2 = d.textlength("2429", font=f)
        d.text((W / 2 - (w1 + w2) / 2, 470), "Team", font=f, fill=INK); d.text((W / 2 - (w1 + w2) / 2 + w1, 470), "2429", font=f, fill=BLUE)
        d.text((W / 2, 690), "The team's main portal: how to sign in, and what each site is for", font=font(52), fill=DIM, anchor="mm")
        x = 250
        for name, col in (("Gear2429", (224, 168, 0)), ("Skill2429", (142, 91, 217)), ("Scout2429", (47, 168, 107)), ("Scope2429", (47, 125, 225))):
            d.rounded_rectangle([x, 800, x + 320, 900], radius=18, fill="white"); d.rounded_rectangle([x, 800, x + 320, 814], radius=7, fill=col)
            d.text((x + 160, 858), name, font=font(44, True), fill=INK, anchor="mm"); x += 367
    elif k == "app":
        icon = mv.logo(420, scene["logo"])
        d.rounded_rectangle([170, 230, 730, 850], radius=40, fill="white"); d.rounded_rectangle([170, 230, 730, 262], radius=16, fill=scene["color"])
        im.paste(icon, (240, 300), icon)
        d.text((450, 770), scene["title"].split(":")[0], font=font(64, True), fill=INK, anchor="mm")
        x = 860
        d.ellipse([x, 150, x + 96, 246], fill=BLUE); d.text((x + 48, 196), scene["step"], font=font(58, True), fill="white", anchor="mm")
        d.text((x + 125, 196), scene["title"], font=font(60, True), fill=INK, anchor="lm")
        y = 330
        for b in scene["bullets"]:
            d.ellipse([x + 8, y + 22, x + 26, y + 40], fill=BLUE); d.text((x + 50, y), b, font=font(44), fill=INK); y += 92
    elif k == "outro":
        lg = mv.logo(180); im.paste(lg, (W // 2 - 90, 110), lg)
        d.text((W / 2, 370), "team.frc2429.org", font=font(110, True), fill=INK, anchor="mm")
        d.text((W / 2, 455), "the team's main portal: start here", font=font(44), fill=DIM, anchor="mm")
        y = 540
        for a, b in (("Sign in", "your club e-mail, then the 6-digit code"), ("Stuck?", "Help on team.frc2429.org, or ask a mentor"),
                     ("Learn more", "Gear2429 and Skill2429 each have a Help page with a video")):
            d.text((330, y), a, font=font(52, True), fill=BLUE); d.text((640, y + 4), b, font=font(44), fill=INK); y += 110
        d.text((W / 2, 930), "Welcome to FRC Team 2429", font=font(50, True), fill=RED, anchor="mm")
    p = mv.OUT / f"{scene['id']}_card.png"; im.save(p); return p


# ---------------------------------------------------------------------------------------------------------------- the actions
async def act_signin(r):
    pg = r.pg
    await r.at(0.16); await r.type("input[type=email]", mv.STUDENT, delay=65)
    await r.at(0.30)                                   # the tap is shown, never made: no login code is really sent
    bb = await pg.locator("button").first.bounding_box()
    await pg.evaluate(f"__tap({bb['x'] + bb['width'] / 2}, {bb['y'] + bb['height'] / 2})")
    await pg.wait_for_timeout(600)
    await r.at(0.42); await pg.set_content(mv.CODE_PAGE)
    await r.at(0.50); await r.type("#code", "482917", delay=150)
    await r.at(0.58); await r.tap("#go")
    await pg.set_extra_http_headers(mv.STUDENT_H)
    await pg.goto(P + "/"); await pg.wait_for_timeout(600)


async def act_gear(r):
    pg = r.pg
    await r.at(0.30); await pg.goto(mv.B + "/x/" + mv.uid["B-001"]); await pg.wait_for_timeout(500)
    await r.at(0.50); await r.tap("button.qty", 0)
    await r.at(0.70); await pg.goto(mv.B + "/#wish"); await pg.wait_for_timeout(400)


async def act_skill(r):
    pg = r.pg
    await r.at(0.42); await r.tap(".tcard:has-text('Safety')")
    await pg.wait_for_timeout(500)
    await r.at(0.62); await r.tap(".tcard, .pick a:has-text('Build')")
    await r.at(0.80); await r.tap(".cat:has-text('Power tools')")


mv.ACTS.update({"tm_02_signin": ("https://team.frc2429.org/", act_signin, False), "tm_03_gear": ("#home", act_gear, True),
                "tm_04_skill": ("skills", act_skill, True)})


def main():
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    mv.stock_the_rest(); sk.seed()
    parts, cues, clock = [], [], 0.0
    for sc in SCENES:
        wav, dur = mv.voice(sc)
        mp4 = mv.OUT / f"{sc['id']}.mp4"
        if not only or only == sc["id"] or not mp4.exists():
            if sc["kind"] == "phone":
                vid, off = mv.record(sc, dur)
                mv.render(sc, wav, dur, mv.phone_bg(sc), vid, off)
            else:
                mv.render(sc, wav, dur, card(sc))
            print(f"{sc['id']}: {dur:.1f}s narration")
        parts.append(mp4)
        cues += mv.captions(sc["narr"], dur, clock + mv.LEAD, written)
        clock += mv.LEAD + dur + mv.TAIL
    lst = mv.OUT / "tm_list.txt"; lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    final = PORTAL / "static" / "team2429_intro.mp4"
    subprocess.run([mv.FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(final)],
                   check=True)
    tm = mv.srt_time
    (HERE / "team2429_intro.srt").write_text("".join(f"{i}\n{tm(a)} --> {tm(b)}\n{s}\n\n" for i, (a, b, s) in enumerate(cues, 1)), encoding="utf-8")
    (PORTAL / "static" / "team2429_intro.vtt").write_text(
        "WEBVTT\n\n" + "".join(f"{tm(a).replace(',', '.')} --> {tm(b).replace(',', '.')}\n{s}\n\n" for a, b, s in cues), encoding="utf-8")
    print(f"total {clock:.1f}s = {int(clock // 60)}:{int(clock % 60):02d}  ->  {final}")
    assert clock <= 180, "over 3 minutes: shorten the narration"


if __name__ == "__main__":
    main()

"""Skill2429 student tutorial: a narrated 1920x1080 MP4 of about 3 minutes, recorded from a demo copy of the app on an iPhone-sized
screen.  It reuses make_video.py's tools (voice, phone frame, recorder, ffmpeg steps) and its demo server, which also serves /skills.
Every name and address in it is made up.

    python make_skill_video.py [--only sk_03_tree]        (same needs and GEAR_VIDEO_WORK folder as make_video.py)

Writes ../Skill2429_Student_Tutorial.mp4, .srt (YouTube) and .vtt (the Help page of Skill2429).
"""
import subprocess
import sys

import httpx
from PIL import Image

import make_video as mv

mv.BRAND = "Skill"
W, H, INK, DIM, BLUE, RED, font = mv.W, mv.H, mv.INK, mv.DIM, mv.BLUE, mv.RED, mv.font
GREEN, AMBER = (26, 127, 55), (179, 89, 0)
CLUB = "lacanadaengineeringclub.org"
ANA = mv.STUDENT
MENTOR_H = {"Cf-Access-Jwt-Assertion": mv.MENTOR, "X-Gear-Who": "Coach%20R"}
LEADER_H = {}                                           # Ben K, the build leader: filled in by seed()

SCENES = [
    dict(id="sk_01_intro", kind="intro",
         narr="Hi, team twenty-four twenty-nine! This is Skill twenty-four twenty-nine. It shows every skill you can learn on our team, "
              "from shop safety to robot code, and which ones you already have. In three minutes you will know how to read your trees, "
              "how to get a skill signed off, and what to learn next."),
    dict(id="sk_02_open", kind="phone", step="1", title="Open it",
         bullets=["team.frc2429.org", "Tap Skill2429", "Sign in: your club e-mail", "You are on the list", "Your skills: one card per tree"],
         narr="Open the team page, team dot F R C twenty-four twenty-nine dot org, and tap Skill twenty-four twenty-nine. "
              "You sign in with your club e-mail, the same way as for Gear. The first time you open it, you are added to the team's list. "
              "At the top are your skills: one card for each tree, like Safety, Build, Electrical and Programming, with how far along you are."),
    dict(id="sk_03_tree", kind="phone", step="2", title="Read a tree",
         bullets=["Tap a tree", "Boxes are groups of skills", "Lines: what comes first", "Tap a box for its skills", "Each skill says what to show"],
         narr="Tap a tree to open it. Each box is a group of skills, and the lines show what comes first. "
              "Here, Hand tools and fasteners is finished, so Power tools and Mechanisms are open. Machines is still locked, until Power tools is done. "
              "Tap a box to see its skills. Every skill says exactly what you have to show a mentor. "
              "A green check means complete. Half a circle means you are working on it. A blue circle means it is open, and ready to learn."),
    dict(id="sk_04_states", kind="states", step="3", title="What the marks mean",
         narr="So there are four marks. Complete: a mentor signed it off. In progress: you have started. Open: you can learn it now. "
              "And locked: something else comes first. Safety comes before everything in the shop. "
              "Until your Safety tree is one hundred percent, Build, Design, Electrical, Programming and Competition stay locked."),
    dict(id="sk_05_ask", kind="phone", step="4", title="Ask for a sign-off",
         bullets=["Learn it, practice it", "Open the skill", "Tap Ask for sign-off", "It says: asked, with the date", "Take it back any time"],
         narr="How do you get a skill? Learn it, practice it, then show someone who can sign it off. "
              "When you are ready, open the skill and tap Ask for sign-off. "
              "The skill now says asked for sign-off, with the date, and the mentors and leaders who sign that tree can see it waiting. "
              "Changed your mind? Tap Take back my request."),
    dict(id="sk_06_answer", kind="phone", step="5", title="Who signs off",
         bullets=["Mentors sign off", "So do student leaders", "Build leader: Build", "Programming leader: Programming", "Never their own skills"],
         narr="Who signs off? Mentors do. And so do student leaders, for the tree a mentor gave them. "
              "The build leader signs off Build, and the programming leader signs off Programming. "
              "This is a leader's screen. The overview says a skill is waiting. Open it, and the request is at the top of the Sign off page. "
              "When the student has shown you the skill, tap Complete. It is saved with your name and the date. "
              "If it is not right yet, tap Not yet, and the request is cleared. "
              "Leaders never sign off their own skills: ask a mentor or another leader."),
    dict(id="sk_07_team", kind="phone", step="6", title="See the team",
         bullets=["Overview: the whole team", "Find who has a skill", "Ask them to teach you", "Teaching is a skill too"],
         narr="The overview also shows the whole team. Looking for someone who knows the band saw, or robot code? "
              "Find a teammate who has that skill, and ask them to show you. "
              "And when you teach a newer member, that counts too. Teaching is a skill in the Team tree."),
    dict(id="sk_08_outro", kind="rules",
         narr="That is it! Three things to remember. Safety first: finish that tree before anything else. "
              "Show, don't tell: a mentor or a leader signs off what they have seen you do. And pick what is open, and ask to learn it. "
              "Now open Skill twenty-four twenty-nine, and find your next skill!"),
]
SAID = (("team dot F R C twenty-four twenty-nine dot org", "team.frc2429.org"), ("Skill twenty-four twenty-nine", "Skill2429"),
        ("twenty-four twenty-nine", "2429"), ("one hundred percent", "100%"))


def written(text):
    for a, b in SAID:
        text = text.replace(a, b)
    return text


# ---------------------------------------------------------------------------------------------------------------- the cards
def step_head(d, x, scene, y=150):
    d.ellipse([x, y, x + 96, y + 96], fill=BLUE)
    d.text((x + 48, y + 46), scene["step"], font=font(58, True), fill="white", anchor="mm")
    d.text((x + 125, y + 46), scene["title"], font=font(66, True), fill=INK, anchor="lm")


def card(scene):
    im, d = mv.base()
    k = scene["kind"]
    if k == "intro":
        lg = mv.logo(260)
        im.paste(lg, (W // 2 - 130, 190), lg)
        f = font(150, True); w1 = d.textlength("Skill", font=f); w2 = d.textlength("2429", font=f)
        d.text((W / 2 - (w1 + w2) / 2, 500), "Skill", font=f, fill=INK); d.text((W / 2 - (w1 + w2) / 2 + w1, 500), "2429", font=f, fill=BLUE)
        d.text((W / 2, 720), "Student tutorial: your trees, getting signed off, what to learn next", font=font(52), fill=DIM, anchor="mm")
        d.text((W / 2, 800), "FRC Team 2429", font=font(44, True), fill=RED, anchor="mm")
    elif k == "states":
        step_head(d, 140, scene, 110)
        rows = [("✓", GREEN, True, "Complete", "a mentor signed it off"), ("◐", AMBER, False, "In progress", "you have started"),
                ("", BLUE, False, "Open", "you can learn it now"), ("🔒", DIM, False, "Locked", "something else comes first")]
        y = 300
        for mark, col, filled, name, what in rows:
            d.rounded_rectangle([140, y - 16, W - 140, y + 112], radius=18, fill="white")
            d.ellipse([180, y, 276, y + 96], fill=col if filled else "white", outline=col, width=7)
            if mark == "✓":
                d.line([(204, y + 50), (222, y + 68), (254, y + 30)], fill="white", width=10, joint="curve")
            elif mark == "◐":
                d.pieslice([200, y + 20, 256, y + 76], 90, 270, fill=col)
            elif mark == "🔒":
                d.rounded_rectangle([208, y + 44, 248, y + 74], radius=5, fill=col); d.arc([214, y + 22, 242, y + 60], 180, 360, fill=col, width=7)
            d.text((320, y + 6), name, font=font(60, True), fill=INK); d.text((760, y + 18), what, font=font(46), fill=DIM)
            y += 150
        d.text((140, y + 14), "Safety first: it opens Build, Design, Electrical, Programming and Competition.", font=font(40, True), fill=RED)
    elif k == "rules":
        d.text((W / 2, 170), "Three things", font=font(90, True), fill=INK, anchor="mm")
        y = 300
        for n, a, b in (("1", "Safety first.", "finish that tree before anything else"), ("2", "Show, don't tell.", "a mentor or leader signs off what they saw you do"),
                        ("3", "Pick what is open.", "and ask a mentor or a teammate to teach you")):
            d.ellipse([300, y, 410, y + 110], fill=BLUE); d.text((355, y + 55), n, font=font(64, True), fill="white", anchor="mm")
            d.text((460, y + 2), a, font=font(64, True), fill=INK); d.text((462, y + 78), b, font=font(40), fill=DIM)
            y += 190
        d.text((W / 2, 930), "team.frc2429.org  →  Skill2429", font=font(46, True), fill=RED, anchor="mm")
        d.text((W / 2, 1000), "Sign in with your @lacanadaengineeringclub.org e-mail", font=font(34), fill=DIM, anchor="mm")
    p = mv.OUT / f"{scene['id']}_card.png"; im.save(p); return p


# ---------------------------------------------------------------------------------------------------------------- the demo team
def seed():
    api = httpx.Client(base_url=mv.B, timeout=60)
    hdr = lambda e, n: {"Cf-Access-Jwt-Assertion": e, "X-Gear-Who": n.replace(" ", "%20")}
    people = [(ANA, "Ana R")] + [(f"{n.split()[0].lower()}.{n.split()[1].lower()}@{CLUB}", n) for n in ("Ben K", "Chris M", "Dana P", "Eli S", "Fay T")]
    for e, n in people:                               # each one on the team list, with their name (names follow the sign-in e-mail)
        api.get("/api/skills/state", headers=hdr(e, n)).raise_for_status()
        api.put("/api/skills/me", json={"name": n}, headers=hdr(e, n))
    st = api.get("/api/skills/state", headers=MENTOR_H).json()
    keys = {t["key"]: [k["key"] for c in t["categories"] for k in c["skills"]] for t in st["set"]["trees"]}
    ids = [e for e, _ in people]

    def mark(who, skills, status="complete"):
        api.post("/api/skills/progress", json={"people": who, "skills": skills, "status": status}, headers=MENTOR_H).raise_for_status()
    mark(ids[:4], keys["safety"]); mark(ids[4:5], keys["safety"][:6])
    mark(ids[:1], keys["build"][:7]); mark(ids[:1], ["bld-bandsaw"], "in-progress"); mark(ids[:1], keys["team"][:1])
    mark(ids[1:3], keys["programming"][:8]); mark(ids[2:3], keys["build"][:10]); mark(ids[3:4], keys["electrical"][:9]); mark(ids[1:2], keys["team"][:3])
    # Ben is the build leader: a mentor gave him the Build tree on the roster.  Others have asked for sign-offs (Ben sees only Build's).
    api.post("/roster/edit", headers={"X-Roster-Key": mv.ROSTER_KEY, "X-Roster-As": mv.MENTOR},
             json={"id": ids[1], "category": "leader", "role": "Build lead", "signs": ["build"]}).raise_for_status()
    for who, skill in ((ids[2], "bld-3dprint"), (ids[3], "bld-measure"), (ids[3], "prg-env")):
        api.post("/api/skills/request", json={"skill": skill}, headers=hdr(who, "x")).raise_for_status()
    LEADER_H.update(hdr(ids[1], "Ben K"))


def prep_ask(asked: bool):
    """Ana has (or has not yet) asked for her band saw sign-off, whatever order the scenes are made in."""
    httpx.post(f"{mv.B}/api/skills/request", json={"skill": "bld-bandsaw", "on": asked}, headers={"Cf-Access-Jwt-Assertion": ANA}).raise_for_status()


# ---------------------------------------------------------------------------------------------------------------- the actions
async def act_open(r):
    await r.at(0.62); await r.scroll(260)
    await r.at(0.90); await r.scroll(-260)


async def act_tree(r):
    pg = r.pg
    await r.at(0.05); await r.tap(".tcard:has-text('Build')")
    await pg.wait_for_timeout(500)
    await r.at(0.46); await r.tap(".cat:has-text('Power tools')")
    await r.at(0.62); await r.scroll(330)
    await r.at(0.84); await r.scroll(240)


async def act_ask(r):
    pg = r.pg
    await r.at(0.30); await pg.locator("[data-ask='bld-bandsaw']").first.scroll_into_view_if_needed(); await r.scroll(120)
    await r.at(0.48); await r.tap("[data-ask='bld-bandsaw']")
    await pg.wait_for_timeout(700)
    await r.at(0.70); await r.scroll(-80)               # the skill now says: asked for sign-off, with the date


async def act_answer(r):
    pg = r.pg
    await r.at(0.34); await r.tap(".tip a[href='#signoff']")          # the overview's "skills waiting for sign-off"
    await pg.wait_for_timeout(500)
    await r.at(0.60); await r.tap("[data-ok$='|bld-bandsaw']")        # the leader signs it off
    await pg.wait_for_timeout(700)
    await r.at(0.82); await r.tap("[data-no$='|bld-3dprint']")        # and "not yet" on another
    await pg.wait_for_timeout(600)


async def act_team(r):
    await r.at(0.08); await r.scroll(560)
    await r.at(0.30); await r.scroll(520)               # down to the table of students


mv.ACTS.update({"sk_02_open": ("skills", act_open, True), "sk_03_tree": ("skills", act_tree, True),
                "sk_05_ask": (f"skills#tree/build/{ANA}/power", act_ask, True), "sk_06_answer": ("skills", act_answer, LEADER_H),
                "sk_07_team": ("skills", act_team, True)})


def main():
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    seed()
    parts, cues, clock = [], [], 0.0
    for sc in SCENES:
        wav, dur = mv.voice(sc)
        mp4 = mv.OUT / f"{sc['id']}.mp4"
        if not only or only == sc["id"] or not mp4.exists():
            if sc["id"] in ("sk_05_ask", "sk_06_answer"):
                prep_ask(sc["id"] == "sk_06_answer")           # Ana has not asked yet in the first, and has in the second
            if sc["kind"] == "phone":
                vid, off = mv.record(sc, dur)
                mv.render(sc, wav, dur, mv.phone_bg(sc), vid, off)
            else:
                mv.render(sc, wav, dur, card(sc))
            print(f"{sc['id']}: {dur:.1f}s narration")
        parts.append(mp4)
        cues += mv.captions(sc["narr"], dur, clock + mv.LEAD, written)
        clock += mv.LEAD + dur + mv.TAIL
    lst = mv.OUT / "sk_list.txt"; lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    docs = mv.HERE.parent
    final = docs / "Skill2429_Student_Tutorial.mp4"
    subprocess.run([mv.FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(final)],
                   check=True)
    tm = mv.srt_time
    (docs / "Skill2429_Student_Tutorial.srt").write_text("".join(f"{i}\n{tm(a)} --> {tm(b)}\n{s}\n\n" for i, (a, b, s) in enumerate(cues, 1)), encoding="utf-8")
    (docs / "Skill2429_Student_Tutorial.vtt").write_text(
        "WEBVTT\n\n" + "".join(f"{tm(a).replace(',', '.')} --> {tm(b).replace(',', '.')}\n{s}\n\n" for a, b, s in cues), encoding="utf-8")
    print(f"total {clock:.1f}s = {int(clock // 60)}:{int(clock % 60):02d}  ->  {final}")


if __name__ == "__main__":
    main()

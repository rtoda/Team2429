"""Make2429 tutorial: a narrated 1920x1080 MP4 of about 2 minutes, recorded from a demo copy of the app on an iPhone-sized screen.
It reuses make_video.py's tools (voice, phone frame, recorder, ffmpeg steps) and its demo server, which also serves /make.
Every name and address in it is made up.

    python make_make_video.py [--only mk_04_files]        (same needs and GEAR_VIDEO_WORK folder as make_video.py)

Writes ../Make2429_Tutorial.mp4, .srt (YouTube) and .vtt (the Video page of Make2429).
"""
import asyncio
import subprocess
import sys

import httpx

import make_video as mv

mv.BRAND = "Make"
W, H, INK, DIM, BLUE, RED, font = mv.W, mv.H, mv.INK, mv.DIM, mv.BLUE, mv.RED, mv.font
GREEN, AMBER = (26, 127, 55), (179, 89, 0)
CLUB = "lacanadaengineeringclub.org"
ANA = mv.STUDENT                                        # the designer
SAM = f"sam.t@{CLUB}"                                  # the machinist
ANA_H = {"Cf-Access-Jwt-Assertion": ANA, "X-Gear-Who": "Ana%20R"}
SAM_H = {"Cf-Access-Jwt-Assertion": SAM, "X-Gear-Who": "Sam%20T"}
MENTOR_H = {"Cf-Access-Jwt-Assertion": mv.MENTOR, "X-Gear-Who": "Coach%20R"}
NEW = "Intake pivot plate"                              # the part Ana numbers in scene 3

SCENES = [
    dict(id="mk_01_intro", kind="intro",
         narr="Hi, team twenty-four twenty-nine! This is Make twenty-four twenty-nine: the parts we cut, print and machine ourselves. "
              "In two minutes you will know how a part gets its number, how to ask the shop to make it, and how the shop keeps everyone posted."),
    dict(id="mk_02_name", kind="name",
         narr="Every part we make has a number like this one. Twenty-seven is the season. I N T is the subsystem, the intake. "
              "Zero one four is the part. And B is the revision: A the first time it is made, then B, C, and so on, each time it changes. "
              "The material goes in brackets, so Onshape's search finds every part cut from the same plate."),
    dict(id="mk_03_new", kind="phone", step="1", title="Get a number",
         bullets=["Parts → New part", "Pick the subsystem", "Say what it is", "Give it a number", "Copy the name into Onshape"],
         narr="Ready to make a part? Open Parts, and tap New part. Pick the subsystem, say what it is, the process and the material. "
              "Tap Give it a number. The page hands out the next free number, so two people never take the same one. "
              "Copy the name it shows into Onshape."),
    dict(id="mk_04_files", kind="phone", step="2", title="Add the files",
         bullets=["Files: add the DXF", "  drawing, STEP, STL too", "Each file shows its rev", "Paste the Onshape link"],
         narr="On the part's page, add the D X F under Files, and a drawing or a STEP file if it helps. "
              "Each file is marked with the part's revision. Then paste the Onshape link, and save."),
    dict(id="mk_05_ask", kind="phone", step="3", title="Ask the shop",
         bullets=["How many", "Needed by", "Priority, a note", "Ask the shop"],
         narr="Now ask the shop. Say how many, when you need them, and add a note for the machinist. Tap Ask the shop, "
              "and it is on the shop board."),
    dict(id="mk_06_shop", kind="phone", step="4", title="The shop board",
         bullets=["Requested → Making", "  → Finishing → Done", "I'll make it", "Post an update", "Everyone sees it"],
         narr="This is the machinist's screen. The board shows what is requested, being made and being finished. "
              "Tap I'll make it, then Start making. Open the request to download the D X F, and post an update. "
              "Everyone sees it, so nobody has to ask."),
    dict(id="mk_07_rev", kind="phone", step="5", title="A part changed?",
         bullets=["New revision: A → B", "Rename it in Onshape", "Open requests get flagged", "Nobody cuts the old one"],
         narr="Changed a part that was already made? Tap New revision, and say what changed. It moves from A to B. "
              "Rename it in Onshape, and add the new D X F. Requests for the old letter are flagged, so nobody cuts the old one."),
    dict(id="mk_08_outro", kind="rules",
         narr="Three things to remember. Get the number from Make twenty-four twenty-nine. A part still being designed is W I P, with no number. "
              "And write the number and letter on the part itself. Now go make something!"),
]
SAID = (("Make twenty-four twenty-nine", "Make2429"), ("twenty-four twenty-nine", "2429"), ("Twenty-seven is the season", "27 is the season"),
        ("I N T", "INT"), ("Zero one four", "014"), ("D X F", "DXF"), ("W I P", "WIP"))


def written(text):
    for a, b in SAID:
        text = text.replace(a, b)
    return text


# ---------------------------------------------------------------------------------------------------------------- the cards
def card(scene):
    im, d = mv.base()
    k = scene["kind"]
    if k == "intro":
        lg = mv.logo(260)
        im.paste(lg, (W // 2 - 130, 190), lg)
        f = font(150, True); w1 = d.textlength("Make", font=f); w2 = d.textlength("2429", font=f)
        d.text((W / 2 - (w1 + w2) / 2, 500), "Make", font=f, fill=INK); d.text((W / 2 - (w1 + w2) / 2 + w1, 500), "2429", font=f, fill=BLUE)
        d.text((W / 2, 720), "Tutorial: part numbers, files, asking the shop", font=font(52), fill=DIM, anchor="mm")
        d.text((W / 2, 800), "FRC Team 2429", font=font(44, True), fill=RED, anchor="mm")
    elif k == "name":
        d.text((W / 2, 150), "How we name parts", font=font(80, True), fill=INK, anchor="mm")
        # labels on two rows (near, far), so neighbours never overlap
        segs = [("27", BLUE, "season", "2027", 0), ("-", DIM, None, None, 0), ("INT", GREEN, "subsystem", "intake", 1), ("-", DIM, None, None, 0),
                ("014", AMBER, "part", "next free", 0), ("B", RED, "revision", "A, B, C…", 1), ("  Intake side plate ", INK, None, None, 0),
                ("[AL250]", (110, 70, 160), "material", "1/4\" aluminum", 0)]
        f = font(96, True)
        total = sum(d.textlength(t, font=f) for t, *_ in segs)
        x, y = W / 2 - total / 2, 380
        d.rounded_rectangle([x - 40, y - 40, x + total + 40, y + 150], radius=24, fill="white")
        for t, col, label, what, row in segs:
            w = d.textlength(t, font=f)
            d.text((x, y), t, font=f, fill=col)
            if label:
                cx, dy = x + w / 2, row * 150
                d.line([(cx, y + 160), (cx, y + 215 + dy)], fill=col, width=5)
                d.text((cx, y + 250 + dy), label, font=font(46, True), fill=col, anchor="mm")
                d.text((cx, y + 302 + dy), what, font=font(34), fill=DIM, anchor="mm")
            x += w
        d.text((W / 2, 960), "The same name in Onshape, on the request, and written on the part", font=font(44, True), fill=INK, anchor="mm")
    elif k == "rules":
        d.text((W / 2, 170), "Three things", font=font(90, True), fill=INK, anchor="mm")
        y = 300
        for n, a, b in (("1", "Get the number from Make2429.", "Parts → New part: never make one up"),
                        ("2", "Still designing? It is WIP.", "no number until it is ready to make; New revision when it changes"),
                        ("3", "Write it on the part.", "number and letter: revisions A and B can look the same")):
            d.ellipse([240, y, 350, y + 110], fill=BLUE); d.text((295, y + 55), n, font=font(64, True), fill="white", anchor="mm")
            d.text((400, y + 2), a, font=font(64, True), fill=INK); d.text((402, y + 78), b, font=font(40), fill=DIM)
            y += 190
        d.text((W / 2, 930), "team.frc2429.org  →  Make2429", font=font(46, True), fill=RED, anchor="mm")
        d.text((W / 2, 1000), "Sign in with your @lacanadaengineeringclub.org e-mail", font=font(34), fill=DIM, anchor="mm")
    p = mv.OUT / f"{scene['id']}_card.png"; im.save(p); return p


# ---------------------------------------------------------------------------------------------------------------- the demo shop
API = httpx.Client(base_url=mv.B, timeout=60)


def seed():
    for h, n in ((ANA_H, "Ana R"), (SAM_H, "Sam T")):      # names follow the sign-in e-mail (the team's list)
        API.get("/api/skills/state", headers=h).raise_for_status()
        API.put("/api/skills/me", json={"name": n}, headers=h)
    API.put("/api/make/settings", json={"season": "27"}, headers=MENTOR_H).raise_for_status()
    ids = {}
    for sub, name, proc, mat, qty in (("INT", "Intake side plate", "CNC router", "AL250", 2), ("INT", "Roller tube spacer", "Lathe", "AL tube", 8),
                                      ("SHO", "Hood plate", "CNC router", "PC250", 2), ("DRV", "Bellypan", "CNC router", "AL125", 1),
                                      ("ELE", "Radio mount", "3D print", "PETG", 1)):
        ids[name] = API.post("/api/make/parts", json={"subsystem": sub, "name": name, "process": proc, "material": mat, "qty": qty,
                                                      "onshape": "https://cad.onshape.com/documents/demo"}, headers=MENTOR_H).json()["id"]
    job = lambda name, qty, need, h=ANA_H: API.post("/api/make/jobs", json={"part_id": ids[name], "qty": qty, "need_by": need}, headers=h).json()["id"]
    j1 = job("Roller tube spacer", 8, "2027-01-08"); j2 = job("Bellypan", 1, "2027-01-05"); job("Radio mount", 2, "")
    job("Hood plate", 2, "2027-01-12")
    API.patch(f"/api/make/jobs/{j1}", json={"status": "making", "take": True}, headers=SAM_H)
    API.patch(f"/api/make/jobs/{j2}", json={"status": "finishing", "take": True}, headers=SAM_H)
    API.post(f"/api/make/jobs/{j2}/notes", json={"text": "cut; deburring and tapping the 10-32 holes"}, headers=SAM_H)


def new_part() -> dict:
    """Ana's part: made in scene 3, or here when a later scene is made alone."""
    st = API.get("/api/make/state", headers=ANA_H).json()
    p = next((x for x in st["parts"] if x["name"] == NEW), None)
    if not p:
        p = API.post("/api/make/parts", json={"subsystem": "INT", "name": NEW, "process": "CNC router", "material": "AL250", "qty": 2},
                     headers=ANA_H).json()
    return p


def new_job() -> int:
    """The request for Ana's part (scene 5 makes it), still waiting for a machinist."""
    p = new_part()
    st = API.get("/api/make/state", headers=ANA_H).json()
    j = next((x for x in st["jobs"] if x["part_id"] == p["id"]), None)
    return j["id"] if j else API.post("/api/make/jobs", json={"part_id": p["id"], "qty": 2, "need_by": "2027-01-15", "priority": "high"},
                                      headers=ANA_H).json()["id"]


DXF = mv.OUT / "intake_pivot_plate.dxf"
DXF.write_text("0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n")


# ---------------------------------------------------------------------------------------------------------------- the actions
async def show_tap(r, sel):
    bb = await r.pg.locator(sel).first.bounding_box()
    await r.pg.evaluate(f"__tap({bb['x'] + bb['width'] / 2}, {bb['y'] + bb['height'] / 2})")


async def act_new(r):
    pg = r.pg
    await r.at(0.10); await r.tap("#newp summary")
    await r.at(0.22); await pg.select_option("#np select[name=subsystem]", "INT"); await show_tap(r, "#np select[name=subsystem]")
    await r.at(0.30); await r.type("#np input[name=name]", NEW, delay=80)
    await r.at(0.42); await r.type("#np input[name=material]", "AL250", delay=120)
    await pg.locator("#np input[name=qty]").fill(""); await r.type("#np input[name=qty]", "2")
    await r.at(0.52); await r.tap("#np button.primary")
    await pg.wait_for_timeout(800)
    await r.at(0.86); await show_tap(r, "[data-copy]")


async def act_files(r):
    pg = r.pg
    await r.at(0.12); await pg.locator("#upl").scroll_into_view_if_needed(); await show_tap(r, "#upl input[type=file]")
    await pg.set_input_files("#upl input[type=file]", str(DXF))
    await r.at(0.24); await r.tap("#upl button.primary")
    await pg.wait_for_timeout(900)
    await r.at(0.60); await r.type("#ed input[name=onshape]", "https://cad.onshape.com/documents/demo", delay=25)
    await r.at(0.86); await r.tap("#ed button.primary")
    await pg.wait_for_timeout(600)


async def act_ask(r):
    pg = r.pg
    await r.at(0.10); await pg.locator("#ask").scroll_into_view_if_needed()
    await r.at(0.20); await pg.locator("#ask input[name=need_by]").fill("2027-01-15"); await show_tap(r, "#ask input[name=need_by]")
    await r.at(0.32); await pg.select_option("#ask select[name=priority]", "high"); await show_tap(r, "#ask select[name=priority]")
    await r.at(0.42); await r.type("#ask input[name=note]", "1 spare; deburr the pivot hole", delay=60)
    await r.at(0.70); await r.tap("#ask button.primary")
    await pg.wait_for_timeout(900)


async def act_shop(r):
    pg = r.pg
    card = ".job:has-text('27-INT-003')"
    await r.at(0.22); await r.tap(f"{card} [data-take]")
    await pg.wait_for_timeout(700)
    await r.at(0.32); await r.tap(f"{card} [data-to]")
    await pg.wait_for_timeout(700)
    await r.at(0.46); await r.tap(f"{card} .nm")
    await pg.wait_for_timeout(800)
    await r.at(0.56); await show_tap(r, "[data-dl]")
    await r.at(0.64); await r.type("#say input[name=text]", "cutting now, done after lunch", delay=55)
    await r.at(0.80); await r.tap("#say button.primary")
    await pg.wait_for_timeout(700); await r.scroll(300)


async def act_rev(r):
    pg = r.pg
    pg.once("dialog", lambda dlg: asyncio.ensure_future(dlg.accept("bigger pivot hole")))
    await r.at(0.20); await r.tap("#rev")
    await pg.wait_for_timeout(900)
    await r.at(0.40); await pg.locator("#upl").scroll_into_view_if_needed()
    await r.at(0.62); await pg.goto(mv.B + "/make#shop"); await pg.wait_for_timeout(900)
    await pg.locator(".job:has-text('27-INT-003')").scroll_into_view_if_needed()     # its card: "CAD is now rev B", dashed
    await r.at(0.80); await show_tap(r, ".job:has-text('27-INT-003') .flag.bad")


def main():
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    seed()
    parts, cues, clock = [], [], 0.0
    for sc in SCENES:
        wav, dur = mv.voice(sc)
        mp4 = mv.OUT / f"{sc['id']}.mp4"
        make_it = not only or only == sc["id"] or not mp4.exists()
        # what each scene needs from the ones before it, made through the API when those were not recorded in this run
        if sc["id"] in ("mk_04_files", "mk_05_ask", "mk_07_rev"):
            pid = new_part()["id"]
            if sc["id"] == "mk_07_rev":
                new_job()
            mv.ACTS[sc["id"]] = (f"make#part/{pid}", {"mk_04_files": act_files, "mk_05_ask": act_ask, "mk_07_rev": act_rev}[sc["id"]], ANA_H)
        elif sc["id"] == "mk_06_shop":
            new_job()
            mv.ACTS[sc["id"]] = ("make#shop", act_shop, SAM_H)
        elif sc["id"] == "mk_03_new":
            mv.ACTS[sc["id"]] = ("make#parts", act_new, ANA_H)
        if make_it:
            if sc["kind"] == "phone":
                vid, off = mv.record(sc, dur)
                mv.render(sc, wav, dur, mv.phone_bg(sc), vid, off)
            else:
                mv.render(sc, wav, dur, card(sc))
            print(f"{sc['id']}: {dur:.1f}s narration")
        elif sc["id"] == "mk_03_new":
            new_part()                                  # not recorded this run: the part the later scenes use
        parts.append(mp4)
        cues += mv.captions(sc["narr"], dur, clock + mv.LEAD, written)
        clock += mv.LEAD + dur + mv.TAIL
    lst = mv.OUT / "mk_list.txt"; lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    docs = mv.HERE.parent
    final = docs / "Make2429_Tutorial.mp4"
    subprocess.run([mv.FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(final)],
                   check=True)
    tm = mv.srt_time
    (docs / "Make2429_Tutorial.srt").write_text("".join(f"{i}\n{tm(a)} --> {tm(b)}\n{s}\n\n" for i, (a, b, s) in enumerate(cues, 1)), encoding="utf-8")
    (docs / "Make2429_Tutorial.vtt").write_text(
        "WEBVTT\n\n" + "".join(f"{tm(a).replace(',', '.')} --> {tm(b).replace(',', '.')}\n{s}\n\n" for a, b, s in cues), encoding="utf-8")
    print(f"total {clock:.1f}s = {int(clock // 60)}:{int(clock % 60):02d}  ->  {final}")


if __name__ == "__main__":
    main()

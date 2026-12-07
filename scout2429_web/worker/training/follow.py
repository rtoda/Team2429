"""
Find, follow and name the robots in one match broadcast (the wide top camera of the FIRST Championship split screen).

    find    bumpers: saturated red/blue that is not that colour in the empty-field background (so ramps, hubs and towers drop out)
    follow  per alliance, detections joined frame to frame by the Hungarian method with a distance gate; a track survives 2 s unseen
    name    the alliances come from The Blue Alliance.  OCR (RapidOCR) on enlarged bumper crops, all reads kept (tracks.json "ocr"),
            then matched against the 6 teams: a read, even part of a number, is a vote when only one team of its alliance
            contains it ("2" on a red bumper of 2429 / 5557 / 9545 is 2429; "5" is nothing), weighted by its digits; a read of
            the other alliance's number says the box is not that alliance's robot (dropped when that wins).  It runs after the match, so a read names the whole track, the seconds before it too.  A track
            whose reads change team (2429 ... 5557, 5557) is two robots joined, and is cut between them.  A track takes its
            best-voted team; where two tracks carry a team at once, the one read nearer in time keeps it for those moments
            (a tracker swap loses the name only after the swap).  Then, for tracks that look like a robot (wide enough, not
            parked in one place) and whose own reads do not disagree: when the other two teams of its alliance are seen at the
            same moments it is the third, and a track that starts where a named one was lost a few seconds before (behind a
            hub, a robot, fuel) is that robot again
    show    at most three robots per alliance at a time, one per team, named first

    python follow.py video.mp4 --start 6.89 --match 2026dal_qm13 --out out/
    python follow.py video.mp4 --start 6.89 --red 2429,5557,9545 --blue 11178,3478,1325 --out out/     (no TBA key)
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import time
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

Y0, Y1 = 142, 698                        # the wide camera in a 1080p frame (the lower half is the second camera)
FIELD = np.array([(300, 160), (1600, 160), (1920, 340), (1920, 520), (0, 520), (0, 380)], np.int32)   # carpet, in the crop
MATCH = 163.0                            # 20 s auto + 3 s + 140 s teleop
HZ = 5.0
GATE = 140                               # px a robot can move between samples (about 1.7 m at the far side)
KEEP = 2.0                               # s a track waits for its robot to reappear


def colour_masks(hsv):
    red = cv2.inRange(hsv, (0, 90, 50), (9, 255, 255)) | cv2.inRange(hsv, (166, 90, 50), (180, 255, 255))
    blue = cv2.inRange(hsv, (98, 120, 50), (126, 255, 255))
    return {"red": red, "blue": blue}


def background(cap, fps, start):
    frames = []
    for t in np.linspace(start, start + MATCH, 80):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
        ok, f = cap.read()
        if ok:
            frames.append(f[Y0:Y1])
    return np.median(np.stack(frames), axis=0).astype(np.uint8)


class Finder:
    def __init__(self, bg):
        self.bgb = cv2.GaussianBlur(bg, (5, 5), 0)
        self.field = np.zeros(bg.shape[:2], np.uint8)
        cv2.fillPoly(self.field, [FIELD], 255)
        k = np.ones((7, 7), np.uint8)    # a little slack for camera shake
        self.static = {c: cv2.dilate(m, k) for c, m in colour_masks(cv2.cvtColor(bg, cv2.COLOR_BGR2HSV)).items()}

    def __call__(self, img):
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        moved = (cv2.absdiff(cv2.GaussianBlur(img, (5, 5), 0), self.bgb).max(axis=2) > 30) & (self.field > 0)
        out = []
        for col, m in colour_masks(hsv).items():
            m = ((m > 0) & moved & (self.static[col] == 0)).astype(np.uint8) * 255
            m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
            m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_RECT, (21, 9)))   # one bumper, even broken by its numbers
            n, _lab, st, _ = cv2.connectedComponentsWithStats(m)
            for i in range(1, n):
                x, y, w, h, a = (int(v) for v in st[i])
                if a < 450 or w < 30 or w > 260 or h > 130 or w < 0.8 * h:
                    continue
                out.append({"box": (x, y, w, h), "color": col, "xy": (x + w / 2, y + h)})   # bumper bottom centre: on the carpet
        return out


class YoloFinder:
    """The trained bumper detector (worker/training/README.md) in place of the colour finder: same output."""

    def __init__(self, weights, imgsz=1920, conf=0.3):     # the size it was trained at (train.sh IMGSZ)
        from ultralytics import YOLO
        self.model, self.imgsz, self.conf = YOLO(weights), imgsz, conf

    def __call__(self, img):
        r = self.model.predict(img, imgsz=self.imgsz, conf=self.conf, verbose=False)[0]
        out = []
        for (x1, y1, x2, y2), c in zip(r.boxes.xyxy.cpu().numpy(), r.boxes.cls.cpu().numpy().astype(int)):
            x, y, w, h = int(x1), int(y1), int(x2 - x1), int(y2 - y1)
            # by name, not number: Roboflow's export sorts the classes (0 = blue), the pre-labels had 0 = red
            out.append({"box": (x, y, w, h), "color": r.names[c], "xy": (x + w / 2, y + h)})
        return out


LOOKALIKE = str.maketrans("OoDQIl|iZzSsGbTBgq", "000011112255667899")


def digits(s):
    """The digits of an OCR read, with letters OCR mistakes for digits (O->0, I->1, S->5, B->8 ...) turned back, but only in
    words that already hold a digit: "FIRST" is not 1157."""
    return "".join(re.sub(r"\D", "", w.translate(LOOKALIKE)) for w in re.findall(r"[A-Za-z0-9|]+", s) if re.search(r"\d", w))


def alliances(match_key, tba_key=""):
    """{"red": [2429, 5557, 9545], "blue": [...]} from The Blue Alliance.  The key: tba_key, else $TBA_AUTH_KEY, else Scope2429's
    setting (~/.scope2429/settings.json "tba_key")."""
    import os
    import urllib.request
    if not tba_key:
        tba_key = os.environ.get("TBA_AUTH_KEY", "")
    if not tba_key:
        p = Path.home() / ".scope2429" / "settings.json"
        tba_key = json.loads(p.read_text()).get("tba_key", "") if p.exists() else ""
    if not tba_key:
        raise SystemExit("no TBA key: pass --tba-key, set TBA_AUTH_KEY, or give --red and --blue")
    req = urllib.request.Request(f"https://www.thebluealliance.com/api/v3/match/{match_key}/simple",
                                 headers={"X-TBA-Auth-Key": tba_key, "User-Agent": "scout2429"})
    with urllib.request.urlopen(req, timeout=20) as r:
        al = json.load(r)["alliances"]
    return {c: [int(k[3:]) for k in al[c]["team_keys"]] for c in ("red", "blue")}


PART = {1: 0.4, 2: 0.75, 3: 1.0}      # weight of a read by how many digits it has: one digit is weak evidence, three are strong


def fits(d, teams):
    """The teams a read of digits d can be part of: d is a run of digits in the team number ("29" of 2429, "2" of 2429), or the
    number with extra digits around it."""
    return [t for t in teams if d in str(t) or str(t) in d]


def vote(text, conf, own, other=()):
    """(team, weight, own?) for an OCR read of a bumper of the alliance `own`, or None when it singles out no team.

    A partial read counts when only one team of the alliance contains it: on a red bumper of 2429 / 5557 / 9545, "2", "29" or
    "242" can only be 2429 and "7" only 5557, but "5" fits two and says nothing.  A read that is no team of the alliance is
    tried as a whole number with one digit misread (3 digits or more), and last as a number of the OTHER alliance (2 digits or
    more, one team only): that says the box is not this alliance's robot."""
    d = digits(text)
    if not d:
        return None
    w = conf * PART[min(len(d), 3)]
    f = fits(d, own)
    if len(f) == 1:
        return f[0], w, True
    if f:
        return None                                        # fits two or three of the alliance
    if len(d) >= 3:
        sc = sorted(((difflib.SequenceMatcher(None, d, str(t)).ratio(), t) for t in own), reverse=True)
        second = sc[1][0] if len(sc) > 1 else 0.0
        if sc[0][0] >= 0.7 and sc[0][0] - second >= 0.2:
            return sc[0][1], w * sc[0][0], True
    f = fits(d, other) if len(d) >= 2 else []
    if len(f) == 1:
        return f[0], w, False
    return None


class Track:
    n = 0

    def __init__(self, det, t):
        Track.n += 1
        self.id, self.color = Track.n, det["color"]
        self.pts = [(t, *det["xy"])]
        self.boxes = [det["box"]]
        self.ocr: list = []           # (t, text, confidence) of every OCR read of its bumper, matched or not (see tally)
        self.votes: dict = {}
        self.reads: list = []
        self.hits: list = []          # (t, team, weight) of every read of its own alliance: where in the track each team was read
        self.wrong = 0.0              # weight of reads that are the OTHER alliance's numbers
        self.team = None

    @property
    def last(self):
        return self.pts[-1]

    def predict(self, t):
        if len(self.pts) >= 2 and self.pts[-1][0] - self.pts[-2][0] < 0.5:
            (t1, x1, y1), (t2, x2, y2) = self.pts[-2], self.pts[-1]
            k = min(t - t2, 1.0) / (t2 - t1)
            return x2 + (x2 - x1) * k, y2 + (y2 - y1) * k
        return self.last[1], self.last[2]


def follow(video, start, red, blue, out: Path, ocr_every=2, sheet_at=(10, 25, 40, 70, 100, 130, 150), weights=None):
    from rapidocr_onnxruntime import RapidOCR
    ocr = RapidOCR()
    out.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    teams = {"red": red, "blue": blue}
    t0 = time.time()
    find = YoloFinder(weights) if weights else Finder(background(cap, fps, start))
    print(f"background {time.time() - t0:.0f}s")
    live: list[Track] = []
    done: list[Track] = []
    frames_for_video = []
    step = fps / HZ
    k = 0
    n_ocr = 0
    while True:
        t = k / HZ
        if t > MATCH:
            break
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(round((start + t) * fps))) if k == 0 else None
        if k:
            for _ in range(int(round((start + t) * fps)) - int(round((start + t - 1 / HZ) * fps)) - 1):
                cap.grab()
        ok, f = cap.read()
        if not ok:
            break
        img = f[Y0:Y1]
        dets = find(img)
        for col in ("red", "blue"):
            ds = [d for d in dets if d["color"] == col]
            ts = [tr for tr in live if tr.color == col]
            used_d, used_t = set(), set()
            if ds and ts:
                cost = np.array([[np.hypot(d["xy"][0] - tr.predict(t)[0], d["xy"][1] - tr.predict(t)[1]) for d in ds] for tr in ts])
                for i, j in zip(*linear_sum_assignment(cost)):
                    if cost[i, j] <= GATE * (1 + (t - ts[i].last[0])):
                        ts[i].pts.append((t, *ds[j]["xy"]))
                        ts[i].boxes.append(ds[j]["box"])
                        used_d.add(j)
                        used_t.add(i)
            for j, d in enumerate(ds):
                if j not in used_d:
                    live.append(Track(d, t))
        for tr in list(live):
            if t - tr.last[0] > KEEP:
                live.remove(tr)
                done.append(tr)
        if k % ocr_every == 0:       # read the bumpers of the robots seen in this frame
            for tr in live:
                if tr.last[0] != t:
                    continue
                x, y, w, h = tr.boxes[-1]
                crop = img[max(0, int(y - 0.6 * h)):y + h + 6, max(0, x - 8):x + w + 8]
                if crop.size == 0:
                    continue
                big = cv2.resize(crop, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
                res, _ = ocr(big)
                n_ocr += 1
                tr.ocr += [(t, text, float(conf)) for _bb, text, conf in res or []]
        frames_for_video.append((t, dets))
        k += 1
        if k % 100 == 0:
            print(f"  t={t:.0f}s  {time.time() - t0:.0f}s elapsed, {n_ocr} OCR")
    done += live
    tracks = prepare(done, teams)
    name(tracks, teams)
    stats = report(tracks, teams)
    save(tracks, stats, out)
    render(video, start, tracks, out, sheet_at)
    import heatmap
    heatmap.draw(tracks, out / "heatmap.png", f"red {', '.join(map(str, red))} vs blue {', '.join(map(str, blue))}")
    print(f"done in {time.time() - t0:.0f}s")
    return tracks, stats


def tally(tr, teams):
    """The track's reads (tr.ocr) as votes: per team of its alliance the summed weight, every matched read with its time
    (tr.hits, for splitting) and the weight of reads that are the other alliance's numbers (tr.wrong)."""
    own = teams[tr.color]
    other = teams["blue" if tr.color == "red" else "red"]
    tr.votes, tr.reads, tr.hits, tr.wrong = {}, [], [], 0.0
    for t, text, conf in tr.ocr:
        v = vote(text, conf, own, other)
        if v and v[2]:
            tr.votes[v[0]] = tr.votes.get(v[0], 0) + v[1]
            tr.reads.append((t, text))
            tr.hits.append((t, v[0], v[1]))
        elif v:
            tr.wrong += v[1]


def prepare(done, teams):
    """The finished tracks, cleaned before naming: reads counted, two robots joined into one track split apart, flickers and
    boxes whose numbers are the other alliance's dropped."""
    for tr in done:
        tally(tr, teams)
    tracks = [part for tr in done for part in split(tr)]
    tracks = [tr for tr in tracks if tr.pts[-1][0] - tr.pts[0][0] >= 1.0 or tr.votes]   # flickers out
    return [tr for tr in tracks if not wrong_colour(tr)]


SPLIT_READS = (1, 2)  # reads of a team on the two sides of the change: at least 1 on one side and 2 on the other
SPLIT_PURE = 0.75     # share of the reads on each side that are that side's team


def split(tr):
    """A track whose bumper reads one team and later another (2429, 2429 ... 5557, 5557) is two robots the tracker joined when
    they passed close: cut it between the last read of the first team and the first of the second, and look at both parts again.
    A single odd read inside a run of another team (2429 x 12 with one 9545 among them) is a misread, not a change: both sides
    of it are still mostly 2429."""
    h = sorted(tr.hits)
    best = None
    for i in range(1, len(h)):
        if h[i][1] == h[i - 1][1]:
            continue
        sides = []
        for part in (h[:i], h[i:]):
            n = {}
            for _t, team, _w in part:
                n[team] = n.get(team, 0) + 1
            top = max(n, key=n.get)
            sides.append((top, n[top], n[top] / len(part)))
        (a, na, pa), (b, nb, pb) = sides
        enough = min(na, nb) >= SPLIT_READS[0] and max(na, nb) >= SPLIT_READS[1]
        if a != b and enough and min(pa, pb) >= SPLIT_PURE and (best is None or na + nb > best[0]):
            best = (na + nb, (h[i - 1][0] + h[i][0]) / 2)
    if best is None:
        return [tr]
    return [q for p in (piece(tr, -1e9, best[1]), piece(tr, best[1], 1e9)) if p for q in split(p)]


def piece(tr, lo, hi, drop=None):
    """The part of a track from time lo (inclusive) to hi, unnamed, with the reads in it (but none of team `drop`); None if
    empty."""
    idx = [i for i, q in enumerate(tr.pts) if lo <= q[0] < hi]
    if not idx:
        return None
    p = Track.__new__(Track)
    Track.n += 1
    p.id, p.color, p.team = Track.n, tr.color, None
    p.pts, p.boxes = [tr.pts[i] for i in idx], [tr.boxes[i] for i in idx if i < len(tr.boxes)]
    p.hits = [x for x in tr.hits if lo <= x[0] < hi and x[1] != drop]
    p.reads = [x for x in tr.reads if lo <= x[0] < hi]
    p.ocr = [x for x in tr.ocr if lo <= x[0] < hi]
    p.votes = {}
    for _t, team, w in p.hits:
        p.votes[team] = p.votes.get(team, 0) + w
    p.wrong = tr.wrong * len(idx) / len(tr.pts)
    return p


def read_times(tr):
    """When this track's own team was read on its bumper (kept by its pieces too)."""
    return getattr(tr, "anchor", None) or [h[0] for h in tr.hits if h[1] == tr.team]


def resolve(tracks):
    """A team is one robot: where two tracks carry the same team at the same moment, the moment goes to the track with a read
    of that team closer in time (a name given by a rule, with no read, loses to one read on the bumper).  The loser keeps its
    name outside those moments and goes unnamed during them, so a tracker swap (a track that read 5557, then followed another
    robot away) loses the name only after the swap."""
    for _ in range(200):
        clash = next(((a, b) for a in tracks for b in tracks
                      if a is not b and a.team and a.team == b.team and samples(a) & samples(b)), None)
        if not clash:
            return
        a, b = clash
        both = samples(a) & samples(b)
        ra, rb = read_times(a), read_times(b)
        gap = lambda rt, k: min((abs(k / HZ - t) for t in rt), default=1e9)
        weaker = a if a.votes.get(a.team, 0) < b.votes.get(b.team, 0) else b
        lost = {a: set(), b: set()}
        for k in both:
            ga, gb = gap(ra, k), gap(rb, k)
            lost[a if ga > gb or (ga == gb and weaker is a) else b].add(k)
        for tr, ks in lost.items():
            if not ks:
                continue
            # cut into runs of kept / lost moments
            runs, cur = [], None
            for t, _x, _y in tr.pts:
                gone = round(t * HZ) in ks
                if cur is None or cur[0] != gone:
                    cur = [gone, t]
                    runs.append(cur)
            pieces = []
            for i, (gone, t1) in enumerate(runs):
                hi = runs[i + 1][1] if i + 1 < len(runs) else 1e9
                p = piece(tr, t1, hi, drop=tr.team if gone else None)
                if p and not gone:
                    p.team, p.anchor = tr.team, read_times(tr)
                    p.votes.update({k: v for k, v in tr.votes.items() if not isinstance(k, int)})   # stitched / leftover marks
                if p:
                    pieces.append(p)
            tracks[tracks.index(tr):tracks.index(tr) + 1] = pieces


def reads_say(tr):
    """The team this track's own reads favour, or None when it has none."""
    read = {k: v for k, v in tr.votes.items() if isinstance(k, int) and v}
    return max(read, key=read.get) if read else None


def name(tracks, teams):
    # 1. votes: a track with a clear winner takes it
    for tr in tracks:
        tot = sum(tr.votes.values())
        if tot >= 0.6:
            best = max(tr.votes, key=tr.votes.get)
            if tr.votes[best] / tot >= 0.6:
                tr.team = best
    # 2. no two tracks of a team at once: moment by moment, the one read nearer in time keeps it
    resolve(tracks)
    # 3. the leftover and the gaps, until nothing changes: each name given can let another follow.  These rules name a track
    #    without a read of its own, so only tracks that look like a robot, and whose own reads do not say otherwise, get one.
    for tr in tracks:
        tr.like = robot_like(tr, tracks)
    for _ in range(50):
        if not leftover(tracks, teams) + stitch(tracks):
            break
        resolve(tracks)
        for tr in tracks:
            if not hasattr(tr, "like"):
                tr.like = robot_like(tr, tracks)


ROBOT_W = 35          # px: median bumper width below this is a scrap of colour, not a bumper
PARKED_S, PARKED_PX = 8.0, 100     # in view this long and never further than this from where it was: a fixture, not a robot
# (being close to a robot of the other colour is no sign: defence and crowding at the hubs keep real robots close for long)


def robot_like(tr, tracks):
    if tr.boxes and np.median([b[2] for b in tr.boxes]) < ROBOT_W:
        return False
    p = np.array([q[1:] for q in tr.pts])
    return not (tr.pts[-1][0] - tr.pts[0][0] >= PARKED_S and np.hypot(*(p.max(0) - p.min(0))) < PARKED_PX)


def wrong_colour(tr):
    """Its bumper reads as the other alliance's numbers more than its own: a red or blue thing that is not that alliance's robot
    (a field part, a robot of the other colour seen through it)."""
    return tr.wrong >= 0.6 and tr.wrong > sum(v for v in tr.votes.values() if v)


def samples(tr):
    return {round(p[0] * HZ) for p in tr.pts}


def leftover(tracks, teams):
    """An alliance is three robots: an unnamed track is the third team when, for most of its time, the other two teams are seen
    at the same moments (elsewhere), and the third team is not."""
    n = 0
    for tr in sorted(tracks, key=lambda x: -(x.pts[-1][0] - x.pts[0][0])):
        if tr.team or not getattr(tr, "like", True):
            continue
        mine = samples(tr)
        seen = {t: set().union(*[samples(o) for o in tracks if o.team == t and o is not tr]) for t in teams[tr.color]}
        fits = []
        for t in teams[tr.color]:
            a, b = [seen[o] for o in teams[tr.color] if o != t]
            if len(mine & a & b) >= 0.5 * len(mine) and len(mine & seen[t]) <= 0.1 * len(mine):
                fits.append(t)
        if len(fits) == 1 and reads_say(tr) in (None, fits[0]):
            tr.team, tr.votes["leftover"] = fits[0], 0
            n += 1
    return n


def shown(tracks):
    """{sample: [(track, i), ...]}: what is drawn and counted at each moment.  Each alliance is three robots, so per colour at
    most one box per team, named before unnamed (the longest unnamed first), and never more than three."""
    at = {}
    for tr in tracks:
        for i, p in enumerate(tr.pts):
            at.setdefault(round(p[0] * HZ), []).append((tr, i))
    out = {}
    for k, items in at.items():
        keep = []
        for col in ("red", "blue"):
            mine = [it for it in items if it[0].color == col]
            named, teams_in = [], set()
            for it in sorted(mine, key=lambda it: -sum(v for v in it[0].votes.values() if v)):
                if it[0].team and it[0].team not in teams_in:
                    named.append(it)
                    teams_in.add(it[0].team)
            unnamed = sorted((it for it in mine if not it[0].team), key=lambda it: -(it[0].pts[-1][0] - it[0].pts[0][0]))
            keep += (named + unnamed)[:3]
        out[k] = keep
    return out


STITCH_GAP = 4.0      # s a robot can be lost (behind a hub, another robot, a pile of fuel) and still be the same robot
STITCH_PX = 120       # px between where it was lost and where it came back, plus STITCH_SPEED px for each second lost
STITCH_SPEED = 250


def stitch(tracks):
    """An unnamed track that starts where a named one of its colour ended (or ends where one starts), within a few seconds,
    is that robot again: the tracker lost it and started a new track.  Only when one team fits clearly better than any other,
    that team is not seen elsewhere at the same time, and the track's own reads do not say otherwise."""
    n = 0
    for tr in sorted(tracks, key=lambda x: -(x.pts[-1][0] - x.pts[0][0])):
        if tr.team or not getattr(tr, "like", True):
            continue
        a, b = tr.pts[0], tr.pts[-1]
        fit = {}
        for o in tracks:
            if not o.team or o.color != tr.color or o is tr:
                continue
            if o.pts[-1][0] <= a[0] + 0.2:          # o before tr
                gap, d = a[0] - o.pts[-1][0], np.hypot(a[1] - o.pts[-1][1], a[2] - o.pts[-1][2])
            elif o.pts[0][0] >= b[0] - 0.2:         # o after tr
                gap, d = o.pts[0][0] - b[0], np.hypot(o.pts[0][1] - b[1], o.pts[0][2] - b[2])
            else:
                continue
            r = d / (STITCH_PX + STITCH_SPEED * max(gap, 0.0))
            if gap <= STITCH_GAP and r <= 1.0:
                fit[o.team] = min(r, fit.get(o.team, 9.0))
        if not fit:
            continue
        ranked = sorted(fit.items(), key=lambda kv: kv[1])
        team = ranked[0][0]
        if len(ranked) > 1 and ranked[1][1] - ranked[0][1] < 0.3:
            continue                                # two robots lost close together: cannot tell which came back
        if any(o.team == team and o is not tr and overlap(tr, o) > 0.1 for o in tracks):
            continue
        if reads_say(tr) not in (None, team):
            continue
        tr.team, tr.votes["stitched"] = team, 0
        n += 1
    return n


def overlap(a, b):
    lo, hi = max(a.pts[0][0], b.pts[0][0]), min(a.pts[-1][0], b.pts[-1][0])
    return max(0.0, hi - lo) / max(1e-6, a.pts[-1][0] - a.pts[0][0])


def report(tracks, teams):
    steps = int(MATCH * HZ)
    out = {}
    for col, ts in teams.items():
        for team in ts:
            seen = {round(p[0] * HZ) for tr in tracks if tr.team == team for p in tr.pts}
            out[team] = {"color": col, "identified": round(len(seen) / steps, 3), "tracks": sum(tr.team == team for tr in tracks),
                         "reads": sum(len(tr.reads) for tr in tracks if tr.team == team)}
    # robots of each alliance shown per moment (at most 3), over the match: 1.0 = all three always followed
    vis = shown(tracks)
    out["_tracked"] = {c: round(sum(sum(tr.color == c for tr, _ in v) for v in vis.values()) / steps / 3, 3) for c in teams}
    out["_unnamed_tracks"] = sum(tr.team is None for tr in tracks)
    return out


def save(tracks, stats, out):
    js = {"tracks": [{"id": tr.id, "color": tr.color, "team": tr.team, "votes": {str(k): round(v, 2) for k, v in tr.votes.items()},
                      "reads": tr.reads[:30], "ocr": [[round(t, 2), s, round(c, 3)] for t, s, c in tr.ocr], "hits": [[round(t, 2), tm, round(w, 3)] for t, tm, w in tr.hits],
                      "wrong": round(tr.wrong, 2), "pts": [[round(t, 2), round(x), round(y)] for t, x, y in tr.pts],
                      "boxes": [[int(v) for v in b] for b in tr.boxes]} for tr in tracks],
          "stats": {str(k): v for k, v in stats.items()}}
    (out / "tracks.json").write_text(json.dumps(js, indent=1))


def render(video, start, tracks, out, sheet_at):
    """An annotated 5 fps video of the wide camera, and a contact sheet of a few moments."""
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    W, H = 1280, int(1280 * (Y1 - Y0) / 1920)
    vw = cv2.VideoWriter(str(out / "follow.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), HZ, (W, H))
    at = {k: [(tr, tr.boxes[i]) for tr, i in v] for k, v in shown(tracks).items()}
    tiles = []
    for k in range(int(MATCH * HZ) + 1):
        t = k / HZ
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(round((start + t) * fps)))
        ok, f = cap.read()
        if not ok:
            break
        img = f[Y0:Y1].copy()
        for tr, (x, y, w, h) in at.get(k, []):
            c = (60, 60, 255) if tr.color == "red" else (255, 150, 40)
            cv2.rectangle(img, (x - 4, int(y - 1.2 * h)), (x + w + 4, y + h + 4), c, 3)
            label = str(tr.team) if tr.team else f"? #{tr.id}"
            given = "stitched" in tr.votes or "leftover" in tr.votes     # named by the rules, not by its own reads
            tc = (120, 255, 120) if tr.team and given else (255, 255, 255) if tr.team else (0, 220, 255)
            cv2.putText(img, label, (x - 4, int(y - 1.2 * h) - 8), 0, 1.1, (0, 0, 0), 6)
            cv2.putText(img, label, (x - 4, int(y - 1.2 * h) - 8), 0, 1.1, tc, 2)
        cv2.putText(img, f"t = {t:5.1f} s", (16, 50), 0, 1.4, (0, 255, 255), 3)
        small = cv2.resize(img, (W, H))
        vw.write(small)
        if any(abs(t - s) < 1e-6 for s in sheet_at):
            tiles.append(small)
    vw.release()
    if tiles:
        cv2.imwrite(str(out / "sheet.jpg"), np.vstack(tiles), [cv2.IMWRITE_JPEG_QUALITY, 80])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--start", type=float, required=True)
    ap.add_argument("--match", help="TBA match key (2026dal_qm13): the alliances come from The Blue Alliance")
    ap.add_argument("--tba-key", default="")
    ap.add_argument("--red", help="the red alliance by hand, 2429,5557,9545 (instead of --match)")
    ap.add_argument("--blue")
    ap.add_argument("--out", default="out")
    ap.add_argument("--weights", help="trained bumper detector (best.pt); without it, the colour finder")
    a = ap.parse_args()
    if a.red and a.blue:
        al = {"red": [int(x) for x in a.red.split(",")], "blue": [int(x) for x in a.blue.split(",")]}
    elif a.match:
        al = alliances(a.match, a.tba_key)
    else:
        ap.error("give --match, or --red and --blue")
    print(f"red {al['red']}  blue {al['blue']}")
    _, st = follow(a.video, a.start, al["red"], al["blue"], Path(a.out), weights=a.weights)
    print(json.dumps({str(k): v for k, v in st.items()}, indent=1))

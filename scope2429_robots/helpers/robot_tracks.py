"""
Six robots on the field with their team numbers, from the boxes of robots.py and the camera of camera.py.  EXPERIMENTAL, phases 2 and 4 of
the robot tracking.  First run the other two, then:

    python helpers/robot_tracks.py <video.mp4> --boxes <..._robots.npz> --camera <..._camera.json> --log <match.wpilog> --out <folder>

writes <video>_tracks.npz and <video>_tracks.mp4: the match video next to the field with the six robots on it.  The teams come from The Blue
Alliance through the log's match (or from --red and --blue).  With --app the dashboard's field also shows them (field_robots.py).

    t (n)          video seconds
    teams (6)      team numbers, the red ones first
    xy (6 x n x 2) field metres, blue origin; NaN before a robot is first and after it is last seen
    seen (6 x n)   True where it was really detected; in between the position is a straight line from one sighting to the next
    named (6 x n)  True where its number was read, or it joins closely on to a stretch where it was.  Elsewhere it is the best guess

HOW.  A box is put on the carpet by its lower edge, plus half a robot's depth away from the camera.  Boxes close in time and place are joined
into short pieces that are safe to be one robot, and the bumper numbers in them are read (bumper_numbers.py); a piece in which the number
changes is two robots that met, and is cut there.  Then, with the whole match known, the pieces of each alliance are dealt out to its three
teams so that they agree with the numbers and explain as much detected time as possible, without anyone driving faster than a robot can.

PEOPLE at the near edge of the field get boxed as robots (a referee's waist, on 2026cascmp Q7).  Their place on the carpet comes out inside the
field, and they stand as still as a parked robot, so neither gives them away.  Two weak signs together do, judged over a whole piece and only at
the near edge: something taller than a robot stands there, and little of the box is in the alliance's colour (that referee held a red flag).
The limits were set on that one match, where every referee piece went and about 4 s of real robots with them.  THE WEAK SPOT is a robot with a
person standing in front of it: on 2026dal Q13 the rule took out two pieces (4 s), and both were real robots.
"""
from __future__ import annotations

import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

import bumper_numbers
import camera
import core
from field_robots import APP_VERSION, app_file
from robots import BLUE, COLOURS, RED

BUMPER_Z = 0.04                                      # m, height of a bumper's lower edge
HALF_ROBOT = 0.42                                    # m, from the near side of the bumpers to the robot's middle, averaged over headings
V_MAX = 5.5                                          # m/s, nobody is joined to a place further away than this allows
JOIN_M, JOIN_GAP_S = 0.5, 0.35                       # within a piece: distance from where it was heading, time it may be gone
MIN_PIECE = 4                                        # detections
TALL_M = (0.9, 1.1)                                  # m over the carpet: above a robot, below a standing person's head
PERSON_TALL, PERSON_COLOUR, PERSON_Y = 0.25, 0.30, 1.6     # a piece is a person above / below / nearer than these ...
PERSON_STAYS = 0.8                                   # ... if its place also varies by less than this (m, standard deviation)
BEAM = 400
READ_EVERY, READ_WIDTH = 3, 38                       # every n-th box of a piece is read, if it is this wide (px at 720p)
READ_WEIGHT = 0.5                                    # neighbouring frames are not independent evidence
CUT_GAIN, SURE = 5.0, 3.0                            # evidence (log) to cut a piece in two, and to call a piece's team read
LEGIBLE = -2.0                                       # a score above this is a number that can really be seen


def place(boxes, cam):
    """Field x, y of each box's robot (n x 2).  A box cut off by the picture's side is completed with a robot's usual width."""
    x1, y1, x2, y2 = boxes[:, 1:5].T
    mid = (x1 + x2) / 2
    near = cam.ground(np.column_stack([mid, y2]), BUMPER_Z)
    c = cam.position
    half = 0.5 * 1.1 * cam.K[0, 0] / np.sqrt(((near - c[:2]) ** 2).sum(1) + c[2] ** 2)
    mid = np.where((x1 < 3) & (x2 - x1 < 2 * half), x2 - half, np.where((x2 > cam.size[0] - 3) & (x2 - x1 < 2 * half), x1 + half, mid))
    near = cam.ground(np.column_stack([mid, y2]), BUMPER_Z)
    away = near - c[:2]
    return near + HALF_ROBOT * away / np.linalg.norm(away, axis=1, keepdims=True)


def signs(frame, median, box, cls, cam):
    """Two signs of a person, 0-1, as shares of the box's width: where something taller than a robot stands, and where the alliance's
    colour is seen."""
    x1, y1, x2, y2 = np.clip(box, 0, [frame.shape[1], frame.shape[0]] * 2).astype(int)
    g = cam.ground([[(box[0] + box[2]) / 2, box[3]]], BUMPER_Z)[0]
    if np.isnan(g).any() or x2 - x1 < 8 or y2 - y1 < 4:
        return 0.0, 1.0
    a, b = (int(max(v, 0)) for v in cam.project([[*g, z] for z in TALL_M[::-1]])[:, 1])
    tall = 0.0
    if b - a >= 4:
        diff = cv2.absdiff(frame[a:b, x1:x2], median[a:b, x1:x2]).max(2)
        tall = float(((diff > 30).mean(0) > 0.5).mean())
    h, sat, val = cv2.split(cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2HSV))
    hue = (h < 8) | (h > 168) if cls == RED else (h > 98) & (h < 130)
    return tall, float(((hue & (sat > 110) & (val > 40)).mean(0) > 0.12).mean())


def pieces(t, boxes, xy):
    """Join boxes into pieces that are safely one robot: [(class, frame indices, positions, rows of `boxes`)]."""
    live, done = [], []
    for i in range(len(t)):
        rows = np.flatnonzero(boxes[:, 0] == i)
        pairs = []
        for k, p in enumerate(live):
            dt = t[i] - t[p["i"][-1]]
            guess = p["xy"][-1] + p["v"] * dt
            for r in rows:
                if boxes[r, 6] == p["c"]:
                    d = np.linalg.norm(xy[r] - guess)
                    if d < JOIN_M + 1.5 * dt:
                        pairs.append((d, k, r))
        used_k, used_r = set(), set()
        for d, k, r in sorted(pairs):
            if k in used_k or r in used_r:
                continue
            used_k.add(k), used_r.add(r)
            p = live[k]
            v = (xy[r] - p["xy"][-1]) / (t[i] - t[p["i"][-1]])
            p["v"] = 0.75 * p["v"] + 0.25 * v
            p["i"].append(i), p["xy"].append(xy[r]), p["r"].append(r)
        live += [{"c": int(boxes[r, 6]), "i": [i], "xy": [xy[r]], "r": [r], "v": np.zeros(2)} for r in rows if r not in used_r]
        done += [p for p in live if t[i] - t[p["i"][-1]] > JOIN_GAP_S]
        live = [p for p in live if t[i] - t[p["i"][-1]] <= JOIN_GAP_S]
    return [(p["c"], np.array(p["i"]), np.array(p["xy"]), np.array(p["r"])) for p in done + live if len(p["i"]) >= MIN_PIECE]


def evidence(piece, read):
    """How well each of the alliance's three teams fits the numbers read in a piece (3, larger is better; all 0 without any)."""
    s = read[piece[3]]
    s = s[np.isfinite(s).all(1)]
    return READ_WEIGHT * np.logaddexp(s, bumper_numbers.FLOOR).sum(0) if len(s) else np.zeros(3)


def cut_at_changes(piece, read):
    """The piece, or the pieces it falls into where the number on the bumper changes for good."""
    c, idx, xy, rows = piece
    k = np.flatnonzero(np.isfinite(read[rows]).all(1))
    if len(k) < 4:
        return [piece]
    e = READ_WEIGHT * np.logaddexp(read[rows[k]], bumper_numbers.FLOOR)
    before = np.cumsum(e, 0)
    gain = before[:-1].max(1) + (before[-1] - before[:-1]).max(1) - before[-1].max()
    j = int(np.argmax(gain))
    if gain[j] < CUT_GAIN:
        return [piece]
    at = (k[j] + k[j + 1] + 1) // 2
    return [q for a, b in ((0, at), (at, len(rows))) for q in cut_at_changes((c, idx[a:b], xy[a:b], rows[a:b]), read)]


def deal(t, ps, fit, n: int = 3):
    """Give the pieces of one alliance to its n teams: a list of n lists of piece numbers.  Goes through them in time order keeping the best
    BEAM ways so far; leaving a piece out costs its length, joining two costs the distance and the time between them, and giving a
    piece to a team costs how much worse that team fits the numbers read in it (fit: pieces x n) than the best one."""
    states = [(0.0, (None,) * n, ())]                # cost, each robot's last piece, choices so far
    for k, (_, idx, xy, _) in enumerate(ps):
        out = {}
        for cost, last, hist in states:
            options = [(cost + 0.1 * len(idx), last, hist + (-1,))]
            for s in range(n):
                if last[s] is None:
                    c = 0.3
                else:
                    _, pi, pxy, _ = ps[last[s]]
                    gap = t[idx[0]] - t[pi[-1]]
                    d = np.linalg.norm(xy[0] - pxy[-1])
                    if gap <= 0 or d > V_MAX * gap + 0.8:
                        continue
                    c = 0.6 * d / (1 + 0.5 * gap) + 0.03 * gap
                options.append((cost + c + fit[k].max() - fit[k][s], last[:s] + (k,) + last[s + 1:], hist + (s,)))
            for o in options:
                if o[1] not in out or o[0] < out[o[1]][0]:
                    out[o[1]] = o
        states = sorted(out.values(), key=lambda o: o[0])[:BEAM]
    best = states[0][2] if states else ()
    return [[k for k, s in enumerate(best) if s == r] for r in range(n)]


def is_person(piece, sign, read, cam) -> bool:
    _, _, xy, rows = piece
    if (np.nan_to_num(read[rows], nan=-99).max(1) > LEGIBLE).sum() >= 2:
        return False                                 # people do not wear a team's number on a bumper
    from_edge = xy[:, 1] if cam.position[1] < 0 else core.FIELD_H_M - xy[:, 1]      # the camera can stand on either side of the field
    tall, colour = np.median(sign[rows], axis=0)
    return bool(np.median(from_edge) < PERSON_Y and xy.std(0).max() < PERSON_STAYS and tall >= PERSON_TALL and colour < PERSON_COLOUR)


def find_pieces(t, boxes, cam):
    """pieces() of the boxes that stand on the field; their rows count in `boxes`."""
    xy = place(boxes, cam)
    ok = np.isfinite(xy).all(1) & (xy[:, 0] > -0.5) & (xy[:, 0] < core.FIELD_W_M + 0.5) & (xy[:, 1] > -0.5) & (xy[:, 1] < core.FIELD_H_M + 0.5)
    at = np.flatnonzero(ok)
    return [(c, i, p, at[r]) for c, i, p, r in pieces(t, boxes[ok], xy[ok])]


def track(t, ps, sign, read, cam):
    """(xy 6 x n x 2, seen 6 x n, named 6 x n, the pieces taken for people) from find_pieces(), each box's signs() and the numbers read."""
    people = [p for p in ps if is_person(p, sign, read, cam)]
    ps = [q for p in ps if not is_person(p, sign, read, cam) for q in cut_at_changes(p, read)]
    out, seen, named = np.full((6, len(t), 2), np.nan), np.zeros((6, len(t)), bool), np.zeros((6, len(t)), bool)
    for c, first in ((RED, 0), (BLUE, 3)):
        mine = sorted((p for p in ps if p[0] == c), key=lambda p: p[1][0])
        fit = np.array([evidence(p, read) for p in mine]).reshape(-1, 3)
        for r, ks in enumerate(deal(t, mine, fit)):
            if not ks:
                continue
            sure = [bool(fit[k][r] - np.delete(fit[k], r).max() >= SURE) for k in ks]
            for order in (range(1, len(ks)), range(len(ks) - 2, -1, -1)):      # a piece close to a sure one of the team is as sure
                for a in order:
                    b = a - 1 if order.step > 0 else a + 1
                    p, q = mine[ks[min(a, b)]], mine[ks[max(a, b)]]
                    other = np.delete(fit[ks[a]], r).max() - fit[ks[a]][r]
                    if sure[b] and other <= 0 and t[q[1][0]] - t[p[1][-1]] < 1.0 and np.linalg.norm(q[2][0] - p[2][-1]) < 1.5:
                        sure[a] = True
            i = np.concatenate([mine[k][1] for k in ks])
            v = np.concatenate([_smooth(mine[k][2]) for k in ks])
            seen[first + r, i] = True
            for k, yes in zip(ks, sure):
                named[first + r, mine[k][1]] = yes
            a, b = i[0], i[-1] + 1
            for k in (0, 1):
                out[first + r, a:b, k] = np.interp(t[a:b], t[i], v[:, k])
    return out, seen, named, people


def _smooth(v):
    """A 5-sample running mean, shorter at the ends: the boxes jitter by a pixel or two."""
    n = len(v)
    return np.array([v[max(0, i - min(2, i, n - 1 - i)):i + min(2, i, n - 1 - i) + 1].mean(0) for i in range(n)])


def frames(video, t, width: int):
    """(index, frame) for each time of t, read in one pass."""
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    cap.set(cv2.CAP_PROP_POS_MSEC, t[0] * 1000.0)
    at = np.round((t - t[0]) * fps).astype(int)
    pos = 0
    for i, want in enumerate(at):
        while pos < want and cap.grab():
            pos += 1
        ok, f = cap.read()
        pos += 1
        if not ok:
            break
        yield i, f if f.shape[1] == width else cv2.resize(f, (width, round(f.shape[0] * width / f.shape[1])), interpolation=cv2.INTER_AREA)
    cap.release()


def median_picture(video, t, width: int, n: int = 60):
    cap = cv2.VideoCapture(str(video))
    got = []
    for s in np.linspace(t[0], t[-1], n):
        cap.set(cv2.CAP_PROP_POS_MSEC, s * 1000.0)
        ok, f = cap.read()
        if ok:
            got.append(f if f.shape[1] == width else cv2.resize(f, (width, round(f.shape[0] * width / f.shape[1])), interpolation=cv2.INTER_AREA))
    cap.release()
    return np.median(np.stack(got), axis=0).astype(np.uint8)


def all_signs(video, t, boxes, cam):
    """signs() of every box (n x 2); reads the video once."""
    med = median_picture(video, t, cam.size[0])
    out = np.zeros((len(boxes), 2))
    for i, f in frames(video, t, cam.size[0]):
        for r in np.flatnonzero(boxes[:, 0] == i):
            out[r] = signs(f, med, boxes[r, 1:5], int(boxes[r, 6]), cam)
    return out


def lineup(log, event_key: str = ""):
    """The six teams of the log's match from The Blue Alliance, red first."""
    ml = core.load_match_log(str(log))
    key = core.tba_match_key(event_key or core.event_tba_key(ml.event_code), ml)
    info = core.tba_find_video(key, core.load_settings().get("tba_key", ""))[1] if key else {}
    teams = [int(v) for c in ("red", "blue") for v in info.get(c, [])]
    if len(teams) != 6:
        raise RuntimeError(f"no line-up found for {key}; give it with --red and --blue")
    return teams


def report(t, xy, seen, named, teams) -> str:
    lines = []
    for k in range(6):
        v = np.linalg.norm(np.diff(xy[k], axis=0), axis=1) / np.diff(t)
        gaps = np.diff(np.flatnonzero(seen[k]))
        gaps = gaps[gaps > 1] * np.median(np.diff(t))
        lines.append(f"{'red ' if k < 3 else 'blue'} {teams[k]:>5}: detected {seen[k].mean():.0%} of the match, its number known for {named[k].mean():.0%}, "
                     f"longest gap {gaps.max() if len(gaps) else 0:.1f} s, fastest {np.nanpercentile(v, 99) if np.isfinite(v).any() else 0:.1f} m/s")
    lines.append(f"all six together: detected {seen.mean():.0%} of robot time, numbers known for {named.mean():.0%}")
    return "\n".join(lines)


def write_video(video, t, xy, seen, named, teams, cam, path, red_left: bool):
    """The match video beside the field.  A filled dot is a detected robot, a ring one that is only assumed to be there."""
    W, H = 960, 540
    panel = core.FieldPanel(core.load_field(None), W, H, core.RenderStyle(red_left=red_left))
    k = W / cam.size[0]
    fps = 1 / np.median(np.diff(t))
    enc = subprocess.Popen([core.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
                            "-s", f"{2 * W}x{H}", "-r", f"{fps:.3f}", "-i", "-", "-c:v", "libx264", "-crf", "24", "-pix_fmt", "yuv420p",
                            "-movflags", "+faststart", str(path)], stdin=subprocess.PIPE, creationflags=core.NO_WINDOW)
    try:
        for i, f in frames(video, t, cam.size[0]):
            left, right = cv2.resize(f, (W, H), interpolation=cv2.INTER_AREA), panel.base.copy()
            for r in range(6):
                if np.isnan(xy[r, i]).any():
                    continue
                col, name = COLOURS[RED if r < 3 else BLUE], str(teams[r]) + ("" if named[r, i] else "?")
                tail = [tuple(int(v) for v in panel.to_px(*p)) for p in xy[r, max(0, i - 20):i + 1] if np.isfinite(p).all()]
                for a, b in zip(tail, tail[1:]):
                    cv2.line(right, a, b, col, 2, cv2.LINE_AA)
                at = tail[-1]
                cv2.circle(right, at, 13, col if seen[r, i] else (40, 40, 40), -1, cv2.LINE_AA)
                cv2.circle(right, at, 13, (255, 255, 255) if seen[r, i] else col, 2, cv2.LINE_AA)
                cv2.putText(right, name, (at[0] - 20, at[1] - 17), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
                q = cam.project([[*xy[r, i], 0.0]])[0] * k
                if seen[r, i] and np.isfinite(q).all():
                    cv2.circle(left, tuple(int(v) for v in q), 5, col, -1, cv2.LINE_AA)
                    cv2.putText(left, name, (int(q[0]) + 7, int(q[1]) + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
            cv2.putText(right, f"{t[i]:.1f} s   ring = not seen, position assumed   ? = number not read", (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (230, 230, 230), 1, cv2.LINE_AA)
            enc.stdin.write(np.hstack([left, right]).tobytes())
    finally:
        enc.stdin.close()
        enc.wait()


def identify(video, t, boxes, cam, teams, sharp=None, threads: int = 0):
    """Everything after the boxes and the camera: {"t", "teams", "xy", "seen", "named"} and what was found on the way ("sign", "read", "rows",
    "people").  boxes and cam are in pixels of a picture cam.size[0] wide; video may be of any size.  sharp: a copy of the video with more
    detail, to read the numbers from."""
    width, sharp = cam.size[0], sharp or video
    ps = find_pieces(t, boxes, cam)
    rows = np.concatenate([r[(boxes[r, 3] - boxes[r, 1]) >= READ_WIDTH * width / 1280][::READ_EVERY] for *_, r in ps] or [np.zeros(0, int)])
    big = core.video_info(sharp)["width"]
    with ThreadPoolExecutor(2) as ex:                # two passes, over two files on the desktop
        sign = ex.submit(all_signs, video, t, boxes, cam)
        read = ex.submit(bumper_numbers.read_boxes, frames(sharp, t, big), boxes, rows, teams, big / width, threads)
        sign, read = sign.result(), read.result()
    xy, seen, named, people = track(t, ps, sign, read, cam)
    return dict(t=t, teams=np.array(teams), xy=xy, seen=seen, named=named), dict(sign=sign, read=read, rows=rows, people=people)


def main():
    ap = argparse.ArgumentParser(description="Six robots on the field from a match video (experimental).")
    ap.add_argument("video")
    ap.add_argument("--boxes", required=True, help="the .npz of robots.py for this video")
    ap.add_argument("--camera", required=True, help="the .json of camera.py (from any size of the same video)")
    ap.add_argument("--log", help="the match's .wpilog: its line-up is looked up on The Blue Alliance")
    ap.add_argument("--event", default="", help="TBA event key, when the log's event code does not give it (SoCal Showdown: 2026cass)")
    ap.add_argument("--red", help="the line-up by hand: three team numbers with commas")
    ap.add_argument("--blue")
    ap.add_argument("--sharp", help="a 1080p copy of the video to read the numbers from (default <video>_1080.mp4 if it is there)")
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--app", action="store_true", help="show these robots on Scope2429's dashboard for this video")
    ap.add_argument("--out", default=".")
    ap.add_argument("--no-video", action="store_true")
    a = ap.parse_args()
    if not (a.red and a.blue) and not a.log:
        ap.error("give --log, or --red and --blue")
    teams = [int(v) for v in (a.red + "," + a.blue).split(",")] if a.red and a.blue else lineup(a.log, a.event)
    z = np.load(a.boxes)
    t, boxes = z["t"], z["boxes"]
    width = core.video_info(a.video)["width"]
    cam = camera.Camera.load(a.camera).scaled(width)
    sharp = a.sharp or str(Path(a.video).with_name(Path(a.video).stem + "_1080.mp4"))
    sharp = sharp if Path(sharp).exists() else a.video
    data, more = identify(a.video, t, boxes, cam, teams, sharp, a.threads)
    (xy, seen, named), (sign, read, rows, people) = (data[k] for k in ("xy", "seen", "named")), (more[k] for k in ("sign", "read", "rows", "people"))
    base = Path(a.out) / (Path(a.video).stem + "_tracks")
    base.parent.mkdir(parents=True, exist_ok=True)
    np.savez(f"{base}.npz", sign=sign, read=read, **data)
    if a.app:
        np.savez(app_file(a.video), version=APP_VERSION, **data)
    print(f"{len(rows)} of {len(boxes)} boxes read at {core.video_info(sharp)['width']} px, a number clear in {(np.nan_to_num(read, nan=-99).max(1) > LEGIBLE).sum()}")
    print(f"{sum(len(p[1]) for p in people)} boxes in {len(people)} pieces taken for people, at " +
          ", ".join(f"{t[p[1][0]]:.0f}-{t[p[1][-1]]:.0f} s" for p in people))
    print(report(t, xy, seen, named, teams))
    if not a.no_video:
        red_left = core.detect_red_left(a.video)
        write_video(a.video, t, xy, seen, named, teams, cam, f"{base}.mp4", red_left is not False)
        print(f"{base}.mp4")


if __name__ == "__main__":
    main()

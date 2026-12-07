"""
Pre-label broadcast frames for a robot (bumper) detector, for people to correct before training.

For each match: download the 1080p video, find the match start from the broadcast clock, build the empty-field background, find
bumpers 3x a second and follow them, and keep only boxes that belong to a robot followed for >= 2 s that really moved (static red/blue
bits of the field never move).  Then save N frames spread over the match: the wide camera crop as JPEG + YOLO labels
(class 0 = red bumper, 1 = blue bumper).

    python prelabel.py --events 2026dal,2026arc,2026new,2026hop --per-event 6 --frames 20 --out dataset
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

from follow import MATCH, Y0, Y1, Finder, background

sys.path.insert(0, os.path.join(os.environ.get("SCOPE2429_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scope2429")), "helpers"))
HZ = 3.0
GATE = 200


def statbotics(path):
    with urllib.request.urlopen("https://api.statbotics.io/v3" + path, timeout=60) as r:
        return json.loads(r.read())


def download(vid, folder: Path) -> Path:
    out = folder / f"{vid}.mp4"
    if not out.exists():
        subprocess.run(["yt-dlp", "-q", "--no-warnings", "-f", "bv*[height<=1080][vcodec^=avc1]", "-o", str(out),
                        f"https://www.youtube.com/watch?v={vid}"], check=True)
    return out


def start_of(video: Path):
    import webcast
    s = webcast.clock_starts(str(video))
    return s[0] if s else None


def good_boxes(video, start):
    """{sample index: [(box, color)]} for boxes on tracks that lasted >= 2 s and moved >= 60 px."""
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    find = Finder(background(cap, fps, start))
    live, done, frames = [], [], {}
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(start * fps)))
    pos = int(round(start * fps))
    for k in range(int(MATCH * HZ)):
        want = int(round((start + k / HZ) * fps))
        while pos < want:                      # straight through: seeking a 1080p stream decodes from a keyframe every time
            cap.grab()
            pos += 1
        ok, f = cap.read()
        pos += 1
        if not ok:
            break
        dets = find(f[Y0:Y1])
        frames[k] = dets
        for col in ("red", "blue"):
            ds = [d for d in dets if d["color"] == col]
            ts = [tr for tr in live if tr["color"] == col]
            used = set()
            if ds and ts:
                cost = np.array([[np.hypot(d["xy"][0] - tr["pts"][-1][1], d["xy"][1] - tr["pts"][-1][2]) for d in ds] for tr in ts])
                for i, j in zip(*linear_sum_assignment(cost)):
                    if cost[i, j] <= GATE:
                        ts[i]["pts"].append((k, *ds[j]["xy"]))
                        ds[j]["track"] = ts[i]
                        used.add(j)
            for j, d in enumerate(ds):
                if j not in used:
                    tr = {"color": col, "pts": [(k, *d["xy"])]}
                    d["track"] = tr
                    live.append(tr)
        for tr in list(live):
            if k - tr["pts"][-1][0] > 2 * HZ:
                live.remove(tr)
                done.append(tr)
    ok_ids = set()
    for tr in done + live:
        xs, ys = [p[1] for p in tr["pts"]], [p[2] for p in tr["pts"]]
        if (tr["pts"][-1][0] - tr["pts"][0][0]) / HZ >= 2 and max(max(xs) - min(xs), max(ys) - min(ys)) >= 60:
            ok_ids.add(id(tr))
    return {k: [(d["box"], d["color"]) for d in ds if id(d.get("track")) in ok_ids] for k, ds in frames.items()}, fps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", default="2026dal,2026arc,2026new,2026hop")
    ap.add_argument("--per-event", type=int, default=6)
    ap.add_argument("--frames", type=int, default=20)
    ap.add_argument("--videos", default="videos")
    ap.add_argument("--out", default="dataset")
    a = ap.parse_args()
    out, vids = Path(a.out), Path(a.videos)
    (out / "images").mkdir(parents=True, exist_ok=True)
    (out / "labels").mkdir(parents=True, exist_ok=True)
    (out / "preview").mkdir(parents=True, exist_ok=True)
    vids.mkdir(exist_ok=True)
    summary = []
    for ev in a.events.split(","):
        ms = [m for m in statbotics(f"/matches?event={ev}&limit=200") if m.get("comp_level") == "qm" and m.get("video")]
        ms.sort(key=lambda m: m["match_number"])
        pick = [ms[int(i)] for i in np.linspace(0, len(ms) - 1, a.per_event)] if ms else []
        for m in pick:
            key = m["key"]
            try:
                v = download(m["video"], vids)
                st = start_of(v)
                if st is None:
                    print(f"{key}: no clock start, skipped")
                    continue
                boxes, fps = good_boxes(v, st)
            except Exception as e:  # noqa - one bad video must not stop the rest
                print(f"{key}: {type(e).__name__}: {e}")
                continue
            cap = cv2.VideoCapture(str(v))
            ks = sorted(boxes)
            chosen = [ks[int(i)] for i in np.linspace(0, len(ks) - 1, a.frames)]
            n = 0
            for k in chosen:
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(round((st + k / HZ) * fps)))
                ok, f = cap.read()
                if not ok:
                    continue
                img = f[Y0:Y1]
                H, W = img.shape[:2]
                name = f"{key}_{k:04d}"
                cv2.imwrite(str(out / "images" / f"{name}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
                lines, vis = [], img.copy()
                for (x, y, w, h), col in boxes[k]:
                    x, y, w, h = x + 6, y + 2, w - 12, h - 4      # undo the joining dilation (21 x 9) roughly
                    lines.append(f"{0 if col == 'red' else 1} {(x + w / 2) / W:.5f} {(y + h / 2) / H:.5f} {w / W:.5f} {h / H:.5f}")
                    cv2.rectangle(vis, (x, y), (x + w, y + h), (0, 0, 255) if col == "red" else (255, 140, 0), 2)
                (out / "labels" / f"{name}.txt").write_text("\n".join(lines) + ("\n" if lines else ""))
                cv2.imwrite(str(out / "preview" / f"{name}.jpg"), cv2.resize(vis, (960, 278)), [cv2.IMWRITE_JPEG_QUALITY, 75])
                n += 1
            summary.append({"match": key, "start": round(st, 2), "frames": n, "boxes": sum(len(boxes[k]) for k in chosen)})
            print(f"{key}: start {st:.1f}s, {n} frames, {summary[-1]['boxes']} boxes", flush=True)
    (out / "classes.txt").write_text("red\nblue\n")
    (out / "summary.json").write_text(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()

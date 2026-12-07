"""
The GPU video worker: runs on the team server next to the site, takes played matches from Scout2429's queue, and posts per-robot behaviour
(offense / feed / defense shares, speed) back.  Each stage is separate so it can be checked, and replaced, on its own:

    1. queue      GET  /api/worker/queue?event=...          played matches with a YouTube video and no analysis yet
    2. download   yt-dlp, 720p, cached under WORK_DIR/videos
    3. sync       the broadcast's match clock (scope2429's webcast.clock_starts): video time of auto start, so t = 0 is the match
    4. detect     a YOLO model trained on FRC robots (YOLO_WEIGHTS), tracked with ByteTrack; bumper colour from the class or the pixels
    5. identify   bumper numbers read with OCR (RapidOCR) and voted per track; a track nobody could read gets the alliance's leftover team
    6. map        image -> field metres with a homography per event and camera (calibrate.py-style 4 clicks, saved in WORK_DIR/fields.json)
    7. metrics    zones.metrics(tracks) -> POST /api/video

Stages 4-6 need a trained detector and a calibration: see README.md for what exists and what does not.  `--tracks file.json` skips 2-6 and
posts metrics from tracks you made some other way (or by hand), which is also how to test the plumbing end to end.

    python analyze.py --server http://localhost:8010 --event 2026cagle --code ADMIN_CODE            # work the queue
    python analyze.py --server ... --event 2026cagle --match 2026cagle_qm16 --tracks qm16.json      # post one match from tracks
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import zones  # noqa: E402

WORK = Path(os.environ.get("WORK_DIR", HERE / "work"))
SOURCE = "video-v1"                  # stored with every row: bump it when the analysis changes, and old and new rows stay apart


def call(server: str, code: str, path: str, body=None):
    req = urllib.request.Request(server.rstrip("/") + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-Scout-Code": code}, method="GET" if body is None else "POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def download(video_id: str) -> Path:
    out = WORK / "videos" / f"{video_id}.mp4"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["yt-dlp", "-f", "bv*[height<=720][ext=mp4]+ba/b[height<=720]", "--merge-output-format", "mp4", "-o", str(out),
                        f"https://www.youtube.com/watch?v={video_id}"], check=True)
    return out


def match_start(video: Path) -> float | None:
    """Video time of auto start from the on-screen clock, using the desktop app's reader (scope2429/helpers/webcast.py at the repository root)."""
    helpers = Path(os.environ.get("SCOPE2429_DIR", HERE.parents[1] / "scope2429")) / "helpers"
    sys.path.insert(0, str(helpers))
    try:
        import webcast
        starts = sorted(webcast.clock_starts(str(video)))
    except Exception as e:  # noqa - no OpenCV, clock not readable
        print(f"  clock not read: {e}")
        return None
    return starts[0] if starts else None


def track(video: Path, start: float, match: dict) -> dict:
    """{team: [(t, x, y), ...]} from the video.  Needs YOLO_WEIGHTS (ultralytics), a field calibration and, for identity, RapidOCR."""
    weights = os.environ.get("YOLO_WEIGHTS")
    cal = json.loads((WORK / "fields.json").read_text()).get(match["key"].split("_")[0]) if (WORK / "fields.json").exists() else None
    if not weights or not cal:
        raise RuntimeError("no detector (YOLO_WEIGHTS) or no field calibration for this event (WORK_DIR/fields.json); see README.md")
    import cv2
    import numpy as np
    from ultralytics import YOLO
    try:
        from rapidocr_onnxruntime import RapidOCR               # the same reader as training/follow.py and Gear's receipts
        reader = RapidOCR()
    except ImportError:
        reader = None
    H = np.array(cal["homography"], dtype=float)              # image pixels (at 1280x720) -> field metres
    model = YOLO(weights)
    raw: dict = {}                                             # track id -> {"pts": [(t, x, y)], "votes": {team: n}, "color": {red: n, blue: n}}
    teams = {c: [str(t) for t in match[c]] for c in ("red", "blue")}
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    cap.release()
    stride = 2                                                 # every other frame: 15 Hz is plenty for robots
    for i, res in enumerate(model.track(source=str(video), stream=True, persist=True, tracker="bytetrack.yaml", vid_stride=stride, verbose=False)):
        tm = i * stride / fps - start
        if tm < 0 or tm > zones.MATCH_END or res.boxes is None or res.boxes.id is None:
            continue
        img = cv2.resize(res.orig_img, (1280, 720))
        sx, sy = 1280 / res.orig_img.shape[1], 720 / res.orig_img.shape[0]
        for box, tid, cls in zip(res.boxes.xyxy.cpu().numpy(), res.boxes.id.cpu().numpy().astype(int), res.boxes.cls.cpu().numpy().astype(int)):
            x1, y1, x2, y2 = box[0] * sx, box[1] * sy, box[2] * sx, box[3] * sy
            foot = np.array([[(x1 + x2) / 2, y2, 1.0]])            # the bumper's bottom centre touches the carpet
            fx, fy, fw = (H @ foot.T).ravel()
            r = raw.setdefault(tid, {"pts": [], "votes": {}, "color": {"red": 0, "blue": 0}})
            r["pts"].append((round(tm, 2), float(fx / fw), float(fy / fw)))
            name = res.names.get(cls, "")
            if name in ("red", "blue"):
                r["color"][name] += 1
            if reader is not None and len(r["pts"]) % 15 == 1:      # OCR now and then, not every frame
                crop = img[int(y1 + 0.6 * (y2 - y1)):int(y2), int(x1):int(x2)]
                found, _ = reader(crop) if crop.size else (None, None)
                for _bb, text, conf in found or []:
                    text = "".join(ch for ch in text if ch.isdigit())   # bumper numbers are digits only
                    if float(conf) > 0.4 and text in teams["red"] + teams["blue"]:
                        r["votes"][text] = r["votes"].get(text, 0) + 1
    # each team gets the track(s) that voted for it most; tracks with no readable number are dropped (better no data than wrong data)
    out: dict = {}
    for r in raw.values():
        if r["votes"]:
            team = max(r["votes"], key=r["votes"].get)
            out.setdefault(int(team), []).extend(r["pts"])
    return out


def run_match(args, match: dict, tracks: dict | None = None) -> None:
    colors = {int(t): c for c in ("red", "blue") for t in match[c]}
    if tracks is None:
        video = download(match["video"])
        start = match_start(video)
        if start is None:
            print(f"  {match['key']}: no match start found in the video, skipped")
            return
        tracks = track(video, start, match)
    m = zones.metrics({int(k): [tuple(p) for p in v] for k, v in tracks.items()}, colors)
    call(args.server, args.code, "/api/video", {"event": args.event, "match_key": match["key"], "source": SOURCE, "teams": m})
    print(f"  {match['key']}: posted {len(m)} robots")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default=os.environ.get("SCOUT_SERVER", "http://localhost:8010"))
    ap.add_argument("--code", default=os.environ.get("ADMIN_CODE", ""))
    ap.add_argument("--event", required=True)
    ap.add_argument("--match", help="one match key instead of the whole queue")
    ap.add_argument("--tracks", help="JSON {team: [[t, x, y], ...]}: skip download / detection and post these")
    ap.add_argument("--loop", type=int, default=0, help="poll the queue every N seconds (0 = once)")
    args = ap.parse_args()
    while True:
        todo = call(args.server, args.code, f"/api/worker/queue?event={args.event}")["todo"]
        if args.match:                                         # any match, analysed before or not
            todo = [m for m in call(args.server, args.code, f"/api/event/{args.event}/matches")["matches"] if m["key"] == args.match]
        print(f"{len(todo)} matches to analyse")
        for m in todo:
            try:
                run_match(args, m, json.loads(Path(args.tracks).read_text()) if args.tracks else None)
            except Exception as e:  # noqa - one bad video must not stop the queue
                print(f"  {m['key']}: {type(e).__name__}: {e}")
        if not args.loop:
            break
        time.sleep(args.loop)


if __name__ == "__main__":
    main()

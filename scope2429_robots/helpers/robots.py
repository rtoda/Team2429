"""
Robots in the broadcast video, found with Team 3128's bumper detector.  EXPERIMENTAL, phase 1: boxes in the picture only.
Nothing in Scope2429 calls this yet; run it by hand from the scope2429 folder:

    python helpers/robots.py <video.mp4> --start 6.3 --end 169 --out <folder>

It writes <video>_robots.mp4 (the boxes drawn on the picture) and <video>_robots.npz (the boxes), and prints the speed and the
stretches where the detector probably missed a robot.

MODEL.  robots.onnx from https://huggingface.co/escouting3128/manta-vision (Team 3128, AGPL-3.0).  It is downloaded once to
~/.scope2429/models, pinned to one commit and checked by SHA-256, and is never stored in this repo.  Ask before it, or anything
made from it, goes into the web app: the AGPL covers network use.

FORMAT.  Not in the repo's manifest; checked on real frames (2026cascmp Q7) and against the metadata inside the file.  A YOLOv8 detector:
input RGB, 0-1, 1280 x 736, the picture scaled to fit and padded with grey (a 720p frame gets 8 rows above and below).  Output
6 x 19320: box centre x, centre y, width, height in input pixels, then a score for each class.  The classes are RED BUMPER and BLUE
BUMPER: a box is around a robot's bumpers, not the whole robot, so its bottom edge is near the carpet.

No pixel position of a broadcast layout is assumed here: they differ between events, which is what ended the fuel counting in balls.py.
view_split() finds the line between the main camera and the corner cameras in each video.

FIRST RESULTS (2026cascmp Q7, 720p, 2026-12-19, i5-13500H, no GPU): 10 frames a second take 1.4 x the match's length.  In 40 frames
checked by eye about 150 of 175 at least partly visible robots were boxed, all in the right colour; the misses were mostly robots cut
off by a hub, a person or the picture's edge, or with no bumper in sight.  The 15 false boxes were all red and all on one referee.
Searching the left and right halves enlarged took twice as long and found no more, so it was dropped.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np

import core

MODEL_COMMIT = "7ca09eef5e335e0df44ed090fc59168c355b0b33"
MODEL_URL = f"https://huggingface.co/escouting3128/manta-vision/resolve/{MODEL_COMMIT}/robots.onnx"
MODEL_SHA256 = "4e82cf0eccfc16896ba7e8b8c4ffd0cc5631c180f019c571afff56ca627acd4b"
MODEL_FILE = core.APP_DIR / "models" / f"robots_{MODEL_COMMIT[:8]}.onnx"

IN_W, IN_H = 1280, 736
RED, BLUE = 0, 1                                     # the model's class order
CONF, IOU = 0.35, 0.5
COLOURS = {RED: (60, 60, 255), BLUE: (255, 150, 40)}  # BGR


def model_path() -> Path:
    """The detector file, downloaded on first use.  A file with the wrong checksum is never left in place or used."""
    if MODEL_FILE.exists() and hashlib.sha256(MODEL_FILE.read_bytes()).hexdigest() == MODEL_SHA256:
        return MODEL_FILE
    with urllib.request.urlopen(MODEL_URL, timeout=60) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise RuntimeError("robots.onnx: the download does not match the expected checksum")
    MODEL_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = MODEL_FILE.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, MODEL_FILE)
    return MODEL_FILE


def onnx_session(path, threads: int = 0):
    """An onnxruntime session on the NVIDIA GPU when there is one that works (the onnxruntime-gpu package), else on the CPU."""
    try:
        import onnxruntime as ort
    except ImportError:
        raise RuntimeError("onnxruntime not found. Run:  pip install onnxruntime")
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = threads
    if "CUDAExecutionProvider" in ort.get_available_providers():
        try:
            ort.preload_dlls()                       # the CUDA libraries that came with the package
            return ort.InferenceSession(str(path), opt, providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
        except Exception as e:  # noqa - no driver, card not passed through, too little memory: slower is better than not at all
            print(f"the GPU could not be used, using the CPU: {e}", file=sys.stderr)
    return ort.InferenceSession(str(path), opt, providers=["CPUExecutionProvider"])


class Detector:
    def __init__(self, threads: int = 0):
        """threads: CPU threads for the model, 0 = onnxruntime's choice (one per physical core)."""
        self.session = onnx_session(model_path(), threads)

    def detect(self, img, conf: float = CONF):
        """Boxes in a BGR picture of any size: an (n, 6) array of x1, y1, x2, y2 (pixels of `img`), score, class."""
        h, w = img.shape[:2]
        k = min(IN_W / w, IN_H / h)
        nw, nh = round(w * k), round(h * k)
        if (nw, nh) != (w, h):
            img = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
        x0, y0 = (IN_W - nw) // 2, (IN_H - nh) // 2
        pad = np.full((IN_H, IN_W, 3), 114, np.uint8)
        pad[y0:y0 + nh, x0:x0 + nw] = img
        x = pad[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255.0
        out = self.session.run(None, {"images": x})[0][0]
        out = out[:, out[4:].max(0) >= conf]
        cx, cy, bw, bh = out[:4]
        boxes = np.stack([(cx - bw / 2 - x0) / k, (cy - bh / 2 - y0) / k, (cx + bw / 2 - x0) / k, (cy + bh / 2 - y0) / k,
                          out[4:].max(0), out[4:].argmax(0)], 1)
        boxes[:, [0, 2]] = boxes[:, [0, 2]].clip(0, w)
        boxes[:, [1, 3]] = boxes[:, [1, 3]].clip(0, h)
        return _nms(boxes)


def _nms(b):
    """One box per robot: of overlapping boxes (of either class, a robot has one colour) the surest."""
    if not len(b):
        return b
    xywh = np.column_stack([b[:, :2], b[:, 2:4] - b[:, :2]])
    keep = cv2.dnn.NMSBoxes(xywh.tolist(), b[:, 4].tolist(), 0.0, IOU)
    return b[np.array(keep, int).ravel()]


def view_split(video, n: int = 24) -> int | None:
    """The picture row where the main camera's view ends and the corner cameras begin, or None when the video has no such line.
    Found as the row with a brightness step across nearly the whole width in the average of `n` frames spread over the video: the
    border of a composite stands still while everything in it moves."""
    cap = cv2.VideoCapture(str(video))
    total = cap.get(cv2.CAP_PROP_FRAME_COUNT) / (cap.get(cv2.CAP_PROP_FPS) or 30.0)
    acc, m = None, 0
    for i in range(n):
        cap.set(cv2.CAP_PROP_POS_MSEC, total * (0.1 + 0.8 * i / (n - 1)) * 1000.0)
        ok, f = cap.read()
        if ok:
            full = f.shape[0]
            f = cv2.resize(f, (round(f.shape[1] * 720 / full), 720), interpolation=cv2.INTER_AREA).astype(np.float32)      # sharp at every size
            acc, m = (f if acc is None else acc + f), m + 1
    cap.release()
    if not m:
        return None
    avg = acc / m
    step = np.abs(avg[2:] - avg[:-2]).max(2)          # row y+1's step, per column
    h = avg.shape[0]
    share = (step > 12).mean(1)                       # how much of the width has a step at this row
    a, b = int(h * 0.5), int(h * 0.8)
    y = a + int(np.argmax(share[a:b]))
    return round((y + 1) * full / 720) if share[y] >= 0.75 else None


def measure(video, t0: float, t1: float, fps: float = 10.0, conf: float = CONF, threads: int = 0,
            on_frame=None, progress=None) -> dict:
    """Detect on `fps` frames a second from t0 to t1 (video seconds).  Only the main camera's view is searched (the whole picture if
    it has no corner views).  Returns t (one per frame), boxes (n x 7: frame index, then a detect() row), split, and the seconds spent
    reading the video and in the model.  on_frame(frame, boxes, t) is called for each."""
    det = Detector(threads)
    split = view_split(video)
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError(f"cannot open {video}")
    vfps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    cap.set(cv2.CAP_PROP_POS_MSEC, t0 * 1000.0)
    ts, rows, s_read, s_model = [], [], 0.0, 0.0
    n, taken = int((t1 - t0) * vfps), 0
    for i in range(n):
        c = time.perf_counter()
        ok = cap.grab()
        due = i >= taken * vfps / fps
        if ok and due:
            ok, f = cap.retrieve()
        s_read += time.perf_counter() - c
        if not ok:
            break
        if not due:
            continue
        taken += 1
        c = time.perf_counter()
        view = f if split is None else f[:split]
        b = det.detect(view, conf)
        s_model += time.perf_counter() - c
        rows.append(np.column_stack([np.full(len(b), len(ts)), b]))
        ts.append(t0 + i / vfps)
        if on_frame:
            on_frame(f, b, ts[-1])
        if progress and taken % 50 == 0:
            progress(i / n)
    cap.release()
    return {"t": np.array(ts), "boxes": np.concatenate(rows) if rows else np.zeros((0, 7)), "split": split,
            "s_read": s_read, "s_model": s_model}


def dropouts(res: dict, max_gap_s: float = 1.0):
    """Boxes that vanish and come back near the same place within max_gap_s: [(from, to, class, x, y)], times in video seconds.  A
    robot does not leave the field, so each is the detector losing it or something passing in front of it."""
    t, tracks, out = res["t"], [], []
    for i in range(len(t)):
        free = [r for r in res["boxes"][res["boxes"][:, 0] == i]]
        tracks = [k for k in tracks if t[i] - t[k[0]] <= max_gap_s + 1e-6]
        for k in sorted(tracks, key=lambda k: -k[0]):
            b = k[1]
            reach = (b[3] - b[1]) * min(0.5 + 0.25 * (i - k[0]), 1.5)      # further away the longer it was gone
            near = [(np.hypot(*((r[1:3] + r[3:5]) - (b[1:3] + b[3:5])) / 2), j) for j, r in enumerate(free) if r[6] == b[6]]
            if near and min(near)[0] <= reach:
                r = free.pop(min(near)[1])
                if i - k[0] > 1:
                    out.append((t[k[0]], t[i], int(b[6]), (b[1] + b[3]) / 2, b[4]))
                k[0], k[1] = i, r
        tracks += [[i, r] for r in free]
    return out


def draw(frame, boxes, t: float):
    img = frame.copy()
    for x1, y1, x2, y2, score, cls in boxes:
        c = COLOURS[int(cls)]
        cv2.rectangle(img, (int(x1), int(y1)), (int(x2), int(y2)), c, 2)
        cv2.putText(img, f"{score:.2f}", (int(x1), int(y1) - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, c, 1, cv2.LINE_AA)
    n = [int((boxes[:, 5] == k).sum()) for k in (RED, BLUE)]
    cv2.putText(img, f"{t:.1f}s  red {n[0]}  blue {n[1]}", (8, 110), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2, cv2.LINE_AA)
    return img


def report(res: dict) -> str:
    t, b, n = res["t"], res["boxes"], len(res["t"])
    if not n:
        return "no frames read"
    cnt = {k: np.bincount(b[b[:, 6] == k][:, 0].astype(int), minlength=n) for k in (RED, BLUE)}
    both = cnt[RED] + cnt[BLUE]
    d = dropouts(res)
    lines = [f"{n} frames over {t[-1] - t[0]:.0f} s of video; main view above row {res['split']}",
             f"model {1000 * res['s_model'] / n:.0f} ms a frame ({res['s_model']:.0f} s), reading the video {1000 * res['s_read'] / n:.0f} ms a frame "
             f"({res['s_read']:.0f} s), together {(res['s_model'] + res['s_read']) / max(t[-1] - t[0], 1e-9):.2f} x the match's length"]
    for k, name in ((RED, "red"), (BLUE, "blue")):
        lines.append(f"{name:5}" + "  ".join(f"{j}: {(cnt[k] == j).mean():.0%}" for j in range(4)) + f"  more than 3: {(cnt[k] > 3).mean():.0%}")
    lines.append(f"all six: {((cnt[RED] == 3) & (cnt[BLUE] == 3)).mean():.0%} of frames, mean {both.mean():.1f} boxes")
    lines.append(f"{len(d)} short dropouts (a box gone for up to 1 s), {sum(y - x for x, y, *_ in d):.0f} robot-seconds")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Find robots in a match video (experimental).")
    ap.add_argument("video")
    ap.add_argument("--start", type=float, default=0.0, help="video second to start at")
    ap.add_argument("--end", type=float, default=1e9)
    ap.add_argument("--fps", type=float, default=10.0, help="frames a second to look at")
    ap.add_argument("--conf", type=float, default=CONF)
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--out", default=".", help="folder for the video and the boxes")
    a = ap.parse_args()
    info = core.video_info(a.video)
    end = min(a.end, info["duration"] or a.end)
    base = Path(a.out) / (Path(a.video).stem + "_robots")
    base.parent.mkdir(parents=True, exist_ok=True)
    enc = subprocess.Popen([core.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
                            "-s", f"{info['width']}x{info['height']}", "-r", str(a.fps), "-i", "-", "-c:v", "libx264", "-crf", "24",
                            "-pix_fmt", "yuv420p", "-movflags", "+faststart", f"{base}.mp4"],
                           stdin=subprocess.PIPE, creationflags=core.NO_WINDOW)
    try:
        res = measure(a.video, a.start, end, a.fps, a.conf, a.threads,
                      on_frame=lambda f, b, t: enc.stdin.write(draw(f, b, t).tobytes()),
                      progress=lambda p: print(f"\r{p:.0%}", end="", file=sys.stderr, flush=True))
    finally:
        enc.stdin.close()
        enc.wait()
    print(file=sys.stderr)
    np.savez(f"{base}.npz", t=res["t"], boxes=res["boxes"], split=-1 if res["split"] is None else res["split"])
    print(report(res))
    print(f"{base}.mp4")


if __name__ == "__main__":
    main()

"""
Finds the other robots in match videos for Scope2429 Web, on the team server.  A program of its own, in an image of its own.

WHY SEPARATE.  It runs Team 3128's models (AGPL-3.0, https://huggingface.co/escouting3128/manta-vision, downloaded on first use and never
stored here).  The website contains none of that: it leaves a request, and gets back where the robots were, as a file of positions.

    /data  (read only)    the website's data: the robot logs and uploaded clips
    /jobs                 shared with the website:
        <id>.request.json     website -> worker: {"id", "teams": [6, red first], "youtube_url", "clip": bool, "offset"}
        <id>.status.json      worker -> website: {"status": "running" | "done" | "failed", "progress", "message", "at"}
        <id>.robots.json      worker -> website: the positions (field_robots.py); the website checks it like an upload and files it
        worker.json           a sign of life, every few seconds: {"at", "device", "busy"}
        home/                 the models and the videos being worked on

One match at a time, oldest request first, each in a process of its own: whatever happens in it (a broken video, no memory left) ends with
it.  It uses the NVIDIA GPU when the image has onnxruntime-gpu and the card is there, else the CPU.

    python worker.py              the service
    python worker.py --job <id>   one request, as the service runs it
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA, JOBS = Path(os.environ.get("DATA_DIR", "/data")), Path(os.environ.get("JOBS_DIR", "/jobs"))
SCOPE = Path(os.environ.get("SCOPE2429_DIR", HERE.parent / "scope2429"))
THREADS = int(os.environ.get("ROBOTS_THREADS", "0"))
TIMEOUT_S = int(os.environ.get("ROBOTS_TIMEOUT_S", "10800"))
BEAT_S = 10
WIDTH = 1280                                         # the size the boxes are worked with, whatever the video's
FPS = 10.0
ID = re.compile(r"^[0-9a-f]{16}$")


def write_json(path: Path, value) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value), encoding="utf-8")
    tmp.replace(path)                                # a reader never sees half of it


def status(log_id: str, state: str, progress: float, message: str, **more) -> None:
    write_json(JOBS / f"{log_id}.status.json", {"status": state, "progress": round(progress, 3), "message": message[:300], "at": time.time(), **more})


class Stopped(RuntimeError):
    """A reason the person who asked can do something about."""


# ------------------------------------------------------------------------------------------------------------- one match
def find(log_id: str) -> None:
    """Request -> positions file.  Raises Stopped with a reason."""
    for p in (SCOPE / "helpers", HERE / "helpers"):
        sys.path.insert(0, str(p))
    import arrows
    import camera
    import core
    import field_robots
    import robot_tracks
    import robots
    import webcast
    camera.LAYOUT, camera.REFS = HERE / "2026-rebuilt-welded_json", HERE / "camera_refs"

    started = time.time()
    req = json.loads((JOBS / f"{log_id}.request.json").read_text(encoding="utf-8"))
    teams = [int(v) for v in req["teams"]]
    folder = DATA / "logs" / log_id
    logs = sorted(folder.glob("*.wpilog"))
    if not logs:
        raise Stopped("the robot log is gone")
    ml = core.load_match_log(str(logs[0]), [])
    if not ml.has_match:
        raise Stopped("this log has no match start, so it cannot be lined up with a video")

    def step(at: float, message: str):
        status(log_id, "running", at, message)
    fetched = None
    if req.get("clip"):
        video = folder / "clip.mp4"
        if not video.exists():
            raise Stopped("the match clip is gone")
    else:
        step(0.0, "downloading the match video (1080p)")
        try:
            video = fetched = Path(core.download_youtube(req["youtube_url"], lambda f, m: step(0.05 * f, f"downloading the match video {f:.0%}"),
                                                         max_height=1080, max_hours=1.0))
        except Exception as e:  # noqa - YouTube refuses servers now and then
            raise Stopped("the match video could not be downloaded from YouTube: " + (str(e).strip().splitlines() or ["no reason given"])[0][:180])
    try:
        info = core.video_info(video)
        if not info["width"] or not info["duration"]:
            raise Stopped("the video could not be read")
        step(0.05, "finding the start of the match")
        start = float(req.get("offset") or 0.0)
        if not start:
            start = float(webcast.sync_video(str(video), ml)[0])
        auto_s = (ml.auto_end - ml.auto_start) if ml.auto_end else None
        lit = arrows.find_start(str(video), estimate=start, window=5.0, auto_s=auto_s)
        if lit and abs(lit["time"] - start) <= 5.0:  # nearer to the robot's log than the match clock was, on the matches checked
            start = float(lit["time"])
        rate = webcast.clock_rate(str(video), ml, start)
        end = min(start + ml.match_len * rate, info["duration"] - 0.2)
        if end - start < 60:
            raise Stopped(f"the video ends {max(0, end - start):.0f} s after the start of the match: check the offset")

        step(0.10, "finding the camera from the field's AprilTags")
        try:
            cam, _ = camera.calibrate(str(video), start + 5, end - 3)
        except RuntimeError as e:
            raise Stopped(f"the camera's position could not be worked out from this video ({e})")
        cam = cam.scaled(WIDTH)

        step(0.18, "finding the robots")
        res = robots.measure(str(video), start, end, FPS, threads=THREADS, progress=lambda f: step(0.18 + 0.42 * f, f"finding the robots {f:.0%}"))
        t, boxes = res["t"], res["boxes"]
        if len(t) < 100 or not len(boxes):
            raise Stopped("no robots were found in the video")
        boxes[:, 1:5] *= WIDTH / info["width"]
        step(0.60, "reading the team numbers and following the robots")
        data, _ = robot_tracks.identify(str(video), t, boxes, cam, teams, threads=THREADS)
        found = field_robots.FieldRobots.from_tracks(data, ml.t_ref + (t - start) / rate)
        text = field_robots.to_json(found, ml.t_ref, field_robots.log_id(logs[0]))
        field_robots.parse(text)
        out = JOBS / f"{log_id}.robots.json"
        out.with_suffix(".tmp").write_text(text, encoding="utf-8")
        out.with_suffix(".tmp").replace(out)
        shown = {str(v): round(float((found.show[k] != 0).mean()), 2) for k, v in enumerate(found.teams)}
        status(log_id, "done", 1.0, "done", seconds=round(time.time() - started), shown=shown, start=round(start, 2), rate=round(rate, 4),
               camera=cam.notes)
    finally:
        if fetched:
            fetched.unlink(missing_ok=True)          # 100 MB or more each; the website keeps its own copy


def run_job(log_id: str) -> int:
    try:
        find(log_id)
        return 0
    except Stopped as e:
        status(log_id, "failed", 0.0, str(e))
    except Exception as e:  # noqa - the service must hear about it in any case
        import traceback
        traceback.print_exc()
        status(log_id, "failed", 0.0, f"something went wrong in the robot finder ({type(e).__name__}); its log says more")
    return 1


# ------------------------------------------------------------------------------------------------------------- the service
def device() -> str:
    """What the models will really run on (asked in a process of its own: a GPU that does not work can take the process with it)."""
    code = ("import sys; sys.path[:0] = %r; import robots; s = robots.Detector().session; "
            "print('DEVICE', 'gpu' if s.get_providers()[0].startswith('CUDA') else 'cpu')") % [str(HERE / "helpers"), str(SCOPE / "helpers")]
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return "cpu"
    if r.stderr.strip():
        print(r.stderr.strip()[-1500:], flush=True)
    return "gpu" if "DEVICE gpu" in r.stdout else "cpu"


def waiting() -> list:
    """Requests that have no answer yet, oldest first."""
    out = []
    for p in JOBS.glob("*.request.json"):
        log_id = p.name.split(".")[0]
        try:
            if ID.match(log_id) and not (JOBS / f"{log_id}.status.json").exists():
                out.append((p.stat().st_mtime, log_id))
        except OSError:
            continue                                 # taken back just now
    return [log_id for _, log_id in sorted(out)]


def last_status(log_id: str):
    try:
        return json.loads((JOBS / f"{log_id}.status.json").read_text(encoding="utf-8")).get("status")
    except (OSError, ValueError, AttributeError):
        return None


def run_one(log_id: str, command=None) -> None:
    """One request in a process of its own, watched: ended when it takes too long or the request is taken back."""
    request = JOBS / f"{log_id}.request.json"
    status(log_id, "running", 0.0, "starting")
    job = subprocess.Popen(command or [sys.executable, str(Path(__file__).resolve()), "--job", log_id])
    t0 = time.time()
    while job.poll() is None:
        if time.time() - t0 > TIMEOUT_S or not request.exists():
            job.kill()
            job.wait()
            break
        time.sleep(min(2.0, TIMEOUT_S / 10))
    if not request.exists():                         # cancelled on the page: leave nothing behind
        for kind in ("status", "robots"):
            (JOBS / f"{log_id}.{kind}.json").unlink(missing_ok=True)
    elif last_status(log_id) == "running":           # it never got to say why
        why = "took too long and was stopped" if time.time() - t0 > TIMEOUT_S else f"stopped by itself (code {job.returncode}; out of memory?)"
        status(log_id, "failed", 0.0, "the robot finder " + why)
    print("end", log_id, job.returncode, f"{time.time() - t0:.0f} s", flush=True)


def serve() -> None:
    JOBS.mkdir(parents=True, exist_ok=True)
    busy = {"id": "", "device": "starting"}

    def beat():
        while True:
            try:
                write_json(JOBS / "worker.json", {"at": time.time(), "device": busy["device"], "busy": busy["id"]})
            except OSError as e:
                print("cannot write to the jobs folder:", e, flush=True)
            time.sleep(BEAT_S)
    threading.Thread(target=beat, daemon=True).start()
    for p in JOBS.glob("*.status.json"):             # a job that was cut off by a restart is begun again
        if last_status(p.name.split(".")[0]) in (None, "running"):
            p.unlink(missing_ok=True)
    busy["device"] = device()
    print("robot finder ready, on the", busy["device"], flush=True)
    while True:
        for log_id in waiting()[:1]:
            busy["id"] = log_id
            print("start", log_id, flush=True)
            run_one(log_id)
            busy["id"] = ""
        time.sleep(3)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--job")
    a = ap.parse_args()
    if a.job:
        sys.exit(run_job(a.job))
    serve()

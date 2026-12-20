"""Refresh scope2429/ from the desktop app in FRC2429_2026 (gui/scope2429), which Scope2429 Web's image is built with.

The desktop Scope2429 lives in the FRC2429_2026 repository; this repository keeps a copy so the web app builds on its own.  Run this
after the desktop app's log reader or dashboard renderer changes, check Scope2429 Web's tests, and commit the copy.

The modules that find robots in a match video do NOT go into scope2429/, which the website is built with: they use Team 3128's AGPL-3.0 models,
whose licence covers use over a network.  They go into scope2429_robots/, the separate program that runs them on the server (worker.py there).
The website only gets the positions it found (a .robots.json, read by field_robots.py, which has none of that code).

    python tools/sync_scope2429.py [path/to/FRC2429_2026]      (default: the FRC2429_2026 folder next to this repository)
"""
import shutil
import subprocess
import sys
from pathlib import Path

FINDERS = ("robots.py", "camera.py", "bumper_numbers.py", "robot_tracks.py")
LEFT_OUT = (*FINDERS, "track_score.py", "*.onnx", "camera_refs")

ROOT = Path(__file__).resolve().parents[1]
src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "FRC2429_2026"
src = src / "gui" / "scope2429"
if not (src / "scope2429.py").is_file():
    sys.exit(f"no Scope2429 at {src}")
dst = ROOT / "scope2429"
shutil.rmtree(dst, ignore_errors=True)
shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", *LEFT_OUT))
robots = ROOT / "scope2429_robots"
for sub in ("helpers", "camera_refs"):
    shutil.rmtree(robots / sub, ignore_errors=True)
(robots / "helpers").mkdir(parents=True)
for name in FINDERS:
    if (src / "helpers" / name).is_file():
        shutil.copy2(src / "helpers" / name, robots / "helpers" / name)
if (src / "camera_refs").is_dir():
    shutil.copytree(src / "camera_refs", robots / "camera_refs")
shutil.copy2(src.parent / "2026-rebuilt-welded_json", robots / "2026-rebuilt-welded_json")
try:
    rev = subprocess.run(["git", "-C", str(src), "log", "-1", "--format=%h %cs %s"], capture_output=True, text=True).stdout.strip()
    if subprocess.run(["git", "-C", str(src), "status", "--porcelain", "."], capture_output=True, text=True).stdout.strip():
        rev += " + changes not committed yet"
except OSError:
    rev = ""
(dst / "SYNCED_FROM.txt").write_text(f"Copied from FRC2429_2026/gui/scope2429 by tools/sync_scope2429.py.\n{rev}\n", encoding="utf-8")
print(f"scope2429/ refreshed from {src}" + (f" ({rev})" if rev else ""))

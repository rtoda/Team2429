"""Refresh scope2429/ from the desktop app in FRC2429_2026 (gui/scope2429), which Scope2429 Web's image is built with.

The desktop Scope2429 lives in the FRC2429_2026 repository; this repository keeps a copy so the web app builds on its own.  Run this
after the desktop app's log reader or dashboard renderer changes, check Scope2429 Web's tests, and commit the copy.

    python tools/sync_scope2429.py [path/to/FRC2429_2026]      (default: the FRC2429_2026 folder next to this repository)
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "FRC2429_2026"
src = src / "gui" / "scope2429"
if not (src / "scope2429.py").is_file():
    sys.exit(f"no Scope2429 at {src}")
dst = ROOT / "scope2429"
shutil.rmtree(dst, ignore_errors=True)
shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
try:
    rev = subprocess.run(["git", "-C", str(src), "log", "-1", "--format=%h %cs %s"], capture_output=True, text=True).stdout.strip()
    if subprocess.run(["git", "-C", str(src), "status", "--porcelain", "."], capture_output=True, text=True).stdout.strip():
        rev += " + changes not committed yet"
except OSError:
    rev = ""
(dst / "SYNCED_FROM.txt").write_text(f"Copied from FRC2429_2026/gui/scope2429 by tools/sync_scope2429.py.\n{rev}\n", encoding="utf-8")
print(f"scope2429/ refreshed from {src}" + (f" ({rev})" if rev else ""))

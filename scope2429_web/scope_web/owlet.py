"""
CTRE's `owlet` turns a .hoot log into a wpilog.  The desktop Scope2429 finds the copy AdvantageScope downloaded; a server has no
AdvantageScope, so this fetches owlet the same way AdvantageScope does: CTRE publishes an index of its tools, and each Phoenix log
version ("compliancy") has its own owlet.  They go in ~/.scope2429/bin, named owlet-<version>-C<compliancy>, where hoot.py looks.

Only the compliancies the team's robots can write are fetched (MIN_COMPLIANCY): 18 and up is Phoenix 2026 and the 2027 alphas.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import threading
import time
import urllib.request
from pathlib import Path

INDEX_URL = "https://redist.ctr-electronics.com/index.json"
MIN_COMPLIANCY = 18
RECHECK_S = 3600.0
_lock = threading.Lock()
_last_check = 0.0


def platform_key() -> str:
    """The name CTRE's index uses for this machine."""
    if sys.platform == "win32":
        return "windowsx86-64"
    if sys.platform == "darwin":
        return "macosuniversal"
    m = platform.machine().lower()
    return "linuxarm64" if m in ("aarch64", "arm64") else "linuxarm32" if m.startswith("arm") else "linuxx86-64"


def _get(url: str, timeout: float = 60.0) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "scope2429-web"}), timeout=timeout) as r:
        return r.read()


def ensure_owlets(bin_dir, fetch=_get, min_compliancy: int = MIN_COMPLIANCY, force: bool = False) -> list:
    """Make sure the owlets for the current Phoenix versions are in bin_dir; returns the paths present afterwards.
    Checked at most once an hour.  Raises if CTRE's index cannot be read and nothing is installed yet."""
    global _last_check
    bin_dir = Path(bin_dir)
    with _lock:
        have = sorted(bin_dir.glob("owlet-*")) if bin_dir.is_dir() else []
        if have and not force and time.time() - _last_check < RECHECK_S:
            return have
        try:
            index = json.loads(fetch(INDEX_URL))
            tool = next(t for t in index["Tools"] if t["Name"] == "owlet")
        except Exception as e:  # noqa - offline: use what is already here
            if have:
                return have
            raise RuntimeError(f"could not read CTRE's tool list ({type(e).__name__}) and no owlet is installed") from e
        key = platform_key()
        bin_dir.mkdir(parents=True, exist_ok=True)
        for ch in index.get("ChannelCompliancy", []):
            n = ch["Compliancy"]
            if n < min_compliancy:
                continue
            items = [i for i in tool["Items"] if i["Compliancy"] == n and key in i["Urls"]]
            if not items:
                continue
            best = max(items, key=lambda i: [int(p) if p.isdigit() else 0 for p in i["Version"].split(".")])
            name = f"owlet-{best['Version']}-C{n}" + (".exe" if key.startswith("windows") else "")
            dest = bin_dir / name
            want = best["Urls"].get(key + "-sha1", "")
            if dest.is_file() and (not want or hashlib.sha1(dest.read_bytes()).hexdigest() == want):
                continue
            data = fetch(best["Urls"][key])
            if want and hashlib.sha1(data).hexdigest() != want:
                raise RuntimeError(f"{name}: the download does not match CTRE's checksum")
            for old in bin_dir.glob(f"owlet-*-C{n}*"):                       # an older version of the same compliancy
                old.unlink(missing_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".part")
            tmp.write_bytes(data)
            os.chmod(tmp, 0o755)
            tmp.replace(dest)
        _last_check = time.time()
        return sorted(bin_dir.glob("owlet-*"))

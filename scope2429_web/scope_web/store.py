"""
Where the uploaded logs live.

    <data>/logs/<id>/<name>.wpilog       the log (id = first 16 hex of its SHA-256, so uploading the same file twice is one entry)
    <data>/logs/<id>/console_*.log       the robot's console file, if uploaded (Scope2429 finds it next to the log)
    <data>/logs/<id>/robots.json         where the other robots were, found in the match video on a laptop, if uploaded
    <data>/logs/<id>/hoot/*.hoot         the CTRE device logs (one per CAN bus), if uploaded
    <data>/reports/<id>.html             the detailed match report, kept so the archive opens it without reading the log again
    <data>/reports/<id>.png              its one-page picture (the summary people open first, made for Slack)
    <data>/meta/<id>.json                what the site knows about it: title, match, YouTube link, MP4 state
    <data>/videos/<id>.mp4               a rendered video
    <data>/tmp/                          uploads in progress
    <data>/robots_jobs/                  requests to the robot finder and its answers (finder.py), and its models

Nothing here trusts a client-supplied name or path: the id is a hash, file names are reduced to a safe set of characters, and every
path is checked to stay inside the data directory.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

LOG_MAGIC = b"WPILOG"
_SAFE = re.compile(r"[^A-Za-z0-9._-]")
_ID = re.compile(r"^[0-9a-f]{16}$")
EDITABLE = {"title": str, "youtube_url": str, "offset": float, "red_left": bool, "battery": str}
BATTERY_ID = re.compile(r"^[A-Za-z0-9 ._-]{0,24}$")         # e.g. 2026-C; empty = not recorded
TIERS = ("practice", "important")


def battery_of(meta: dict) -> str:
    """The battery of a match: the one picked on the site, else the one the driver picked on the robot's dashboard (read from the console
    log's 'BATTERY: <id>' line and kept as battery_auto), else '' (not recorded, never guessed)."""
    return meta.get("battery") or meta.get("battery_auto") or ""


def tier_of(meta: dict) -> str:
    """'important' (real matches, kept shop practices: only admins may change or delete) or 'practice' (anyone may).  A log from before
    tiers existed has no field and is important, so nothing already in the archive becomes deletable by accident."""
    return meta.get("tier") if meta.get("tier") in TIERS else "important"


_STAMP = re.compile(r"(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})")


def log_time(meta: dict) -> str:
    """When the log was written, as 'YYYY-MM-DD HH:MM:SS': from the file name the robot gave it (WPILIB_20261011_204810_...), else the
    day it was uploaded.  Sorting on this string sorts by time."""
    if meta.get("log_utc"):
        return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(meta["log_utc"]))
    m = _STAMP.search(meta.get("filename") or "")
    if m:
        return "{}-{}-{} {}:{}:{}".format(*m.groups())
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(meta.get("uploaded_at", 0)))


class UploadError(ValueError):
    pass


class StorageFull(RuntimeError):
    """The data disk is nearly full: nothing more is taken until an admin makes room (the site answers 507)."""


MAX_HOOTS = 4            # .hoot files one match may hold (a robot has one per CAN bus: one or two)
MAX_ROBOTS_BYTES = 4 * 1024 * 1024       # a robot positions file is about 150 KB
MAX_CONSOLES = 4         # console logs one match may hold


def safe_name(name: str, suffix: str) -> str:
    stem = _SAFE.sub("_", Path(name or "").name)[:120].strip("._") or "log"
    return stem if stem.lower().endswith(suffix) else stem + suffix


class LogStore:
    def __init__(self, data_dir, max_bytes: int = 250 * 1024 * 1024, max_console_bytes: int = 20 * 1024 * 1024,
                 min_free_bytes: int = 0) -> None:
        self.root = Path(data_dir).resolve()
        self.max_bytes = max_bytes
        self.max_console_bytes = min(max_console_bytes, max_bytes)      # a console log is text: far smaller than a robot log
        self.min_free_bytes = min_free_bytes                            # 0 = never refuse for space
        for sub in ("logs", "meta", "videos", "reports", "tmp", "robots_jobs"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ paths
    def valid_id(self, log_id: str) -> bool:
        return bool(_ID.match(log_id or ""))

    def _dir(self, log_id: str) -> Path:
        if not self.valid_id(log_id):
            raise KeyError(log_id)
        return self.root / "logs" / log_id

    def log_path(self, log_id: str) -> Path:
        d = self._dir(log_id)
        found = sorted(d.glob("*.wpilog")) if d.is_dir() else []
        if not found:
            raise KeyError(log_id)
        return found[0]

    def video_path(self, log_id: str) -> Path:
        self._dir(log_id)
        return self.root / "videos" / f"{log_id}.mp4"

    def clip_path(self, log_id: str) -> Path:
        """The match clip an admin uploaded (Scope2429's cut from the day stream), used in place of a YouTube video."""
        return self._dir(log_id) / "clip.mp4"

    def robots_path(self, log_id: str) -> Path:
        """The other robots' positions (Scope2429's field_robots.py), shown on the replay's field."""
        return self._dir(log_id) / "robots.json"

    def report_path(self, log_id: str) -> Path:
        self._dir(log_id)
        return self.root / "reports" / f"{log_id}.html"

    def report_png_path(self, log_id: str) -> Path:
        self._dir(log_id)
        return self.root / "reports" / f"{log_id}.png"

    def hoot_dir(self, log_id: str) -> Path:
        return self._dir(log_id) / "hoot"

    def hoot_paths(self, log_id: str) -> list:
        d = self.hoot_dir(log_id)
        return sorted(d.glob("*.hoot")) if d.is_dir() else []

    def console_paths(self, log_id: str) -> list:
        d = self._dir(log_id)
        return sorted(d.glob("console_*.log")) if d.is_dir() else []

    def missing_files(self, log_id: str) -> list:
        """Which of the three files of a boot (the .wpilog is always here once the log exists) are not yet: ".hoot" and/or "console .log"."""
        out = []
        if not self.hoot_paths(log_id):
            out.append(".hoot")
        if not self.console_paths(log_id):
            out.append("console .log")
        return out

    # ------------------------------------------------------------------ saving an upload
    def check_space(self, where=None) -> None:
        """Raise StorageFull when the disk holding `where` (default: the data folder) has less than the set amount free.  The site
        is open to anyone, so without this a visitor could fill the disk and stop every other team site that shares it."""
        if self.min_free_bytes <= 0:
            return
        p = Path(where) if where else self.root
        while not p.exists() and p != p.parent:                 # a folder that is made on first use: ask about the one above it
            p = p.parent
        free = shutil.disk_usage(p).free
        if free < self.min_free_bytes:
            raise StorageFull(f"the server is low on disk space ({free / 1e9:.1f} GB free, {self.min_free_bytes / 1e9:.1f} GB is kept free): "
                              "nothing more can be added until an admin removes old logs or videos")

    def save_log(self, fileobj, filename: str):
        """Stream an uploaded .wpilog to disk.  Returns (id, created).  Raises UploadError."""
        self.check_space()
        tmp =self.root / "tmp" / f"{uuid.uuid4().hex}.part"
        h, size, head = hashlib.sha256(), 0, b""
        try:
            with open(tmp, "wb") as out:
                while True:
                    chunk = fileobj.read(1024 * 1024)
                    if not chunk:
                        break
                    if len(head) < len(LOG_MAGIC):
                        head = (head + chunk)[:len(LOG_MAGIC)]
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise UploadError(f"file is larger than the {self.max_bytes // (1024 * 1024)} MB limit")
                    h.update(chunk)
                    out.write(chunk)
            if head != LOG_MAGIC:
                raise UploadError("that is not a .wpilog file (it does not start with WPILOG)")
            log_id = h.hexdigest()[:16]
            with self._lock:
                d = self.root / "logs" / log_id
                if d.is_dir() and any(d.glob("*.wpilog")):
                    return log_id, False
                d.mkdir(parents=True, exist_ok=True)
                shutil.move(str(tmp), str(d / safe_name(filename, ".wpilog")))
            return log_id, True
        finally:
            tmp.unlink(missing_ok=True)

    def save_console(self, log_id: str, fileobj, filename: str) -> str:
        """The robot's console_<boot>.log for this log.  It must be named console_*.log for Scope2429 to find it."""
        d = self._dir(log_id)
        if not d.is_dir():
            raise KeyError(log_id)
        name = safe_name(filename, ".log")
        if not name.startswith("console_"):
            name = "console_" + name
        if not (d / name).exists() and len(self.console_paths(log_id)) >= MAX_CONSOLES:
            raise UploadError(f"this match already has {MAX_CONSOLES} console logs: remove them before adding another")
        self.check_space()
        tmp = self.root / "tmp" / f"{uuid.uuid4().hex}.part"
        size = 0
        try:
            with open(tmp, "wb") as out:                           # streamed: never the whole file in memory
                while True:
                    chunk = fileobj.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > self.max_console_bytes:
                        raise UploadError(f"console file is larger than the {self.max_console_bytes // (1024 * 1024)} MB limit")
                    out.write(chunk)
            shutil.move(str(tmp), str(d / name))
        finally:
            tmp.unlink(missing_ok=True)
        return name

    def save_hoot(self, log_id: str, fileobj, filename: str) -> str:
        """A CTRE .hoot for this log (one per CAN bus; a robot with two buses has two)."""
        d = self._dir(log_id)
        if not d.is_dir():
            raise KeyError(log_id)
        name = safe_name(filename, ".hoot")
        if not (d / "hoot" / name).exists() and len(self.hoot_paths(log_id)) >= MAX_HOOTS:
            raise UploadError(f"this match already has {MAX_HOOTS} hoot files: remove them before adding another")
        self.check_space()
        tmp =self.root / "tmp" / f"{uuid.uuid4().hex}.part"
        size = 0
        try:
            with open(tmp, "wb") as out:
                while True:
                    chunk = fileobj.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise UploadError(f"file is larger than the {self.max_bytes // (1024 * 1024)} MB limit")
                    out.write(chunk)
            if size == 0:
                raise UploadError("that .hoot file is empty")
            (d / "hoot").mkdir(exist_ok=True)
            shutil.move(str(tmp), str(d / "hoot" / name))
        finally:
            tmp.unlink(missing_ok=True)
        return name

    def save_clip(self, log_id: str, fileobj) -> int:
        """Stream an uploaded MP4 to <log>/clip.mp4.  Returns its size.  Raises UploadError."""
        d = self._dir(log_id)
        if not d.is_dir():
            raise KeyError(log_id)
        self.check_space()
        tmp = self.root / "tmp" / f"{uuid.uuid4().hex}.part"
        size, head = 0, b""
        try:
            with open(tmp, "wb") as out:
                while True:
                    chunk = fileobj.read(1024 * 1024)
                    if not chunk:
                        break
                    if len(head) < 12:
                        head = (head + chunk)[:12]
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise UploadError(f"file is larger than the {self.max_bytes // (1024 * 1024)} MB limit")
                    out.write(chunk)
            if head[4:8] != b"ftyp":
                raise UploadError("that is not an MP4 video")
            shutil.move(str(tmp), str(self.clip_path(log_id)))
        finally:
            tmp.unlink(missing_ok=True)
        return size

    def save_robots(self, log_id: str, fileobj, parse) -> dict:
        """Keep an uploaded robot positions file once `parse` (field_robots.parse) accepts it and it was made from this very log.  Returns
        what it holds.  Raises UploadError."""
        if not self._dir(log_id).is_dir():
            raise KeyError(log_id)
        self.check_space()
        data = fileobj.read(MAX_ROBOTS_BYTES + 1)
        if len(data) > MAX_ROBOTS_BYTES:
            raise UploadError(f"file is larger than the {MAX_ROBOTS_BYTES // (1024 * 1024)} MB limit")
        try:
            found = parse(data)
        except ValueError as e:
            raise UploadError(str(e))
        if found["log"] != log_id:                                 # the log's hash is both the match's id here and what the file names
            raise UploadError("these robot positions were made from another robot log, not this match's")
        tmp = self.root / "tmp" / f"{uuid.uuid4().hex}.part"
        try:
            tmp.write_bytes(data)
            shutil.move(str(tmp), str(self.robots_path(log_id)))
        finally:
            tmp.unlink(missing_ok=True)
        return found

    def delete_robots(self, log_id: str) -> None:
        self.robots_path(log_id).unlink(missing_ok=True)

    def delete_clip(self, log_id: str) -> None:
        self.clip_path(log_id).unlink(missing_ok=True)

    def delete_hoots(self, log_id: str) -> list:
        """Remove the uploaded hoot files; returns what was removed (the caller drops what was derived from them)."""
        gone = self.hoot_paths(log_id)
        shutil.rmtree(self.hoot_dir(log_id), ignore_errors=True)
        return gone

    def delete_console(self, log_id: str) -> int:
        gone = self.console_paths(log_id)
        for p in gone:
            p.unlink(missing_ok=True)
        return len(gone)

    def delete_report(self, log_id: str) -> None:
        self.report_path(log_id).unlink(missing_ok=True)
        self.report_png_path(log_id).unlink(missing_ok=True)

    def delete_video(self, log_id: str) -> None:
        self.video_path(log_id).unlink(missing_ok=True)

    # ------------------------------------------------------------------ metadata
    def _meta_path(self, log_id: str) -> Path:
        if not self.valid_id(log_id):
            raise KeyError(log_id)
        return self.root / "meta" / f"{log_id}.json"

    def get(self, log_id: str) -> dict:
        p = self._meta_path(log_id)
        if not p.exists():
            raise KeyError(log_id)
        return json.loads(p.read_text(encoding="utf-8"))

    def put(self, log_id: str, meta: dict) -> dict:
        p = self._meta_path(log_id)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        tmp.replace(p)                                       # atomic: a reader never sees half a file
        return meta

    def update(self, log_id: str, fields: dict) -> dict:
        """Change only the fields a person may edit; anything else in `fields` is ignored."""
        with self._lock:
            meta = self.get(log_id)
            for key, typ in EDITABLE.items():
                if key in fields and fields[key] is not None:
                    value = fields[key]
                    meta[key] = bool(value) if typ is bool else typ(value)
            if meta.get("youtube_url") and not re.match(r"^https://(www\.)?(youtube\.com|youtu\.be)/", meta["youtube_url"]):
                raise UploadError("the video link must be a https://youtube.com or https://youtu.be address")
            if "battery" in meta:
                meta["battery"] = meta["battery"].strip()
                if not BATTERY_ID.match(meta["battery"]):
                    raise UploadError("a battery id is up to 24 letters, digits, spaces, dots, dashes or underscores (e.g. 2026-C)")
            return self.put(log_id, meta)

    def patch_internal(self, log_id: str, **fields) -> dict:
        """For the server itself (MP4 state); unlike update() it may set any key."""
        with self._lock:
            meta = self.get(log_id)
            meta.update(fields)
            return self.put(log_id, meta)

    def list(self) -> list:
        out = []
        for p in (self.root / "meta").glob("*.json"):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        for m in out:
            m["log_time"] = log_time(m)
        return sorted(out, key=lambda m: (m["log_time"], m.get("uploaded_at", 0)), reverse=True)     # newest log first

    def delete(self, log_id: str) -> None:
        d = self._dir(log_id)
        shutil.rmtree(d, ignore_errors=True)
        self._meta_path(log_id).unlink(missing_ok=True)
        self.video_path(log_id).unlink(missing_ok=True)
        self.report_path(log_id).unlink(missing_ok=True)
        self.report_png_path(log_id).unlink(missing_ok=True)

    # ------------------------------------------------------------------ the admin's backup
    def backup_files(self, what: str = "meta"):
        """(name in the zip, path) for a backup, named as in the data folder so that unpacking it there rebuilds the archive.
          meta   what the site knows about every match (meta/<id>.json): small
          logs   and the files people uploaded: the robot logs, hoot and console files, match clips.  Reports and MP4s are made
                 again from these
          all    and the reports and rendered MP4s
        Never the session key, the downloaded tools or the YouTube cache (data/home)."""
        root = self.root
        metas = sorted((root / "meta").glob("*.json"))
        for p in metas:
            yield f"meta/{p.name}", p
        if what in ("logs", "all"):
            for d in sorted(x for x in (root / "logs").iterdir() if x.is_dir() and self.valid_id(x.name)):
                for p in sorted(x for x in d.rglob("*") if x.is_file()):
                    yield f"logs/{p.relative_to(root / 'logs').as_posix()}", p
        if what == "all":
            for sub, kinds in (("reports", (".html", ".png")), ("videos", (".mp4",))):
                for p in sorted(x for x in (root / sub).iterdir() if x.is_file() and x.suffix in kinds):
                    yield f"{sub}/{p.name}", p

    @staticmethod
    def now() -> float:
        return time.time()

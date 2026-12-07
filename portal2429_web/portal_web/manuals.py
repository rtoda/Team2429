"""The team's manual shelf: tool and gear manuals (PDFs, photos, tutorial videos) that members add by drag and drop, each with a short note.

Everything lives in one folder, so it can be backed up by copying it (or with the mentors' Export button) and rebuilt by unpacking
the export into the same place:

    <root>/files/<id>/<the file>        what was uploaded (the name is made safe; the name people see is in the .json)
    <root>/meta/<id>.json               its note, who added it, when, size and checksum
    <root>/tmp/                         uploads still arriving, and exports being made

Only a few kinds of file are taken, each checked by its first bytes, and each is sent back with the type its extension says (never what the
uploader claimed): this is a shelf for the team's own people, but a file that runs script in the page must never be served from here.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import unquote

# extension -> (type it is sent as, may the browser show it in the page instead of saving it, what the list calls it)
TYPES = {
    "pdf": ("application/pdf", True, "PDF"),
    "mp4": ("video/mp4", True, "Video"), "m4v": ("video/mp4", True, "Video"), "mov": ("video/quicktime", True, "Video"),
    "webm": ("video/webm", True, "Video"),
    "png": ("image/png", True, "Image"), "jpg": ("image/jpeg", True, "Image"), "jpeg": ("image/jpeg", True, "Image"),
    "gif": ("image/gif", True, "Image"), "webp": ("image/webp", True, "Image"),
    "txt": ("text/plain; charset=utf-8", True, "Text"),
    "doc": ("application/msword", False, "Document"), "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", False, "Document"),
    "xls": ("application/vnd.ms-excel", False, "Spreadsheet"), "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", False, "Spreadsheet"),
    "ppt": ("application/vnd.ms-powerpoint", False, "Slides"), "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", False, "Slides"),
    "csv": ("text/csv; charset=utf-8", False, "Spreadsheet"), "md": ("text/markdown; charset=utf-8", False, "Text"),
    "zip": ("application/zip", False, "Zip"),
}
_OLE, _ZIP = b"\xd0\xcf\x11\xe0", b"PK"
SIGNATURES = {"pdf": (b"%PDF",), "png": (b"\x89PNG",), "jpg": (b"\xff\xd8\xff",), "jpeg": (b"\xff\xd8\xff",), "gif": (b"GIF8",),
              "webm": (b"\x1aE\xdf\xa3",), "zip": (_ZIP,), "docx": (_ZIP,), "xlsx": (_ZIP,), "pptx": (_ZIP,),
              "doc": (_OLE,), "xls": (_OLE,), "ppt": (_OLE,)}
ID_RE = re.compile(r"^[0-9a-f]{12}$")
NOTE_MAX = 300


class Duplicate(Exception):
    def __init__(self, existing: dict) -> None:
        super().__init__("already on the shelf")
        self.existing = existing


class StorageFull(Exception):
    pass


def clean_name(raw: str) -> str:
    """The file name people will see: no folders, no control characters, at most 120 characters."""
    name = unquote(raw or "").replace("\\", "/").split("/")[-1]
    return re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")[:120]


def clean_note(raw: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", unquote(raw or ""))).strip()[:NOTE_MAX]


def ext_of(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def signature_ok(ext: str, head: bytes) -> bool:
    """A cheap check that a file is what its extension says (a renamed .exe or .html is not a .pdf)."""
    if ext in ("mp4", "m4v"):
        return head[4:8] == b"ftyp"
    want = SIGNATURES.get(ext)
    return True if want is None else any(head.startswith(w) for w in want)


def stored_name(name: str) -> str:
    """The name on disk: plain letters, digits and . _ - only, keeping the extension."""
    stem, ext = (name.rsplit(".", 1) + [""])[:2] if "." in name else (name, "")
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or "manual"
    return f"{stem[:80]}.{ext.lower()}" if ext else stem[:80]


EXPORT_README = """Team2429 manuals: an export made {when}

files/<id>/<name>   every manual, as uploaded
meta/<id>.json      its note, who added it, when, its name as people see it, size and checksum
index.json          all the .json files in one list, to read

To rebuild the site's shelf: unpack this zip into the manuals folder of the portal's data folder (the folder that holds files/ and meta/;
on the server it is MANUALS_PATH, mounted as /data in the container, then manuals/), so that files/ and meta/ land next to each other.
Nothing needs restarting: the page reads the folder each time. Keep the zip somewhere other than the server.
"""


class Manuals:
    """A shelf of files with notes.  The manuals use it with TYPES; the Sim Playground (sims.py) with its own types, in its own folder."""

    def __init__(self, root, max_bytes: int = 100 * 1024 * 1024, min_free: int = 1_000_000_000, types: dict | None = None) -> None:
        self.root, self.max_bytes, self.min_free = Path(root), max_bytes, min_free
        self.types = types or TYPES
        self._lock = threading.Lock()

    # ---- paths
    @property
    def files(self) -> Path:
        return self.root / "files"

    @property
    def meta_dir(self) -> Path:
        return self.root / "meta"

    @property
    def tmp(self) -> Path:
        return self.root / "tmp"

    def new_tmp(self, suffix: str = ".part") -> Path:
        self.tmp.mkdir(parents=True, exist_ok=True)
        return self.tmp / f"{secrets.token_hex(8)}{suffix}"

    def check_space(self, need: int = 0) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(self.root).free
        if self.min_free and free - need < self.min_free:
            raise StorageFull("the server is nearly out of disk space: ask a mentor")

    # ---- reading
    def all(self) -> list[dict]:
        out = []
        for p in self.meta_dir.glob("*.json") if self.meta_dir.is_dir() else []:
            try:
                m = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if ID_RE.match(str(m.get("id", ""))) and m.get("file"):
                out.append(m)
        return sorted(out, key=lambda m: m.get("at", 0), reverse=True)

    def get(self, mid: str) -> dict | None:
        if not ID_RE.match(mid or ""):
            return None
        try:
            m = json.loads((self.meta_dir / f"{mid}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return m if m.get("id") == mid and (self.files / mid / m.get("file", "?")).is_file() else None

    def path(self, m: dict) -> Path:
        return self.files / m["id"] / m["file"]

    # ---- writing
    def _write_meta(self, m: dict) -> None:
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        p = self.meta_dir / f"{m['id']}.json"
        t = p.with_suffix(".tmp")
        t.write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(t, p)

    def add(self, tmp: Path, name: str, note: str, who: str, size: int, sha: str, extra: dict | None = None,
            allow_duplicate: bool = False) -> dict:
        """Take a finished upload (a file in tmp/) onto the shelf.  The same bytes twice raise Duplicate, unless allow_duplicate (the Sim
        Playground keeps both and shows them as copies, for a mentor to tidy).  extra: more details to keep."""
        with self._lock:
            for m in self.all() if not allow_duplicate else []:
                if m.get("sha256") == sha:
                    raise Duplicate(m)
            mid = secrets.token_hex(6)
            fname = stored_name(name)
            d = self.files / mid
            d.mkdir(parents=True, exist_ok=True)
            os.replace(tmp, d / fname)
            m = {"id": mid, "name": name, "file": fname, "note": note, "by": who, "at": time.time(), "size": size, "sha256": sha,
                 "kind": self.types[ext_of(name)][2], **(extra or {})}
            self._write_meta(m)
            return m

    def set_note(self, mid: str, note: str) -> dict | None:
        with self._lock:
            m = self.get(mid)
            if m:
                m["note"] = note
                self._write_meta(m)
            return m

    def delete(self, mid: str) -> bool:
        with self._lock:
            m = self.get(mid)
            if not m:
                return False
            (self.meta_dir / f"{mid}.json").unlink(missing_ok=True)
            shutil.rmtree(self.files / mid, ignore_errors=True)
            return True

    def export_zip(self, readme: str = EXPORT_README) -> Path:
        """Every manual and its details in one zip (in tmp/: the caller deletes it once sent).  Stored, not compressed: PDFs and videos
        are compressed already."""
        dest = self.new_tmp(".zip")
        items = self.all()
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            z.writestr("README.txt", readme.format(when=time.strftime("%Y-%m-%d %H:%M")))
            z.writestr("index.json", json.dumps(items, indent=1, ensure_ascii=False))
            for m in items:
                p = self.path(m)
                if p.is_file():
                    z.write(p, f"files/{m['id']}/{m['file']}")
                    z.write(self.meta_dir / f"{m['id']}.json", f"meta/{m['id']}.json")
        return dest

    def sweep_tmp(self, older_than: float = 86400.0) -> None:
        """Forget uploads that never finished (a phone that lost its signal) and exports nobody collected."""
        for p in self.tmp.glob("*") if self.tmp.is_dir() else []:
            try:
                if time.time() - p.stat().st_mtime > older_than:
                    p.unlink()
            except OSError:
                pass

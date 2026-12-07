"""A zip that is sent while it is being made, for the admin's backup download.

A backup can be many gigabytes (every robot log, every rendered video), so it is never built in memory or as a second copy on
disk: each file is read a piece at a time and the zip's bytes go straight to the browser.

    StreamingResponse(stream_zip(entries), media_type="application/zip")

`entries` yields (name in the zip, content): content is bytes or text (written as given), a Path (the file is read from disk; one
that has gone by the time its turn comes is left out), or any other iterable of byte chunks (another site's backup arriving over
the network: written as it comes, its size unknown until the end).

Also here: key_ok, for the portal's one-click backup of every site (a server-to-server call with BACKUP_KEY), and source_files, the
app's own code for a backup that is meant for rebuilding or changing the site.

The same file is copied into gear_web/, scout_web/, scope_web/ and portal_web/ (each app is its own Docker build); keep the copies
the same.
"""
from __future__ import annotations

import hmac
import time
import zipfile
from pathlib import Path

# already compressed: storing them as they are costs no CPU and loses nothing
STORED = {".mp4", ".mkv", ".webm", ".hoot", ".jpg", ".jpeg", ".png", ".pdf", ".zip", ".gz"}
CHUNK = 1024 * 1024


class _Sink:
    """What zipfile writes into: it only collects the bytes, which stream_zip hands on.  It cannot seek, so zipfile writes each
    file's size after its data (a zip every unzip program reads)."""

    def __init__(self) -> None:
        self.parts: list[bytes] = []

    def write(self, data) -> int:
        self.parts.append(bytes(data))
        return len(data)

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        out = b"".join(self.parts)
        self.parts.clear()
        return out


def stream_zip(entries):
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for name, content in entries:
            if isinstance(content, (bytes, str)):
                info = zipfile.ZipInfo(name, date_time=time.localtime()[:6])
                z.writestr(info, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
            elif not isinstance(content, Path):                    # chunks arriving from elsewhere: the size is known only at the end
                info = zipfile.ZipInfo(name, date_time=time.localtime()[:6])
                info.compress_type = zipfile.ZIP_STORED if Path(name).suffix.lower() in STORED else zipfile.ZIP_DEFLATED
                with z.open(info, "w", force_zip64=True) as out:
                    for chunk in content:
                        out.write(chunk)
                        if sink.parts:
                            yield sink.take()
            else:
                path = Path(content)
                try:
                    info = zipfile.ZipInfo.from_file(path, name)
                    src = open(path, "rb")
                except OSError:                                    # deleted since the list was made
                    continue
                info.compress_type = zipfile.ZIP_STORED if path.suffix.lower() in STORED else zipfile.ZIP_DEFLATED
                with src, z.open(info, "w", force_zip64=info.file_size >= 2 ** 31) as out:
                    while True:
                        chunk = src.read(CHUNK)
                        if not chunk:
                            break
                        out.write(chunk)
                        if sink.parts:
                            yield sink.take()
            if sink.parts:
                yield sink.take()
    yield sink.take()                                              # the zip's table of contents, written on close


def key_ok(headers, key: str) -> bool:
    """True for the portal's one-click backup: the X-Backup-Key header holds BACKUP_KEY (at least 24 characters, compared in constant
    time).  Only over the server's private network: a request that came through the Cloudflare Tunnel carries Cf-Connecting-IP and
    is refused, so the key is no use to anyone on the internet even if it leaked."""
    given = headers.get("x-backup-key", "")
    return (len(key) >= 24 and bool(given) and "cf-connecting-ip" not in headers
            and hmac.compare_digest(given.encode(), key.encode()))


# the app's own code and documents; never .env (or any dot-file but .env.example), data, caches, virtual environments or big media
SOURCE_KINDS = {".py", ".js", ".css", ".html", ".json", ".md", ".txt", ".yml", ".yaml", ".svg", ".png", ".pdf", ".toml", ".cfg", ".ini"}
SOURCE_SKIP = {"data", "tmp", "__pycache__", ".pytest_cache", ".venv", "venv", "vendors", "build", "voices", "work", "node_modules"}


def source_files(root: Path, prefix: str = "source/"):
    """(name in the zip, path) for every source file under root (the app's folder), for entries."""
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root)
        if not f.is_file() or any(p in SOURCE_SKIP for p in rel.parts[:-1]):
            continue
        if f.name in (".env.example", "Dockerfile") or (f.suffix.lower() in SOURCE_KINDS and not f.name.startswith(".")):
            yield prefix + rel.as_posix(), f

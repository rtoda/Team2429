"""
The bridge to Scope2429: this module imports the desktop app's own log reader and dashboard renderer (../scope2429/helpers, a copy of FRC2429_2026's gui/scope2429), so the
website draws exactly what the desktop app draws.  Nothing from Tk is imported.

Building a dashboard renderer for a log takes a few seconds (it decodes the whole log), drawing a frame afterwards takes well under a
second, so renderers are kept in a small least-recently-used cache.  One renderer is not safe to use from two threads at once, so each
cache entry has a lock.
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path
from zoneinfo import ZoneInfo


def scope_dir() -> Path:
    """The folder holding scope2429.py (and its helpers/): SCOPE2429_DIR, else the sibling scope2429/ (tools/sync_scope2429.py)."""
    env = os.environ.get("SCOPE2429_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[2] / "scope2429"


for _p in (scope_dir() / "helpers", scope_dir()):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import cv2  # noqa: E402
import core  # noqa: E402  (Scope2429's log reader / renderer)
import dash  # noqa: E402
import arrows as arrows_mod  # noqa: E402  (the lit hub arrows: the start of a match in its video)
import console_file as console_mod  # noqa: E402  (the robot's console log)
import field_robots as robots_mod  # noqa: E402  (the other robots' positions on the field)
import hoot as hoot_mod  # noqa: E402  (CTRE hoot conversion and clock alignment)
import webcast as webcast_mod  # noqa: E402  (match video: the sound + match-clock sync)
import report as report_mod  # noqa: E402
import report_image as report_image_mod  # noqa: E402  (the one-page picture of a report, made for Slack)
import battery as battery_mod  # noqa: E402  (battery numbers of a match)
import battery_report as battery_report_mod  # noqa: E402  (the batteries compared across matches)

HOOT_TIMEOUT_S = 600                                   # set from the settings by the app (HOOT_TIMEOUT_S); 0 = no limit
_owlet_run = hoot_mod._run


def _owlet_run_limited(args, **kw):
    """hoot.py's way of starting owlet, with a time limit.  The desktop app runs owlet on the team's own files; here the file comes
    from anyone, and a hoot that makes owlet hang would stop the one-at-a-time pipeline for every match after it."""
    import subprocess
    kw.setdefault("timeout", HOOT_TIMEOUT_S or None)
    try:
        return _owlet_run(args, **kw)
    except subprocess.TimeoutExpired:
        if "-f" in args and len(args) > 2:                 # a conversion: its half-written output must not be taken for a finished one
            Path(args[2]).unlink(missing_ok=True)
        name = Path(args[1]).name if len(args) > 1 else "the file"
        raise hoot_mod.HootError(f"owlet (CTRE's hoot converter) took longer than {HOOT_TIMEOUT_S} s on {name} and was stopped")


hoot_mod._run = _owlet_run_limited

DRIVE, QUEST = core.DEFAULT_DRIVE, core.DEFAULT_QUEST
T_PAD = 5.0                                            # seconds shown before time zero and after the end, as in the desktop app


TEAM_TZ = "America/Los_Angeles"                       # where the team is: times on the site are shown here


def local_time(epoch: float | None, seconds: bool = False) -> str:
    """'2026-10-11 13:48 PDT' for a UTC epoch.  UTC (labelled) if the time zone database is missing."""
    if epoch is None:
        return ""
    try:
        t = time.strftime("%Y-%m-%d %H:%M:%S" if seconds else "%Y-%m-%d %H:%M", time.gmtime(epoch))
        from datetime import datetime, timezone
        d = datetime.fromtimestamp(epoch, timezone.utc).astimezone(ZoneInfo(TEAM_TZ))
        return d.strftime("%Y-%m-%d %H:%M:%S %Z" if seconds else "%Y-%m-%d %H:%M %Z")
    except Exception:  # noqa - no tzdata: say it is UTC rather than guess
        return t + " UTC"


def stamp_epoch(path) -> float | None:
    """UTC seconds from a WPILIB_YYYYMMDD_HHMMSS_... file name (the roboRIO / SystemCore clock when the file was created), else None."""
    m = re.search(r"(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})", Path(path).name)
    if not m:
        return None
    import calendar
    try:
        return float(calendar.timegm(tuple(int(g) for g in m.groups()) + (0, 0, 0)))
    except (ValueError, OverflowError):
        return None


def console_epoch0(data: bytes) -> float | None:
    """UTC seconds at robot time zero according to a console log's own wall-clock stamps (None if it has none)."""
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".log", delete=False) as t:
        t.write(data)
    try:
        return console_mod.epoch0(console_mod.parse(t.name))
    finally:
        os.unlink(t.name)


def describe(ml, epoch0: float | None, stamp: float | None = None) -> dict:
    """What kind of log this is and how to say so.  A log with no FMS match number is a practice drive (the shop, or a field with no FMS):
    kind 'qual' / 'playoff' / 'practice-match' / 'drive'; match_info is the part after the event ('Qualification 13')."""
    n, mt = ml.match_number, ml.match_type
    if mt == 2 and n:
        kind, info = "qual", f"Qualification {n}"
    elif mt == 3 and n:
        kind, info = "playoff", f"Playoff match {n}" if n <= 13 else f"Finals match {n - 13}"
    elif mt == 1 and n:
        kind, info = "practice-match", f"Practice match {n}"
    else:
        kind, info = "drive", "Practice drive"
    if kind != "drive" and ml.replay and ml.replay > 1:
        info += f" (replay {ml.replay})"
    # The log's clock counts from the robot's BOOT, so epoch0 + t_ref is when the match / first enable happened, but epoch0 itself is the
    # same for every log of one boot.  The time to list a log under is when its file was created (the file name), else the match time.
    when = epoch0 + ml.t_ref if epoch0 is not None else None
    if when is not None and not 1.7e9 < when < time.time() + 86400:
        when = None                                      # a robot whose clock was never set
    log_utc = stamp if stamp is not None else when
    year = time.gmtime(log_utc).tm_year if log_utc is not None else None
    code = ml.event_code
    event = (f"{core.event_title(code)} {year}" if year else core.event_title(code)) if code else ""
    return {"kind": kind, "match_info": info, "event_label": event,
            "match_full": f"{event} · {info}" if event else info,
            "boot_utc": epoch0, "log_utc": log_utc, "when_utc": when, "log_local": local_time(log_utc), "when_local": local_time(when),
            "log_len": round(float(ml.t_last - ml.t_first), 1)}


def default_title(ml, path, log_utc=None) -> str:
    if ml.match_type and ml.match_number:
        return f"2429 · {core.event_title(ml.event_code)} {ml.match_label} · {ml.alliance_text}"
    when = local_time(log_utc)
    return f"2429 · Practice drive · {when}" if when else Path(path).stem


def log_date(path) -> str:
    """YYYY-MM-DD from a WPILIB_YYYYMMDD_HHMMSS_... file name (UTC), else ''."""
    m = re.search(r"(\d{4})(\d{2})(\d{2})_\d{6}", Path(path).name)
    return f"{m[1]}-{m[2]}-{m[3]}" if m else ""


def load_field(config_path: str = ""):
    return core.load_field(config_path or str(core.BUNDLED_FIELDS / "Field2d_2026_WPILib" / "config.json"))


def cached_video(url: str):
    """The server's downloaded copy of a YouTube video (H.264: see core.ensure_decodable), or None when it has not been downloaded."""
    vid = core.youtube_id(url or "")
    if not vid:
        return None
    for f in sorted(core.CACHE_DIR.glob(f"{vid}.*")):
        if f.suffix in (".mp4", ".mkv", ".webm") and ".tmp." not in f.name and f.stat().st_size > 100_000:
            return f
    return None


def report_flux(meta: dict, ml):
    """The fuel counter the last MP4 render with the match video read (Scope2429 caches it on disk, keyed by the video, offset and
    layout the render used, which jobs.RenderQueue keeps in meta["mp4"]), or None: never reads the video itself."""
    mp4 = meta.get("mp4") or {}
    video, offset = mp4.get("flux_video"), mp4.get("flux_offset")
    if not video and mp4.get("with_video"):          # rendered before the render kept them: the downloaded YouTube copy, the page's offset
        video, offset = cached_video(meta.get("youtube_url") or ""), meta.get("offset")
    if mp4.get("status") != "ready" or not video or not os.path.exists(video):
        return None
    try:
        return core.cached_flux(ml, str(video), float(offset or 0.0), bool(meta.get("red_left", True)))
    except Exception:  # noqa - the report is still built, without the counter
        return None


def summarize(path) -> dict:
    """What the list page shows for a log.  Reads the whole log once."""
    import webcast                                       # (Scope2429's helper: the UTC time of log time zero, from the log's own clock)
    ml = core.load_match_log(str(path), [DRIVE, QUEST])
    color, station = ml.alliance
    epoch0 = webcast.log_epoch0(str(path))
    info = describe(ml, epoch0, stamp_epoch(path))
    return {
        **info,
        "title": default_title(ml, path, info["log_utc"]),
        "match_label": ml.match_label if ml.match_type and ml.match_number else "",
        "event": core.event_title(ml.event_code) if ml.event_code else "",
        "alliance": f"{color} {station}" if station else str(color),
        "color": color,
        "has_match": bool(ml.has_match),
        "match_len": round(float(ml.match_len), 1),
        "t_min": -T_PAD,
        "t_max": round(float(ml.match_len) + T_PAD, 1),
        "log_date": log_date(path),
    }


def tba_lookup(ml, api_key: str = "") -> dict:
    """The match's videos on The Blue Alliance: {"key": "2026cael_qm20", "videos": [youtube urls], "teams": {...}}.
    key is "" for a log that is not a qualification / playoff match (practice matches are not on TBA)."""
    key = core.tba_match_key(core.event_tba_key(ml.event_code), ml) or ""
    if not key:
        return {"key": "", "videos": [], "teams": {}}
    urls, info = core.tba_find_video(key, api_key)
    return {"key": key, "videos": urls, "teams": info}


def convert_hoots(hoot_paths, robot_log, bin_dir=None):
    """Convert uploaded .hoot files with owlet and line them up with the robot log.
    Returns (converted wpilog paths, the HootLog, warnings).  Raises hoot.HootError / RuntimeError with a reason."""
    from . import owlet
    try:
        owlet.ensure_owlets(bin_dir or core.APP_DIR / "bin")
    except Exception:  # noqa - offline: an owlet installed earlier still works; convert_hoot says when there is none
        pass
    conv = [hoot_mod.convert_hoot(str(p)) for p in hoot_paths]
    warnings = [w for _, info in conv for w in info["warnings"]]
    wpilogs = [w for w, _ in conv]
    return wpilogs, hoot_mod.load_many(wpilogs, str(robot_log), warnings), warnings


def forget_hoot_cache(hoot_paths) -> None:
    """Remove the converted copies of these hoot files (they are named <hoot stem>_<mtime>.wpilog / .txt)."""
    d = core.CACHE_DIR / "hoot"
    for p in hoot_paths:
        for f in d.glob(Path(p).stem + "_*"):
            f.unlink(missing_ok=True)


def load_robots(path, ml):
    """The other robots of a match from its uploaded positions file, or None (no file, or one that cannot be read: the replay works without)."""
    try:
        return robots_mod.load(path, ml) if path and os.path.exists(path) else None
    except (OSError, ValueError):
        return None


class Entry:
    def __init__(self, renderer, ml, hoot=None) -> None:
        self.renderer, self.ml, self.hoot = renderer, ml, hoot
        self.lock = threading.Lock()
        self._robots = None                                      # which positions file is shown: (its time, size), None = none

    def show_robots(self, path) -> None:
        """Draw the robots of this file (None: no robots); read again only when the file has changed."""
        try:
            st = os.stat(path) if path else None
        except OSError:
            st = None
        stamp = (st.st_mtime_ns, st.st_size) if st else None
        if stamp != self._robots:
            self.renderer.gui.others, self._robots = load_robots(path, self.ml) if stamp else None, stamp


class Replay:
    def __init__(self, field_config: str = "", max_entries: int = 3) -> None:
        self.field_config, self.max_entries = field_config, max_entries
        self._field = None
        self._entries: "OrderedDict[tuple, Entry]" = OrderedDict()
        self._build_lock = threading.Lock()

    def entry(self, log_id: str, path, title: str, red_left: bool = True, hoot_wpilogs=(), battery: str = "", robots=None) -> Entry:
        """The loaded log + dashboard.  hoot_wpilogs: the converted hoots (see convert_hoots); a hoot that will not load is left out.
        battery: the battery id picked for the log (shown in the dashboard's PDH panel and heading the report's battery section).
        robots: the match's uploaded robot positions file, if any; added or removed without building the dashboard again."""
        key = (log_id, bool(red_left), tuple(hoot_wpilogs))
        with self._build_lock:                                   # two requests for a new log build it once, not twice
            e = self._entries.get(key)
            if e is None:
                if self._field is None:
                    self._field = load_field(self.field_config)
                ml = core.load_match_log(str(path), [DRIVE, QUEST])
                try:
                    h = hoot_mod.load_many(list(hoot_wpilogs), str(path), []) if hoot_wpilogs else None
                except Exception:  # noqa - the pipeline reports why; the replay still works without it
                    h = None
                renderer = dash.DashRenderer(ml, self._field, title, bool(red_left), pose_names={"drive": DRIVE, "quest": QUEST},
                                             flux=None, trends=[], hoot=h)
                e = self._entries[key] = Entry(renderer, ml, h)
                while len(self._entries) > self.max_entries:
                    self._entries.popitem(last=False)
            self._entries.move_to_end(key)
        e.renderer.title = title                                 # editable without rebuilding
        e.renderer.battery = battery or ""
        e.show_robots(robots)
        return e

    def drop(self, log_id: str) -> None:
        with self._build_lock:
            for key in [k for k in self._entries if k[0] == log_id]:
                del self._entries[key]

    @staticmethod
    def frame_jpeg(entry: Entry, t_rel: float, width: int = 1280, quality: int = 80) -> bytes:
        """The dashboard at `t_rel` seconds after time zero (auto start, or the first enable in a log with no match)."""
        with entry.lock:
            img = entry.renderer.render(entry.ml.t_ref + t_rel, None)
        if width and width < img.shape[1]:
            img = cv2.resize(img, (width, int(round(img.shape[0] * width / img.shape[1]))), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
        if not ok:
            raise RuntimeError("could not encode the frame")
        return buf.tobytes()

    @staticmethod
    def report_html(entry: Entry, flux=None) -> str:
        with entry.lock:
            return report_mod.build_report(entry.renderer.tel, entry.ml, None, entry.hoot, battery=getattr(entry.renderer, "battery", ""),
                                           flux=flux).to_html()

    @staticmethod
    def report_files(entry: Entry, flux=None):
        """(the detailed HTML report, the one-page PNG, the battery numbers as a dict or None): all from one analysis of the log.
        flux: the broadcast fuel counter read during an MP4 render with the match video (report_flux), for the hub shifts (feeding
        is not shooting) and 2429's share of the fuel scored; None when no render with the video has read it yet."""
        with entry.lock:
            rep = report_mod.build_report(entry.renderer.tel, entry.ml, None, entry.hoot, battery=getattr(entry.renderer, "battery", ""),
                                          flux=flux)
            ok, buf = cv2.imencode(".png", report_image_mod.render_image(rep))
        if not ok:
            raise RuntimeError("could not encode the report picture")
        st = report_mod.battery_stats(rep)
        return rep.to_html(), buf.tobytes(), (st.to_dict() if st is not None else None)

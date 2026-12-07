"""
What happens to a log after it is uploaded (or after someone adds a file to it), one log at a time on a background thread:

  1. convert its CTRE .hoot files with owlet and line them up with the robot log      meta["hoot"]
  2. build the match report and keep it as a file                                     meta["report"]   (the archive links straight to it)
  3. look the match up on The Blue Alliance for a YouTube video, if none is linked yet
  4. queue the dashboard MP4 (AUTO_RENDER, off by default)                             meta["mp4"]      (see jobs.py)

Each step records its outcome in the log's metadata, so the archive page can say what is ready and what failed and why.  A failed step
never stops the next one: a log with a broken hoot still gets its report and MP4.
"""
from __future__ import annotations

import os
import queue
import threading
import time
import traceback

from . import match13
from .config import Settings
from .store import LogStore, battery_of


def _reason(exc: Exception) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    if "was not found" in text and "owlet" in text:
        return "owlet (CTRE's hoot converter) could not be downloaded: is the server online?"
    return text[:300]


class Pipeline:
    def __init__(self, store: LogStore, settings: Settings, replay_mod, replay_service, renders, start: bool = True, heavy=None) -> None:
        self.store, self.settings, self.replay, self.service, self.renders = store, settings, replay_mod, replay_service, renders
        self.heavy = heavy or renders.heavy                       # converting a hoot (owlet takes ~2 GB) never overlaps a render
        self._q: "queue.Queue[str]" = queue.Queue()
        self._waiting: set = set()
        self.syncs = None                                          # the SyncQueue (set by the app): a video found on TBA is lined up with the log
        self._lock = threading.Lock()
        for meta in store.list():                                  # a restart interrupted these: say so instead of "converting" forever
            for key, busy in (("hoot", "converting"), ("report", "building")):
                if (meta.get(key) or {}).get("status") == busy:
                    store.patch_internal(meta["id"], **{key: {**meta[key], "status": "failed", "error": "the server restarted"}})
        if start:
            threading.Thread(target=self._worker, name="pipeline", daemon=True).start()

    def submit(self, log_id: str) -> None:
        with self._lock:
            if log_id in self._waiting:
                return
            self._waiting.add(log_id)
        self._q.put(log_id)

    def run_now(self, log_id: str) -> None:
        """Process synchronously (used by the worker, and by tests)."""
        with self._lock:
            self._waiting.discard(log_id)
        self._process(log_id)

    def _worker(self) -> None:
        while True:
            log_id = self._q.get()
            with self._lock:
                self._waiting.discard(log_id)
            try:
                self._process(log_id)
            except KeyError:
                pass                                                # deleted while it was waiting
            except Exception:  # noqa - one bad log must not stop the queue
                traceback.print_exc()

    # ------------------------------------------------------------------ the steps
    def waiting_for(self, log_id: str) -> list:
        """The files still to come before this match is processed (empty: go).  Only a match that has no report yet waits: one already
        processed keeps working (a battery picked, a video added) whatever files it has."""
        if not self.settings.require_all_files or self.store.report_path(log_id).exists() or self.store.get(log_id).get("waived"):
            return []
        return self.store.missing_files(log_id)

    def _process(self, log_id: str) -> None:
        store = self.store
        path = store.log_path(log_id)
        wait = self.waiting_for(log_id)
        if wait:                                                  # the next file that arrives submits it again
            store.patch_internal(log_id, report={"status": "waiting", "missing": wait})
            return
        if "match_info" not in store.get(log_id) or "boot_utc" not in store.get(log_id):          # uploaded before the archive described its logs
            fields = self.replay.summarize(path)
            store.patch_internal(log_id, **{k: fields[k] for k in ("kind", "match_info", "event_label", "match_full", "boot_utc", "log_utc", "when_utc",
                                                                   "log_local", "when_local", "log_len")})
        converted = self._hoot(log_id, path)
        self._report(log_id, path, converted)
        try:
            self._tba(log_id, path, converted)
        except Exception:  # noqa - offline or TBA down: the link can be added by hand
            pass
        try:
            if (store.get(log_id).get("match13") or {}).get("status") != "ready":
                self.match13(log_id)
        except Exception:  # noqa - the odds are a nicety: never block the render
            pass
        if self.settings.auto_render:
            if (store.get(log_id).get("mp4") or {}).get("status") not in ("ready", "queued", "rendering"):
                self.renders.submit(log_id, False)

    def match13(self, log_id: str, http_get=None) -> dict:
        """Look the match up on match13.com (odds) and The Blue Alliance (who is on which alliance) and keep the result in the log's metadata."""
        meta = self.store.get(log_id)
        if not self.settings.match13_api_key:
            return meta.get("match13") or {"status": "none"}
        converted = tuple((meta.get("hoot") or {}).get("converted") or [])
        entry = self.service.entry(log_id, self.store.log_path(log_id), meta.get("title", ""), meta.get("red_left", True), converted)
        core = self.replay.core
        key = core.tba_match_key(core.event_tba_key(entry.ml.event_code), entry.ml) or ""
        alliances = {}
        if key:
            try:
                alliances = self.replay.tba_lookup(entry.ml, self.settings.tba_auth_key).get("teams") or {}
            except Exception:  # noqa - no alliances: the page lists the robots without a colour
                pass
        result = match13.fetch(key, self.settings.match13_api_key, alliances, str(meta.get("color") or "").lower(), http_get or match13._http_get,
                                match13.tba_result(key, self.settings.tba_auth_key))
        self.store.patch_internal(log_id, match13=result)
        return result

    def _hoot(self, log_id: str, path) -> list:
        """Returns the converted hoot wpilogs (empty when there is no hoot, or it could not be used)."""
        store = self.store
        hoots = store.hoot_paths(log_id)
        info = dict(store.get(log_id).get("hoot") or {})
        names = [p.name for p in hoots]
        if not hoots:
            if info.get("files"):
                store.patch_internal(log_id, hoot={"files": [], "status": "none"})
            return []
        if info.get("status") == "ready" and info.get("files") == names and all(os.path.exists(c) for c in info.get("converted", [])):
            return list(info["converted"])
        store.patch_internal(log_id, hoot={"files": names, "status": "converting", "error": "", "warnings": [], "converted": []})
        try:
            with self.heavy:
                wpilogs, h, warnings = self.replay.convert_hoots(hoots, path)
            info = {"files": names, "status": "ready", "error": "", "warnings": warnings, "converted": wpilogs,
                    "offset": round(float(h.offset), 3), "devices": len(h.devices)}
        except Exception as e:  # noqa - the reason is shown on the log's page
            info = {"files": names, "status": "failed", "error": _reason(e), "warnings": [], "converted": []}
        store.patch_internal(log_id, hoot=info)
        self.service.drop(log_id)
        return list(info["converted"])

    def _console_battery(self, log_id: str, meta: dict) -> dict:
        """Keeps the battery the driver picked on the robot's dashboard (the console log's last 'BATTERY: <id>' line) as battery_auto.
        A battery picked on the site wins over it, and no console log or no line means ''."""
        auto = ""
        for p in reversed(self.store.console_paths(log_id)):
            try:
                auto = self.replay.console_mod.battery(self.replay.console_mod.parse(p))
            except OSError:
                auto = ""
            if auto:
                break
        if auto != meta.get("battery_auto", ""):
            meta = self.store.patch_internal(log_id, battery_auto=auto)
        return meta

    def _report(self, log_id: str, path, converted) -> None:
        store, meta = self.store, self.store.get(log_id)
        store.patch_internal(log_id, report={"status": "building"})
        try:
            meta = self._console_battery(log_id, meta)
            entry = self.service.entry(log_id, path, meta.get("title", ""), meta.get("red_left", True), tuple(converted),
                                       battery=battery_of(meta))
            # the fuel counter, once a render with the match video has read it: feeding vs shooting, 2429's share of the fuel scored
            html, png, stats = self.replay.Replay.report_files(entry, self.replay.report_flux(meta, entry.ml))
            for out, data in ((store.report_png_path(log_id), png), (store.report_path(log_id), html.encode("utf-8"))):
                tmp = out.with_suffix(".tmp")
                tmp.write_bytes(data)
                tmp.replace(out)                                     # atomic: a reader never sees half a report
            rep = {"status": "ready", "at": time.time(), "hoot": bool(converted), "console": bool(store.console_paths(log_id))}
        except KeyError:
            raise
        except Exception as e:  # noqa
            rep, stats = {"status": "failed", "error": _reason(e)}, None
        store.patch_internal(log_id, report=rep, **({"battery_stats": stats} if stats else {}))   # the battery numbers, for /batteries

    def _tba(self, log_id: str, path, converted) -> None:
        meta = self.store.get(log_id)
        if meta.get("youtube_url"):
            return
        entry = self.service.entry(log_id, path, meta.get("title", ""), meta.get("red_left", True), tuple(converted))
        found = self.replay.tba_lookup(entry.ml, self.settings.tba_auth_key)
        if found["videos"]:
            self.store.update(log_id, {"youtube_url": found["videos"][0]})
            self.auto_sync(log_id)

    def auto_sync(self, log_id: str) -> None:
        """Line a log up with its video (and read which side red is on) when it has a match start and no offset yet, like the desktop app on loading one."""
        meta = self.store.get(log_id)
        if self.syncs is not None and self.settings.auto_sync and meta.get("has_match") and not float(meta.get("offset") or 0.0):
            self.syncs.submit(log_id)

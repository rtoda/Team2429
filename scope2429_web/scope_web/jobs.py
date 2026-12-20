"""
MP4 rendering.  A render takes minutes of CPU, so renders run one at a time on a background thread; a request just queues one and the
page polls for progress.

What is rendered is Scope2429's dashboard replay.  By default the top-right slot shows the trend plots.  With "include the match video"
the log's YouTube link is downloaded (yt-dlp, cached under HOME/.scope2429/cache) and put in that slot, synced with the offset the person
typed on the page.  YouTube sometimes refuses a server's address: that shows up as a failed render with its reason, and the dashboard-only
render still works.

The finished file is kept on the server's disk.
"""
from __future__ import annotations

import queue
import threading
import time
import traceback

from .config import Settings
from .store import LogStore, battery_of


class RenderQueue:
    def __init__(self, store: LogStore, settings: Settings, replay_mod, start: bool = True, heavy=None, replay_drop=None) -> None:
        self.store, self.settings, self.replay = store, settings, replay_mod
        self.replay_drop = replay_drop or (lambda log_id: None)       # forget the cached dashboard: it was built for the other side
        self.heavy = heavy or threading.Lock()                   # shared with the pipeline: converting a hoot and rendering never overlap (memory)
        self._q: "queue.Queue[str]" = queue.Queue()
        self._status: dict = {}
        self._lock = threading.Lock()
        self._cancel: set = set()
        self._prev: dict = {}                                    # the MP4 a new render is replacing, kept until the new one is done
        self._next: dict = {}                                    # a render asked for while another (with / without the match video) is running: done right after it
        self.on_rendered = None                                  # (log_id) after a render with the match video: the pipeline rebuilds the report
        for meta in store.list():                                # a restart interrupted these: say so instead of "rendering" forever
            if (meta.get("mp4") or {}).get("status") in ("queued", "rendering"):
                store.patch_internal(meta["id"], mp4={"status": "failed", "error": "the server restarted during the render"})
        if start:
            threading.Thread(target=self._worker, name="render-queue", daemon=True).start()

    # ------------------------------------------------------------------ API used by the web app
    def submit(self, log_id: str, with_video: bool = False) -> dict:
        self.store.log_path(log_id)                              # KeyError if there is no such log
        with self._lock:
            cur = self._status.get(log_id)
            if cur and cur["status"] == "queued":                    # not started yet: the latest request (with or without the match video) wins
                cur["with_video"] = bool(with_video)
                return cur
            if cur and cur["status"] == "rendering":
                if bool(with_video) != bool(cur.get("with_video")):   # e.g. the automatic dashboard-only render is running: the asked-for one follows it
                    self._next[log_id] = bool(with_video)
                    cur["then"] = "with the match video" if with_video else "dashboard only"
                return cur
            old = self.store.get(log_id).get("mp4") or {}
            if old.get("status") == "ready":
                self._prev[log_id] = dict(old)
            self._next.pop(log_id, None)
            self._status[log_id] = {"status": "queued", "progress": 0.0, "message": "waiting for the renderer", "with_video": bool(with_video)}
            self._persist(log_id, self._status[log_id])
        self._q.put(log_id)
        return self._status[log_id]

    def status(self, log_id: str) -> dict:
        with self._lock:
            cur = self._status.get(log_id)
        return dict(cur) if cur else (self.store.get(log_id).get("mp4") or {"status": "none"})

    def cancel(self, log_id: str) -> None:
        with self._lock:
            if (self._status.get(log_id) or {}).get("status") in ("queued", "rendering"):      # else the flag would cancel the NEXT render
                self._cancel.add(log_id)
                self._next.pop(log_id, None)

    def forget(self, log_id: str) -> None:
        """Drop what is remembered about a log's render (its video was deleted)."""
        with self._lock:
            self._status.pop(log_id, None)

    # ------------------------------------------------------------------ the worker
    def _persist(self, log_id: str, mp4: dict) -> None:
        self.store.patch_internal(log_id, mp4={k: v for k, v in mp4.items() if k != "progress"} | {"progress": round(mp4.get("progress", 0.0), 3)})

    def _set(self, log_id: str, **kw) -> None:
        with self._lock:
            self._status.setdefault(log_id, {}).update(kw)
            cur = dict(self._status[log_id])
        if cur.get("status") != "rendering":                      # progress ticks stay in memory; start / end states are saved
            self._persist(log_id, cur)

    def _worker(self) -> None:
        while True:
            log_id = self._q.get()
            try:
                self._run(log_id)
            except Exception as e:  # noqa - one bad log must not kill the queue
                traceback.print_exc()
                self._set(log_id, status="failed", error=str(e)[:300], message="failed")
                self._restore_previous(log_id, f"the new render failed ({str(e)[:120]}); the previous video is kept")
            with self._lock:
                nxt = self._next.pop(log_id, None)
                cancelled = (self._status.get(log_id) or {}).get("status") == "cancelled"
            if nxt is not None and not cancelled:
                self.submit(log_id, nxt)

    def _restore_previous(self, log_id: str, note: str) -> None:
        """A render that did not finish leaves the MP4 it was replacing in place (it is only swapped for the new one when that is complete)."""
        prev = self._prev.pop(log_id, None)
        if prev and self.store.video_path(log_id).exists():
            self._set(log_id, **{**prev, "status": "ready", "progress": 1.0, "message": note, "error": ""})

    def run_now(self, log_id: str) -> None:
        """Render synchronously (used by the worker, and by tests)."""
        self._run(log_id)

    def _run(self, log_id: str) -> None:
        with self.heavy:                                          # one memory-hungry job at a time
            self._run_locked(log_id)

    def _run_locked(self, log_id: str) -> None:
        core = self.replay.core
        meta = self.store.get(log_id)
        with self._lock:
            self._cancel.discard(log_id)
            with_video = bool((self._status.get(log_id) or {}).get("with_video"))
        self._set(log_id, status="rendering", progress=0.0, message="reading the log")
        video, offset = None, 0.0
        clip = self.store.clip_path(log_id)
        if with_video and clip.exists():                          # an admin uploaded the clip: no download
            video, offset = str(clip), float(meta.get("offset") or 0.0)
        elif with_video:
            url = (meta.get("youtube_url") or "").strip()
            if not url:
                raise RuntimeError("add the YouTube link (and the video time at which the match starts) first")

            def downloading(frac, msg):
                self._set(log_id, status="rendering", progress=0.0, message=msg[:80] if msg.startswith("Converting") else f"downloading the match video {int(frac * 100)}%")
            self._set(log_id, status="rendering", progress=0.0, message="downloading the match video")
            try:
                if self.replay.cached_video(url) is None:         # a new download: not when the disk is nearly full
                    self.store.check_space(core.CACHE_DIR)
                video = core.download_youtube(url, downloading)
            except Exception as e:  # noqa - the desktop's message about pip / Local file does not apply here
                raise RuntimeError("could not download the match video from YouTube: " + str(e).strip().splitlines()[0][:200])
            offset = float(meta.get("offset") or 0.0)
        if video:                                                 # the broadcast decides which side red is drawn on (also after a hand-set offset)
            try:
                side = core.detect_red_left(video)
            except Exception:  # noqa - a video it cannot read leaves the setting as it was
                side = None
            if side is not None and side != bool(meta.get("red_left", True)):
                meta = self.store.update(log_id, {"red_left": bool(side)})
                self.replay_drop(log_id)
        ml = core.load_match_log(str(self.store.log_path(log_id)), [self.replay.DRIVE, self.replay.QUEST])
        hoot_log = None
        converted = (meta.get("hoot") or {}).get("converted") or []
        if converted:
            try:
                hoot_log = self.replay.hoot_mod.load_many(list(converted), str(self.store.log_path(log_id)), [])
            except Exception:  # noqa - render without the hoot rather than not at all
                hoot_log = None
        out = self.store.video_path(log_id)
        tmp = out.with_name(out.stem + ".rendering.mp4")          # the new MP4 is built beside the old one and swapped in when it is complete
        tmp.unlink(missing_ok=True)
        job = core.RenderJob(
            log=ml, video=video, offset=offset, out_path=str(tmp), field=self.replay.load_field(self.settings.field_config),
            quest_name=self.replay.QUEST, drive_name=self.replay.DRIVE, height=self.settings.render_height,
            style=core.RenderStyle(red_left=bool(meta.get("red_left", True)), title=meta.get("title", ""), battery=battery_of(meta)),
            hoot=hoot_log, others=self.replay.load_robots(self.store.robots_path(log_id), ml))

        def progress(frac, msg):
            self._set(log_id, status="rendering", progress=float(frac), message=str(msg)[:80])

        def cancelled() -> bool:
            with self._lock:
                return log_id in self._cancel

        t0 = time.time()
        try:
            core.render(job, progress, cancelled)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        if cancelled():
            with self._lock:
                self._cancel.discard(log_id)
            tmp.unlink(missing_ok=True)
            self._set(log_id, status="cancelled", message="cancelled")
            self._restore_previous(log_id, "cancelled; the previous video is kept")
            return
        tmp.replace(out)                                          # overwrites the previous MP4
        self._prev.pop(log_id, None)
        size = out.stat().st_size
        result = {"status": "ready", "progress": 1.0, "message": "done", "bytes": size, "height": self.settings.render_height,
                  "rendered_at": time.time(), "seconds": round(time.time() - t0, 1), "local": True, "with_video": with_video,
                  # the render read the broadcast's fuel counter from this video (cached by Scope2429): the report is rebuilt with it
                  "flux_video": str(video) if video else "", "flux_offset": offset}
        self._set(log_id, **result)
        if video and self.on_rendered is not None:
            self.on_rendered(log_id)


class SyncQueue:
    """Auto-sync of a log with its YouTube video: download it (cached), then Scope2429's own sync (webcast.sync_video: the hub arrows, the match
    clock and the sound) finds the video time at which autonomous starts.  Memory-hungry like a render, so it takes its turn on the same lock."""

    def __init__(self, store: LogStore, settings: Settings, replay_mod, heavy, start: bool = True, replay_drop=None) -> None:
        self.store, self.settings, self.replay, self.heavy = store, settings, replay_mod, heavy
        self.replay_drop = replay_drop or (lambda log_id: None)       # forget the cached dashboard: it was built for the other side
        self._q: "queue.Queue[str]" = queue.Queue()
        self._status: dict = {}
        self._lock = threading.Lock()
        for meta in store.list():
            if (meta.get("sync") or {}).get("status") in ("queued", "running"):
                store.patch_internal(meta["id"], sync={"status": "failed", "message": "the server restarted during the sync"})
        if start:
            threading.Thread(target=self._worker, name="sync-queue", daemon=True).start()

    def submit(self, log_id: str, only_video: bool = False) -> dict:
        """Queue a sync, or (only_video) just the download, so the page can play the server's copy for a hand sync."""
        self.store.log_path(log_id)
        with self._lock:
            cur = self._status.get(log_id)
            if cur and cur["status"] in ("queued", "running"):
                return dict(cur)
            self._status[log_id] = {"status": "queued", "progress": 0.0, "message": "waiting for another job to finish"}
            if only_video:
                self._status[log_id]["only_video"] = True
        self._q.put(log_id)
        return dict(self._status[log_id])

    def status(self, log_id: str) -> dict:
        with self._lock:
            cur = self._status.get(log_id)
        return dict(cur) if cur else (self.store.get(log_id).get("sync") or {"status": "none"})

    def _set(self, log_id: str, **kw) -> None:
        with self._lock:
            self._status.setdefault(log_id, {}).update(kw)
            cur = dict(self._status[log_id])
        if cur.get("status") not in ("queued", "running"):
            self.store.patch_internal(log_id, sync=cur)

    def _worker(self) -> None:
        while True:
            log_id = self._q.get()
            try:
                self._run(log_id)
            except Exception as e:  # noqa - one bad log must not kill the queue
                traceback.print_exc()
                self._set(log_id, status="failed", message=str(e).strip().splitlines()[0][:300] if str(e).strip() else type(e).__name__)

    def run_now(self, log_id: str) -> None:
        self._run(log_id)

    def _run(self, log_id: str) -> None:
        core, webcast = self.replay.core, self.replay.webcast_mod
        meta = self.store.get(log_id)
        url = (meta.get("youtube_url") or "").strip()
        clip = self.store.clip_path(log_id)
        if not url and not clip.exists():
            raise RuntimeError("add the YouTube link first")
        with self._lock:
            only_video = bool((self._status.get(log_id) or {}).get("only_video"))
        with self.heavy:
            self._set(log_id, status="running", progress=0.0, message="downloading the match video")

            def downloading(frac, msg):
                self._set(log_id, status="running", progress=float(frac) * 0.5, message=msg[:90] if msg.startswith("Converting") else f"downloading the match video {int(frac * 100)}%")

            def analysing(frac, msg):
                self._set(log_id, status="running", progress=0.5 + float(frac) * 0.5, message=str(msg)[:80] or "reading the match clock and the sound")
            if clip.exists():                                  # the admin's clip is the video: nothing to download
                video = str(clip)
            else:
                try:
                    if self.replay.cached_video(url) is None:     # a new download: not when the disk is nearly full
                        self.store.check_space(core.CACHE_DIR)
                    video = core.download_youtube(url, downloading)
                except Exception as e:  # noqa
                    raise RuntimeError("could not download the match video from YouTube: " + str(e).strip().splitlines()[0][:200])
            if only_video:
                self._set(log_id, status="done", progress=1.0, message="the match video is ready", only_video=True, at=time.time())
                return
            ml = core.load_match_log(str(self.store.log_path(log_id)), [self.replay.DRIVE, self.replay.QUEST])
            self._set(log_id, status="running", progress=0.5, message="reading the match clock and the sound")
            final, conf, det = webcast.sync_video(video, ml, progress=analysing)           # sound + match clock + hub arrows, as the desktop app
            try:                                                                            # which side red is on: SoCal Showdown red left, Daly Division blue left
                red_left = core.detect_red_left(video)
            except Exception:  # noqa - a video it cannot read leaves the setting as it was
                red_left = None
        if red_left is not None:
            self.store.update(log_id, {"red_left": bool(red_left)})
            self.replay_drop(log_id)
        arrow = det.get("arrow_offset")
        self.store.update(log_id, {"offset": round(float(final), 3)})
        self._set(log_id, status="done", progress=1.0, message=det["text"], offset=round(float(final), 3), confidence=round(float(conf), 1),
                  quality=det["quality"], picture=bool(det.get("picture")), arrows=arrow is not None, red_left=red_left,
                  arrow_offset=None if arrow is None else round(arrow, 3), at=time.time())

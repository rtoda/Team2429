"""
A whole event at once (admins): every match of the event gets the steps a mentor would otherwise press on each match's page, in order.

    video    find the match video on The Blue Alliance (a link already there, or an uploaded clip, is kept)
    sync     Auto-sync: the video time at which autonomous starts (jobs.SyncQueue)
    robots   find the other robots in the video (the separate robot finder, finder.py)
    render   render the MP4 with the match video (jobs.RenderQueue)

It runs in three passes, so the slow parts overlap: first the video and the sync of every match (one at a time, they share the server's
memory lock), then every robot request at once (the finder works through them oldest first, on the GPU), then each match's render as soon
as its robots are found (on the CPU, while the finder goes on with the next match).

A step that is already done is skipped unless `redo`: a link or clip already there, a sync that finished (or an offset typed by hand),
robots already found, an MP4 that already has the match video.  A render is done again anyway when the robots were found again in this run,
so the video shows them.  A failed step is noted on the match and the batch goes on; the next steps of that match are skipped when they need
it.  One batch at a time; it lives in memory only (a restart ends it; what it finished is kept with each match).
"""
from __future__ import annotations

import threading
import time
import traceback

from .store import log_time

STEPS = ("video", "sync", "robots", "render")
SYNC_S, ROBOTS_S, RENDER_S = 1800, 6 * 3600, 3600       # how long one step of one match may take before the batch moves on


def event_of(meta: dict) -> str:
    """The event a match is filed under, as the archive's event filter shows it."""
    return meta.get("event_label") or meta.get("event") or ""


class Stopped(Exception):
    pass


class EventBatch:
    def __init__(self, store, syncs, renders, finder, find_video, lineup, waiting_for, start: bool = True, poll_s: float = 3.0) -> None:
        """find_video(log_id) -> the link it kept, or raises with the reason; lineup(log_id) -> the six teams, red first, or raises;
        waiting_for(log_id) -> the files the match still waits for (the pipeline's)."""
        self.store, self.syncs, self.renders, self.finder = store, syncs, renders, finder
        self.find_video, self.lineup, self.waiting_for = find_video, lineup, waiting_for
        self.threaded, self.poll_s = start, poll_s
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._state: dict = {"status": "none"}
        self._asked: set = set()                         # robot requests this batch made and has not seen finished

    # ------------------------------------------------------------------ for the web app
    def matches(self, event: str) -> list:
        """The event's matches that have a match start, oldest first."""
        return sorted((m for m in self.store.list() if event and event_of(m) == event and m.get("has_match")), key=log_time)

    def state(self) -> dict:
        with self._lock:
            s = dict(self._state)
            if "matches" in s:
                s["matches"] = [dict(m) for m in s["matches"]]
            return s

    def running(self) -> bool:
        return self.state().get("status") in ("running", "stopping")

    def start(self, event: str, steps, redo: bool = False, by: str = "") -> dict:
        steps = [s for s in STEPS if s in set(steps or ())]
        if not steps:
            raise ValueError("choose at least one step")
        found = self.matches(event)
        if not found:
            raise ValueError(f"no match of {event or 'that event'} has a match start")
        with self._lock:
            if self._state.get("status") in ("running", "stopping"):
                raise RuntimeError("a batch is already running: stop it first, or wait for it")
            self._stop.clear()
            self._asked = set()
            self._state = {"status": "running", "event": event, "steps": steps, "redo": bool(redo), "by": by, "started": time.time(),
                           "message": "starting", "matches": [{"id": m["id"], "title": m.get("match_label") or m.get("title") or m["id"],
                                                               **{s: "" for s in steps}} for m in found]}
        if self.threaded:
            threading.Thread(target=self.run_now, name="event-batch", daemon=True).start()
        return self.state()

    def stop(self) -> None:
        """Stops after the step in hand; robot requests not yet done are taken back, a render in progress is cancelled."""
        with self._lock:
            if self._state.get("status") != "running":
                return
            self._state["status"], self._state["message"] = "stopping", "stopping after the step in hand"
        self._stop.set()

    # ------------------------------------------------------------------ the work
    def _note(self, log_id: str, step: str, value: str) -> None:
        with self._lock:
            for m in self._state.get("matches", []):
                if m["id"] == log_id:
                    m[step] = value[:160]

    def _say(self, message: str) -> None:
        with self._lock:
            self._state["message"] = message[:200]

    def _get(self, log_id: str, step: str) -> str:
        with self._lock:
            return next((m.get(step, "") for m in self._state.get("matches", []) if m["id"] == log_id), "")

    def _wait(self, status, finished, limit: float):
        """Poll status() until finished(it), the batch is stopped (Stopped) or `limit` seconds pass (None)."""
        t0 = time.time()
        while True:
            s = status()
            if finished(s):
                return s
            if self._stop.is_set():
                raise Stopped()
            if time.time() - t0 > limit:
                return None
            time.sleep(self.poll_s)

    def run_now(self) -> None:
        try:
            self._run()
            end = "stopped" if self._stop.is_set() else "done"
        except Stopped:
            end = "stopped"
        except Exception as e:  # noqa - the batch reports, it never takes the server down
            traceback.print_exc()
            end = "failed"
            self._say(f"the batch failed ({type(e).__name__}: {str(e)[:120]})")
        if end == "stopped":
            for log_id in list(self._asked):
                self.finder.cancel(log_id)
                self._note(log_id, "robots", "stopped")
        with self._lock:
            self._state["status"], self._state["finished"] = end, time.time()
            if end != "failed":
                self._state["message"] = "stopped" if end == "stopped" else "done"

    def _run(self) -> None:
        with self._lock:
            ids, steps, redo = [m["id"] for m in self._state["matches"]], set(self._state["steps"]), self._state["redo"]
        n = len(ids)
        for k, log_id in enumerate(ids, 1):
            if self._stop.is_set():
                raise Stopped()
            try:
                self.store.get(log_id)
            except KeyError:
                for s in steps:
                    self._note(log_id, s, "failed: the match was deleted")
                continue
            if "video" in steps:
                self._say(f"finding the match videos ({k} of {n})")
                self._video(log_id)
            if "sync" in steps:
                self._say(f"syncing the match videos ({k} of {n})")
                self._sync(log_id, redo)
        if "robots" in steps:
            self._say("asking the robot finder")
            for log_id in ids:
                self._ask_robots(log_id, redo)
        for k, log_id in enumerate(ids, 1):
            if self._stop.is_set():
                raise Stopped()
            if log_id in self._asked:
                self._say(f"waiting for the robot finder ({k} of {n})")
                self._robots_done(log_id)
            if "render" in steps:
                self._say(f"rendering the MP4s ({k} of {n})")
                self._render(log_id, redo)

    def _has_video(self, meta: dict) -> bool:
        return bool(meta.get("youtube_url")) or self.store.clip_path(meta["id"]).exists()

    def _video(self, log_id: str) -> None:
        if self._has_video(self.store.get(log_id)):
            self._note(log_id, "video", "had")
            return
        try:
            url = self.find_video(log_id)
            self._note(log_id, "video", "found" if url else "failed: no video on The Blue Alliance")
        except Exception as e:  # noqa
            self._note(log_id, "video", "failed: " + _why(e))

    def _sync(self, log_id: str, redo: bool) -> None:
        meta = self.store.get(log_id)
        if not self._has_video(meta):
            self._note(log_id, "sync", "skipped: no match video")
            return
        if not redo and ((meta.get("sync") or {}).get("status") == "done" or float(meta.get("offset") or 0.0)):
            self._note(log_id, "sync", "had")
            return
        self._note(log_id, "sync", "running")
        self.syncs.submit(log_id)
        s = self._wait(lambda: self.syncs.status(log_id), lambda s: s.get("status") in ("done", "failed"), SYNC_S)
        if s is None:
            self._note(log_id, "sync", "failed: took too long")
        elif s["status"] == "done":
            self._note(log_id, "sync", "done")
        else:
            self._note(log_id, "sync", "failed: " + str(s.get("message") or "")[:140])

    def _ask_robots(self, log_id: str, redo: bool) -> None:
        try:
            meta = self.store.get(log_id)
        except KeyError:
            return
        if not redo and self.store.robots_path(log_id).exists():
            self._note(log_id, "robots", "had")
            return
        if not self._has_video(meta):
            self._note(log_id, "robots", "skipped: no match video")
            return
        if self._get(log_id, "sync").startswith("failed") or (not float(meta.get("offset") or 0.0) and (meta.get("sync") or {}).get("status") != "done"):
            self._note(log_id, "robots", "skipped: the video is not synced")
            return
        if not self.finder.worker()["running"]:
            self._note(log_id, "robots", "failed: the robot finder is not running on the server")
            return
        try:
            teams = self.lineup(log_id)
        except Exception as e:  # noqa
            self._note(log_id, "robots", "failed: " + _why(e))
            return
        clip = self.store.clip_path(log_id).exists()
        self.finder.submit(log_id, teams, meta.get("youtube_url") or "", clip, float(meta.get("offset") or 0.0))
        self._asked.add(log_id)
        self._note(log_id, "robots", "queued")

    def _robots_done(self, log_id: str) -> None:
        def status():
            s = self.finder.status(log_id)
            if s.get("status") == "running":
                self._note(log_id, "robots", f"running {int(float(s.get('progress') or 0) * 100)}%")
            return s
        s = self._wait(status, lambda s: s.get("status") not in ("queued", "running"), ROBOTS_S)
        self._asked.discard(log_id)
        if s is None:
            self.finder.cancel(log_id)
            self._note(log_id, "robots", "failed: took too long")
        elif s.get("status") == "done":
            self._note(log_id, "robots", "done")
        else:
            self._note(log_id, "robots", "failed: " + str(s.get("message") or "taken back")[:140])

    def _render(self, log_id: str, redo: bool) -> None:
        try:
            meta = self.store.get(log_id)
        except KeyError:
            return
        mp4 = meta.get("mp4") or {}
        if not redo and mp4.get("status") == "ready" and mp4.get("with_video") and self._get(log_id, "robots") != "done":
            self._note(log_id, "render", "had")
            return
        if not self._has_video(meta):
            self._note(log_id, "render", "skipped: no match video")
            return
        wait = self.waiting_for(log_id)
        if wait:
            self._note(log_id, "render", "skipped: waiting for its " + " and ".join(wait) + " file")
            return
        busy = lambda s: s.get("status") in ("queued", "rendering")
        self._wait(lambda: self.renders.status(log_id), lambda s: not busy(s), RENDER_S)      # one already going: let it finish first
        self._note(log_id, "render", "running")
        self.renders.submit(log_id, True)

        def status():
            s = self.renders.status(log_id)
            if s.get("status") == "rendering":
                self._note(log_id, "render", f"running {int(float(s.get('progress') or 0) * 100)}%")
            return s
        try:
            s = self._wait(status, lambda s: not busy(s), RENDER_S)
        except Stopped:
            self.renders.cancel(log_id)
            self._note(log_id, "render", "stopped")
            raise
        if s is None:
            self.renders.cancel(log_id)
            self._note(log_id, "render", "failed: took too long")
        elif s.get("status") == "ready" and s.get("with_video"):
            self._note(log_id, "render", "done")
        else:
            self._note(log_id, "render", "failed: " + str(s.get("error") or s.get("message") or s.get("status"))[:140])


def _why(e: Exception) -> str:
    text = getattr(e, "detail", None) or str(e).strip() or type(e).__name__
    return str(text).splitlines()[0][:140]

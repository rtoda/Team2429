"""
Asking the robot finder for a match's other robots.

The finder (../scope2429_robots/worker.py) is a program of its own, because the models it runs are AGPL-3.0: nothing of it is in this site.  The
two only share the folder <data>/robots_jobs.  A request is a file there, so is the answer; the positions it finds are checked and kept exactly
like an uploaded positions file (store.save_robots).
"""
from __future__ import annotations

import json
import threading
import time
import traceback

from .store import LogStore, UploadError

ALIVE_S = 60                                                     # the finder writes a sign of life every 10 s
POLL_S = 5


def _read(path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


class RobotFinder:
    def __init__(self, store: LogStore, parse, start: bool = True) -> None:
        self.store, self.parse, self.dir = store, parse, store.root / "robots_jobs"
        self._lock = threading.Lock()
        if start:
            threading.Thread(target=self._watch, name="robot-finder", daemon=True).start()

    def _path(self, log_id: str, kind: str):
        if not self.store.valid_id(log_id):
            raise KeyError(log_id)
        return self.dir / f"{log_id}.{kind}.json"

    def _clear(self, log_id: str) -> None:
        for kind in ("request", "status", "robots"):
            self._path(log_id, kind).unlink(missing_ok=True)

    def worker(self) -> dict:
        """{"running": is the finder there, "device": "gpu" / "cpu"}."""
        w = _read(self.dir / "worker.json")
        try:
            running = time.time() - float(w.get("at") or 0) < ALIVE_S
        except (TypeError, ValueError):
            running = False
        return {"running": running, "device": str(w.get("device") or "")[:20]}

    def submit(self, log_id: str, teams: list, youtube_url: str, clip: bool, offset: float) -> dict:
        with self._lock:
            p = self._path(log_id, "request")
            if not p.exists():
                self._clear(log_id)
                tmp = p.with_suffix(".tmp")
                tmp.write_text(json.dumps({"id": log_id, "teams": teams, "youtube_url": youtube_url, "clip": clip, "offset": offset}), encoding="utf-8")
                tmp.replace(p)
            return self._status(log_id)

    def cancel(self, log_id: str) -> None:
        """Take the request back: the finder stops working on it."""
        with self._lock:
            self._clear(log_id)

    def status(self, log_id: str) -> dict:
        self.collect(log_id)
        with self._lock:
            return self._status(log_id)

    def _status(self, log_id: str) -> dict:
        s = _read(self._path(log_id, "status"))
        if self._path(log_id, "request").exists():
            if s.get("status") == "running":
                return {"status": "running", "progress": s.get("progress") or 0, "message": str(s.get("message") or "")}
            ahead = sum(1 for _ in self.dir.glob("*.request.json")) - 1
            return {"status": "queued", "progress": 0.0, "message": f"waiting for {ahead} other match(es)" if ahead else "waiting for the robot finder"}
        try:
            return self.store.get(log_id).get("robots_job") or {"status": "none"}
        except KeyError:
            return {"status": "none"}

    def collect(self, log_id: str) -> None:
        """If the finder has answered: keep the positions (or the reason there are none) with the match, and clear the request away."""
        with self._lock:
            s = _read(self._path(log_id, "status"))
            if not self._path(log_id, "request").exists() or s.get("status") not in ("done", "failed"):
                return
            job, extra = {"status": s["status"], "message": str(s.get("message") or "")[:300], "at": time.time()}, {}
            try:
                if s["status"] == "done":
                    shown = {str(k)[:5]: float(v) for k, v in list((s.get("shown") or {}).items())[:6]}
                    with open(self._path(log_id, "robots"), "rb") as f:
                        found = self.store.save_robots(log_id, f, self.parse)
                    extra = {"robots": {"teams": found["teams"], "at": time.time()}}
                    job.update(seconds=int(s.get("seconds") or 0), shown=shown)
                self.store.patch_internal(log_id, robots_job=job, **extra)
            except KeyError:                                         # the match was deleted meanwhile
                pass
            except (OSError, UploadError, ValueError, TypeError, AttributeError) as e:
                self.store.patch_internal(log_id, robots_job={"status": "failed", "at": time.time(),
                                                              "message": f"the robot finder's answer could not be used ({e})"[:300]})
            self._clear(log_id)

    def _watch(self) -> None:
        """So the positions are there even if nobody keeps the page open."""
        while True:
            try:
                for p in list(self.dir.glob("*.request.json")):
                    log_id = p.name.split(".")[0]
                    if self.store.valid_id(log_id):
                        self.collect(log_id)
            except Exception:  # noqa - the watch must go on
                traceback.print_exc()
            time.sleep(POLL_S)

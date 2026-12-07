"""
Everything the team writes lives in one SQLite file (data/scout.db): match scouting, pit scouting, video-analysis metrics, the pick list
and a cache of what TBA / Statbotics / match13 last answered.  Form fields are kept as JSON so a new season's fields need no migration.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS scout (event TEXT, match_key TEXT, team INTEGER, scouter TEXT, ts REAL, data TEXT,
                                  PRIMARY KEY (event, match_key, team, scouter));
CREATE TABLE IF NOT EXISTS pit   (event TEXT, team INTEGER, scouter TEXT, ts REAL, data TEXT, PRIMARY KEY (event, team));
CREATE TABLE IF NOT EXISTS video (event TEXT, match_key TEXT, team INTEGER, source TEXT, ts REAL, data TEXT,
                                  PRIMARY KEY (event, match_key, team, source));
CREATE TABLE IF NOT EXISTS kv    (key TEXT PRIMARY KEY, ts REAL, value TEXT);
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, ts REAL, body TEXT);
"""


class Store:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(data_dir / "scout.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(SCHEMA)

    def _run(self, sql: str, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    def _all(self, sql: str, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    # ------------------------------------------------------------------ match scouting
    def put_scout(self, event: str, match_key: str, team: int, scouter: str, data: dict) -> None:
        self._run("INSERT OR REPLACE INTO scout VALUES (?,?,?,?,?,?)", (event, match_key, team, scouter, time.time(), json.dumps(data)))

    def scout_rows(self, event: str, team: int | None = None) -> list[dict]:
        sql, args = "SELECT * FROM scout WHERE event=?", [event]
        if team is not None:
            sql, args = sql + " AND team=?", args + [team]
        return [{**dict(r), "data": json.loads(r["data"])} for r in self._all(sql + " ORDER BY ts", args)]

    def delete_scout(self, event: str, match_key: str, team: int, scouter: str) -> int:
        return self._run("DELETE FROM scout WHERE event=? AND match_key=? AND team=? AND scouter=?", (event, match_key, team, scouter)).rowcount

    # ------------------------------------------------------------------ pit scouting
    def put_pit(self, event: str, team: int, scouter: str, data: dict) -> None:
        self._run("INSERT OR REPLACE INTO pit VALUES (?,?,?,?,?)", (event, team, scouter, time.time(), json.dumps(data)))

    def pit_rows(self, event: str) -> list[dict]:
        return [{**dict(r), "data": json.loads(r["data"])} for r in self._all("SELECT * FROM pit WHERE event=?", (event,))]

    # ------------------------------------------------------------------ video analysis
    def put_video(self, event: str, match_key: str, team: int, source: str, data: dict) -> None:
        self._run("INSERT OR REPLACE INTO video VALUES (?,?,?,?,?,?)", (event, match_key, team, source, time.time(), json.dumps(data)))

    def video_rows(self, event: str) -> list[dict]:
        return [{**dict(r), "data": json.loads(r["data"])} for r in self._all("SELECT * FROM video WHERE event=?", (event,))]

    def video_done(self, event: str) -> set[str]:
        return {r["match_key"] for r in self._all("SELECT DISTINCT match_key FROM video WHERE event=?", (event,))}

    # ------------------------------------------------------------------ small values (the pick list) and the source cache
    def get_kv(self, key: str, default=None):
        rows = self._all("SELECT value FROM kv WHERE key=?", (key,))
        return json.loads(rows[0]["value"]) if rows else default

    def put_kv(self, key: str, value) -> None:
        self._run("INSERT OR REPLACE INTO kv VALUES (?,?,?)", (key, time.time(), json.dumps(value)))

    def cache_get(self, key: str) -> tuple[float, object] | None:
        rows = self._all("SELECT ts, body FROM cache WHERE key=?", (key,))
        return (rows[0]["ts"], json.loads(rows[0]["body"])) if rows else None

    def cache_put(self, key: str, body) -> None:
        self._run("INSERT OR REPLACE INTO cache VALUES (?,?,?)", (key, time.time(), json.dumps(body)))

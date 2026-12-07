"""Pit2429: the competition pit's batteries, checklists and match monitor, served by the Gear2429 app at /pit (no subdomain of its own).

The idea follows the Pit app of Gearbox (frcgearbox.com, by FRC 1648); the code here is our own (Gearbox is AGPL, nothing of it is
copied or translated).

How it is kept (its own database, pit.db, next to gear.db and skills.db: a problem here can never touch the inventory):
  meta         settings: the TBA event key, the Nexus event key, whether the battery timers are paused
  batteries    one row per battery (2026-A ...): its state, how long it has been in it, a note
  battery_log  every state change, for the record (and the cycle count: how often it went into the robot)
  lists/items  the pit checklists; an item is checked by someone at a time
  issues       a problem reported on an item; a resolved one is kept until the next archive has recorded it
  archives     "Archive and reset": every list, item and issue (and the batteries) as one JSON snapshot, then every item unchecked

Batteries: charging -> charged -> next up -> in robot -> used -> charging ...  At most one battery is In robot and one Next up: putting
another there moves the one before on (In robot -> Used, Next up -> Charged).  A battery's time in its state counts only while the
timers run (Pause all / Unpause all: overnight, or while the chargers have no power); a state change starts it again at zero.

Monitor: our matches, results and rank from The Blue Alliance (TBA_AUTH_KEY) and the event's live queue from Nexus (NEXUS_API_KEY),
asked on the server and kept for a short while, so the keys never reach a browser and a room of phones does not multiply the calls.

Who: anyone signed in to Gear does everything here (students run the pit); adding and removing batteries is for admins, so the
battery names stay the ones the robot's dashboard and Scope2429 use.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request

STATES = ("charging", "charged", "next", "robot", "used")
STATE_NAMES = {"charging": "Charging", "charged": "Charged", "next": "Next up", "robot": "In robot", "used": "Used"}
BATTERY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,23}$")      # the same ids as the dashboard's picker and Scope2429 (2026-C)
EVENT_RE = re.compile(r"^(\d{4}[a-z0-9]{1,16})?$")                  # a TBA / Nexus event key: 2026cala
KINDS = ("match", "practice", "other")
TBA = "https://www.thebluealliance.com/api/v3"
NEXUS = "https://frc.nexus/api/v1"
CACHE_S = {"tba": 60.0, "nexus": 15.0}                               # how long an answer is reused
SEED_LISTS = (
    ("Before queuing", ("Fresh battery in, strapped down, lead tight", "Main breaker on", "Bumpers on: the right alliance color, secure",
                        "Radio and its cables seated", "Code deployed: the right version", "Mechanisms move freely, nothing loose",
                        "Driver station: controllers plugged in, the right order")),
    ("After the match", ("Battery out and on a charger", "Look the robot over: bolts, chains, belts, wires",
                         "Note anything that went wrong (report it as an issue)", "Wheels and bumpers checked")),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS batteries (id TEXT PRIMARY KEY, note TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'charged',
    counted REAL NOT NULL DEFAULT 0, since REAL, changed_by TEXT NOT NULL DEFAULT '', changed_at REAL NOT NULL, added REAL NOT NULL);
CREATE TABLE IF NOT EXISTS battery_log (id INTEGER PRIMARY KEY, battery TEXT NOT NULL, state TEXT NOT NULL, by_name TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS lists (id INTEGER PRIMARY KEY, name TEXT NOT NULL, pos INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, list_id INTEGER NOT NULL, text TEXT NOT NULL, pos INTEGER NOT NULL,
    checked_by TEXT NOT NULL DEFAULT '', checked_at REAL);
CREATE TABLE IF NOT EXISTS issues (id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL, text TEXT NOT NULL, by_name TEXT NOT NULL, at REAL NOT NULL,
    resolved_by TEXT NOT NULL DEFAULT '', resolved_at REAL);
CREATE TABLE IF NOT EXISTS archives (id INTEGER PRIMARY KEY, label TEXT NOT NULL, kind TEXT NOT NULL, event TEXT NOT NULL DEFAULT '',
    by_name TEXT NOT NULL, at REAL NOT NULL, snapshot TEXT NOT NULL);
"""


def _text(v, limit: int) -> str:
    return " ".join(str(v or "").split())[:limit]


class NotFound(KeyError):
    pass


# ---------------------------------------------------------------------------------------------------------------- the database
class PitStore:
    def __init__(self, data_dir: Path) -> None:
        data_dir = Path(data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(data_dir / "pit.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.executescript(SCHEMA)
            if self.get("seeded") != "1":                           # a new pit gets two starter lists, which the team edits
                for name, items in SEED_LISTS:
                    lid = self.add_list(name)
                    for t in items:
                        self.add_item(lid, t)
                self.set("seeded", "1")

    def _all(self, sql: str, args=()) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def get(self, key: str, default: str = "") -> str:
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set(self, key: str, value: str) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, value))
            self.db.commit()

    # ------------------------------------------------------------------ batteries
    @property
    def paused(self) -> bool:
        return self.get("paused") == "1"

    def batteries(self, now: float | None = None) -> list[dict]:
        now = time.time() if now is None else now
        out = []
        for b in self._all("SELECT * FROM batteries ORDER BY id"):
            b["seconds"] = round(b["counted"] + (now - b["since"] if b["since"] is not None else 0.0), 1)
            b["running"] = b["since"] is not None
            b["cycles"] = self.db.execute("SELECT COUNT(*) FROM battery_log WHERE battery=? AND state='robot'", (b["id"],)).fetchone()[0]
            out.append(b)
        return out

    def battery(self, bid: str) -> dict:
        for b in self.batteries():
            if b["id"].lower() == bid.lower():
                return b
        raise NotFound(bid)

    def add_battery(self, bid: str, note: str, by: str) -> None:
        now = time.time()
        with self.lock:
            if self.db.execute("SELECT 1 FROM batteries WHERE lower(id)=lower(?)", (bid,)).fetchone():
                raise ValueError(f"there is already a battery {bid}")
            self.db.execute("INSERT INTO batteries (id, note, state, counted, since, changed_by, changed_at, added) VALUES (?,?,?,?,?,?,?,?)",
                            (bid, note, "charged", 0.0, None if self.paused else now, by, now, now))
            self.db.execute("INSERT INTO battery_log (battery, state, by_name, at) VALUES (?,?,?,?)", (bid, "charged", by, now))
            self.db.commit()

    def remove_battery(self, bid: str) -> None:
        with self.lock:
            if not self.db.execute("DELETE FROM batteries WHERE id=?", (bid,)).rowcount:
                raise NotFound(bid)
            self.db.commit()                                         # its log stays: the record of what happened

    def set_note(self, bid: str, note: str) -> None:
        with self.lock:
            if not self.db.execute("UPDATE batteries SET note=? WHERE id=?", (note, bid)).rowcount:
                raise NotFound(bid)
            self.db.commit()

    def set_state(self, bid: str, state: str, by: str) -> list[str]:
        """Moves a battery to a state; returns every battery that changed (the one before it in robot / next up moves on too)."""
        now = time.time()
        start = None if self.paused else now
        moved = []
        with self.lock:
            row = self.db.execute("SELECT id, state FROM batteries WHERE id=?", (bid,)).fetchone()
            if not row:
                raise NotFound(bid)
            if row["state"] == state:
                return []
            bump = {"robot": "used", "next": "charged"}.get(state)
            if bump:
                for other in self.db.execute("SELECT id FROM batteries WHERE state=? AND id<>?", (state, bid)).fetchall():
                    self._move(other["id"], bump, by, now, start)
                    moved.append(other["id"])
            self._move(bid, state, by, now, start)
            self.db.commit()
        return [bid] + moved

    def _move(self, bid: str, state: str, by: str, now: float, start) -> None:
        self.db.execute("UPDATE batteries SET state=?, counted=0, since=?, changed_by=?, changed_at=? WHERE id=?", (state, start, by, now, bid))
        self.db.execute("INSERT INTO battery_log (battery, state, by_name, at) VALUES (?,?,?,?)", (bid, state, by, now))

    def pause(self, paused: bool) -> None:
        """Pause all: every timer stops where it is.  Unpause all: they go on from there.  No battery changes state."""
        now = time.time()
        with self.lock:
            if paused == self.paused:
                return
            if paused:
                self.db.execute("UPDATE batteries SET counted = counted + (? - since), since = NULL WHERE since IS NOT NULL", (now,))
            else:
                self.db.execute("UPDATE batteries SET since=? WHERE since IS NULL", (now,))
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('paused', ?)", ("1" if paused else "0",))
            self.db.commit()

    def battery_log(self, bid: str, limit: int = 20) -> list[dict]:
        return self._all("SELECT state, by_name, at FROM battery_log WHERE battery=? ORDER BY at DESC, id DESC LIMIT ?", (bid, limit))

    # ------------------------------------------------------------------ checklists
    def lists(self) -> list[dict]:
        lists = self._all("SELECT * FROM lists ORDER BY pos, id")
        items = self._all("SELECT * FROM items ORDER BY pos, id")
        issues = self._all("SELECT * FROM issues ORDER BY at, id")
        by_item: dict[int, list] = {}
        for i in issues:
            by_item.setdefault(i["item_id"], []).append(i)
        for li in lists:
            li["items"] = [{**it, "issues": by_item.get(it["id"], [])} for it in items if it["list_id"] == li["id"]]
        return lists

    def _next_pos(self, table: str, where: str = "", args=()) -> int:
        return (self.db.execute(f"SELECT MAX(pos) FROM {table} {where}", args).fetchone()[0] or 0) + 1

    def add_list(self, name: str) -> int:
        with self.lock:
            cur = self.db.execute("INSERT INTO lists (name, pos) VALUES (?,?)", (name, self._next_pos("lists")))
            self.db.commit()
            return cur.lastrowid

    def rename_list(self, lid: int, name: str) -> None:
        with self.lock:
            if not self.db.execute("UPDATE lists SET name=? WHERE id=?", (name, lid)).rowcount:
                raise NotFound(lid)
            self.db.commit()

    def delete_list(self, lid: int) -> None:
        with self.lock:
            if not self.db.execute("DELETE FROM lists WHERE id=?", (lid,)).rowcount:
                raise NotFound(lid)
            self.db.execute("DELETE FROM issues WHERE item_id IN (SELECT id FROM items WHERE list_id=?)", (lid,))
            self.db.execute("DELETE FROM items WHERE list_id=?", (lid,))
            self.db.commit()

    def add_item(self, lid: int, text: str) -> int:
        with self.lock:
            if not self.db.execute("SELECT 1 FROM lists WHERE id=?", (lid,)).fetchone():
                raise NotFound(lid)
            cur = self.db.execute("INSERT INTO items (list_id, text, pos) VALUES (?,?,?)",
                                  (lid, text, self._next_pos("items", "WHERE list_id=?", (lid,))))
            self.db.commit()
            return cur.lastrowid

    def edit_item(self, iid: int, text: str | None = None, checked: bool | None = None, by: str = "") -> None:
        with self.lock:
            if not self.db.execute("SELECT 1 FROM items WHERE id=?", (iid,)).fetchone():
                raise NotFound(iid)
            if text is not None:
                self.db.execute("UPDATE items SET text=? WHERE id=?", (text, iid))
            if checked is not None:
                self.db.execute("UPDATE items SET checked_by=?, checked_at=? WHERE id=?",
                                (by, time.time(), iid) if checked else ("", None, iid))
            self.db.commit()

    def delete_item(self, iid: int) -> None:
        with self.lock:
            if not self.db.execute("DELETE FROM items WHERE id=?", (iid,)).rowcount:
                raise NotFound(iid)
            self.db.execute("DELETE FROM issues WHERE item_id=?", (iid,))
            self.db.commit()

    def reset_list(self, lid: int) -> None:
        """Unchecks one list (saves nothing: Archive and reset is the one that keeps a record)."""
        with self.lock:
            self.db.execute("UPDATE items SET checked_by='', checked_at=NULL WHERE list_id=?", (lid,))
            self.db.commit()

    def add_issue(self, iid: int, text: str, by: str) -> int:
        with self.lock:
            if not self.db.execute("SELECT 1 FROM items WHERE id=?", (iid,)).fetchone():
                raise NotFound(iid)
            cur = self.db.execute("INSERT INTO issues (item_id, text, by_name, at) VALUES (?,?,?,?)", (iid, text, by, time.time()))
            self.db.commit()
            return cur.lastrowid

    def resolve_issue(self, isid: int, by: str, reopen: bool = False) -> None:
        with self.lock:
            args = ("", None, isid) if reopen else (by, time.time(), isid)
            if not self.db.execute("UPDATE issues SET resolved_by=?, resolved_at=? WHERE id=?", args).rowcount:
                raise NotFound(isid)
            self.db.commit()

    # ------------------------------------------------------------------ archives
    def archive(self, label: str, kind: str, event: str, by: str) -> int:
        """Saves every list, item and issue (and where each battery is) as one snapshot, then unchecks every item and lets go of the
        issues resolved since the last archive (this one recorded them).  Open issues stay open."""
        now = time.time()
        with self.lock:
            last = self.db.execute("SELECT snapshot FROM archives ORDER BY at DESC, id DESC LIMIT 1").fetchone()
            open_before = {i["id"] for i in (json.loads(last["snapshot"]).get("issues", []) if last else []) if i.get("status") != "resolved"}
            lists = self.lists()
            issues = []
            for li in lists:
                for it in li["items"]:
                    for i in it["issues"]:
                        status = "resolved" if i["resolved_at"] else ("open" if i["id"] in open_before else "new")
                        issues.append({"id": i["id"], "list": li["name"], "item": it["text"], "text": i["text"], "by": i["by_name"],
                                       "at": i["at"], "resolved_by": i["resolved_by"], "resolved_at": i["resolved_at"], "status": status})
            snap = {"lists": [{"name": li["name"], "items": [{"text": it["text"], "checked_by": it["checked_by"], "checked_at": it["checked_at"]}
                                                          for it in li["items"]]} for li in lists],
                    "issues": issues,
                    "batteries": [{"id": b["id"], "state": b["state"], "seconds": b["seconds"]} for b in self.batteries(now)]}
            cur = self.db.execute("INSERT INTO archives (label, kind, event, by_name, at, snapshot) VALUES (?,?,?,?,?,?)",
                                  (label, kind, event, by, now, json.dumps(snap)))
            self.db.execute("UPDATE items SET checked_by='', checked_at=NULL")
            self.db.execute("DELETE FROM issues WHERE resolved_at IS NOT NULL")
            self.db.commit()
            return cur.lastrowid

    def archives(self, limit: int = 50, before: float | None = None) -> list[dict]:
        rows = self._all("SELECT * FROM archives WHERE at < ? ORDER BY at DESC, id DESC LIMIT ?", (before or 1e12, limit))
        for r in rows:
            snap = json.loads(r.pop("snapshot"))
            items = [it for li in snap["lists"] for it in li["items"]]
            r["checked"], r["items"] = sum(1 for it in items if it["checked_by"]), len(items)
            r["issues"] = {k: sum(1 for i in snap["issues"] if i["status"] == k) for k in ("new", "open", "resolved")}
        return rows

    def archive_one(self, aid: int) -> dict:
        r = self.db.execute("SELECT * FROM archives WHERE id=?", (aid,)).fetchone()
        if not r:
            raise NotFound(aid)
        out = dict(r)
        out["snapshot"] = json.loads(out["snapshot"])
        return out


# ---------------------------------------------------------------------------------------------------------------- the monitor
LEVELS = {"qm": 1, "ef": 2, "qf": 3, "sf": 4, "f": 5}


def tba_label(m: dict) -> str:
    """The name Nexus and the field use: qm12 -> 'Qualification 12', 2023+ double elimination sf5m1 -> 'Playoff 5', f1m2 -> 'Final 2'."""
    lvl = m.get("comp_level")
    if lvl == "qm":
        return f"Qualification {m.get('match_number')}"
    if lvl == "f":
        return f"Final {m.get('match_number')}"
    if lvl == "sf":
        return f"Playoff {m.get('set_number')}" + (f" (replay {m['match_number']})" if (m.get("match_number") or 1) > 1 else "")
    return f"{lvl}{m.get('set_number')}m{m.get('match_number')}"


def _num(team_key) -> str:
    return str(team_key).replace("frc", "")


def build_monitor(team: int, event: str, tba_matches, rankings, nexus, now: float) -> dict:
    """Our matches (TBA), with results and the next one, its place in the live queue (Nexus) and our rank.  Pure: the tests feed it."""
    me = str(team)
    out = {"event": event, "matches": [], "next": None, "rank": None, "record": None, "queue": None}
    ours = []
    for m in tba_matches or []:
        al = m.get("alliances") or {}
        red, blue = [_num(t) for t in (al.get("red") or {}).get("team_keys", [])], [_num(t) for t in (al.get("blue") or {}).get("team_keys", [])]
        if me not in red + blue:
            continue
        color = "red" if me in red else "blue"
        rs, bs = (al.get("red") or {}).get("score"), (al.get("blue") or {}).get("score")
        played = rs is not None and bs is not None and rs >= 0 and bs >= 0 and m.get("actual_time") is not None
        result = None
        if played:
            us, them = (rs, bs) if color == "red" else (bs, rs)
            result = {"red": rs, "blue": bs, "wlt": "W" if us > them else "L" if us < them else "T"}
        ours.append({"key": m.get("key", ""), "label": tba_label(m), "color": color, "red": red, "blue": blue, "result": result,
                     "time": m.get("actual_time") or m.get("predicted_time") or m.get("time"),
                     "order": (LEVELS.get(m.get("comp_level"), 9), m.get("set_number") or 0, m.get("match_number") or 0)})
    ours.sort(key=lambda x: x["order"])
    for o in ours:
        o.pop("order")
    out["matches"] = ours

    for r in (rankings or {}).get("rankings") or []:
        if _num(r.get("team_key")) == me:
            out["rank"] = r.get("rank")
            rec = r.get("record") or {}
            out["record"] = f"{rec.get('wins', 0)}-{rec.get('losses', 0)}-{rec.get('ties', 0)}"
            out["of"] = len(rankings.get("rankings") or [])

    nx = nexus or {}
    nmatches = nx.get("matches") or []
    on_field = max((i for i, m in enumerate(nmatches) if (m.get("status") or "").lower() == "on field"), default=-1)
    if nmatches:
        out["queue"] = {"now_queuing": nx.get("nowQueuing") or "",
                        "on_field": nmatches[on_field].get("label") if on_field >= 0 else ""}
    nxt = None
    if nmatches:                                                    # Nexus knows the live order: our first match not past the field
        for i, m in enumerate(nmatches):
            teams = [str(t) for t in (m.get("redTeams") or []) + (m.get("blueTeams") or [])]
            if me in teams and i >= on_field and not any(o["label"] == m.get("label") and o["result"] for o in ours):
                times = m.get("times") or {}
                nxt = {"label": m.get("label") or "", "status": m.get("status") or "",
                       "color": "red" if me in [str(t) for t in m.get("redTeams") or []] else "blue",
                       "red": [str(t) for t in m.get("redTeams") or []], "blue": [str(t) for t in m.get("blueTeams") or []],
                       "away": max(i - on_field, 0) if on_field >= 0 else None,
                       "queue_at": (times.get("estimatedQueueTime") or 0) / 1000 or None,
                       "field_at": (times.get("estimatedOnFieldTime") or 0) / 1000 or None,
                       "start_at": (times.get("estimatedStartTime") or 0) / 1000 or None, "source": "nexus"}
                break
    if nxt is None:                                                 # no Nexus: the first of ours without a score
        for o in ours:
            if not o["result"]:
                nxt = {"label": o["label"], "status": "", "color": o["color"], "red": o["red"], "blue": o["blue"], "away": None,
                       "queue_at": None, "field_at": None, "start_at": o["time"], "source": "tba"}
                break
    out["next"] = nxt
    return out


class Feeds:
    """The Blue Alliance and Nexus, asked on the server and kept for CACHE_S: a stale answer is used (and the error shown) while they
    cannot be reached, so the pit screen never goes blank at an event with bad Wi-Fi."""

    def __init__(self, tba_key: str, nexus_key: str, fetch=None) -> None:
        self.tba_key, self.nexus_key = tba_key, nexus_key
        self.fetch = fetch or self._fetch
        self.cache: dict[str, tuple[float, object]] = {}
        self.lock = threading.Lock()

    @staticmethod
    def _fetch(url: str, headers: dict) -> object:
        req = urllib.request.Request(url, headers={**headers, "Accept": "application/json", "User-Agent": "gear2429-pit"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))

    def get(self, kind: str, url: str, headers: dict, errors: list) -> object:
        now = time.time()
        with self.lock:
            hit = self.cache.get(url)
        if hit and now - hit[0] < CACHE_S[kind]:
            return hit[1]
        try:
            data = self.fetch(url, headers)
            with self.lock:
                self.cache[url] = (now, data)
            return data
        except Exception as e:  # noqa - offline, a wrong key, an event that is not on the service: say so, keep what we had
            errors.append(f"{'The Blue Alliance' if kind == 'tba' else 'Nexus'}: {getattr(e, 'code', '') or type(e).__name__}")
            return hit[1] if hit else None

    def monitor(self, team: int, event: str, nexus_event: str) -> dict:
        errors: list[str] = []
        matches = rankings = nexus = None
        if event and self.tba_key:
            h = {"X-TBA-Auth-Key": self.tba_key}
            matches = self.get("tba", f"{TBA}/team/frc{team}/event/{event}/matches/simple", h, errors)
            rankings = self.get("tba", f"{TBA}/event/{event}/rankings", h, errors)
        nev = nexus_event or event
        if nev and self.nexus_key:
            nexus = self.get("nexus", f"{NEXUS}/event/{urllib.parse.quote(nev)}", {"Nexus-Api-Key": self.nexus_key}, errors)
        out = build_monitor(team, event, matches, rankings, nexus, time.time())
        out.update(errors=errors, tba=bool(self.tba_key), nexus=bool(self.nexus_key), nexus_event=nev, at=time.time())
        return out


# ---------------------------------------------------------------------------------------------------------------- the API
def register(app: FastAPI, s, level_of, who, fetch=None) -> PitStore:
    """Adds /api/pit/... to the Gear2429 app.  Gear's own middleware already keeps /api/ to signed-in team members; `who(request)` is
    Gear's name for the person (the team's list when signed in by e-mail)."""
    store = PitStore(s.data_dir)
    feeds = Feeds(getattr(s, "tba_auth_key", ""), getattr(s, "nexus_api_key", ""), fetch)

    def admin(request: Request) -> None:
        if level_of(request) != "admin":
            raise HTTPException(403, "only an admin can add or remove batteries")

    def found(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except NotFound:
            raise HTTPException(404, "not found (someone may have just removed it)")

    def text(body: dict, key: str, limit: int, what: str) -> str:
        v = _text(body.get(key), limit)
        if not v:
            raise HTTPException(400, f"{what}, please")
        return v

    def settings() -> dict:
        return {"event": store.get("event"), "nexus_event": store.get("nexus_event"), "tba": bool(feeds.tba_key), "nexus": bool(feeds.nexus_key),
                "team": s.team}

    @app.get("/api/pit/state")
    def state(request: Request):
        """Everything the pages show but the monitor feed: batteries, checklists, the settings, the last archive."""
        last = store.archives(1)
        return {"me": {"name": who(request), "admin": level_of(request) == "admin"}, "now": time.time(), "paused": store.paused,
                "batteries": store.batteries(), "lists": store.lists(), "settings": settings(), "last_archive": last[0] if last else None,
                "states": [{"key": k, "name": STATE_NAMES[k]} for k in STATES]}

    # ------------------------------------------------------------------ batteries
    @app.post("/api/pit/batteries")
    def add_battery(request: Request, body: dict = Body(...)):
        admin(request)
        bid = _text(body.get("id"), 24)
        if not BATTERY_RE.match(bid):
            raise HTTPException(400, "a battery id is up to 24 letters, digits, spaces, dots, dashes or underscores, like 2026-C")
        try:
            store.add_battery(bid, _text(body.get("note"), 120), who(request))
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {"ok": True}

    @app.delete("/api/pit/batteries/{bid}")
    def remove_battery(bid: str, request: Request):
        admin(request)
        found(store.remove_battery, bid)
        return {"ok": True}

    @app.get("/api/pit/batteries/{bid}")
    def one_battery(bid: str):
        b = found(store.battery, bid)
        return {**b, "log": store.battery_log(b["id"])}

    @app.post("/api/pit/batteries/{bid}/state")
    def battery_state(bid: str, request: Request, body: dict = Body(...)):
        st = str(body.get("state") or "")
        if st not in STATES:
            raise HTTPException(400, "state is one of " + ", ".join(STATES))
        b = found(store.battery, bid)
        return {"moved": store.set_state(b["id"], st, who(request))}

    @app.put("/api/pit/batteries/{bid}/note")
    def battery_note(bid: str, body: dict = Body(...)):
        b = found(store.battery, bid)
        store.set_note(b["id"], _text(body.get("note"), 120))
        return {"ok": True}

    @app.post("/api/pit/timers")
    def timers(body: dict = Body(...)):
        store.pause(bool(body.get("paused")))
        return {"paused": store.paused}

    # ------------------------------------------------------------------ checklists
    @app.post("/api/pit/lists")
    def add_list(body: dict = Body(...)):
        return {"id": store.add_list(text(body, "name", 60, "a name for the list"))}

    @app.put("/api/pit/lists/{lid}")
    def rename_list(lid: int, body: dict = Body(...)):
        found(store.rename_list, lid, text(body, "name", 60, "a name for the list"))
        return {"ok": True}

    @app.delete("/api/pit/lists/{lid}")
    def delete_list(lid: int):
        found(store.delete_list, lid)
        return {"ok": True}

    @app.post("/api/pit/lists/{lid}/reset")
    def reset_list(lid: int):
        store.reset_list(lid)
        return {"ok": True}

    @app.post("/api/pit/lists/{lid}/items")
    def add_item(lid: int, body: dict = Body(...)):
        return {"id": found(store.add_item, lid, text(body, "text", 160, "what to check"))}

    @app.patch("/api/pit/items/{iid}")
    def edit_item(iid: int, request: Request, body: dict = Body(...)):
        t = text(body, "text", 160, "what to check") if "text" in body else None
        checked = bool(body["checked"]) if "checked" in body else None
        found(store.edit_item, iid, t, checked, who(request) if checked else "")
        return {"ok": True}

    @app.delete("/api/pit/items/{iid}")
    def delete_item(iid: int):
        found(store.delete_item, iid)
        return {"ok": True}

    @app.post("/api/pit/items/{iid}/issues")
    def add_issue(iid: int, request: Request, body: dict = Body(...)):
        return {"id": found(store.add_issue, iid, text(body, "text", 300, "what is wrong"), who(request))}

    @app.post("/api/pit/issues/{isid}/resolve")
    def resolve_issue(isid: int, request: Request, body: dict = Body(default={})):
        found(store.resolve_issue, isid, who(request), bool((body or {}).get("reopen")))
        return {"ok": True}

    # ------------------------------------------------------------------ archives
    @app.post("/api/pit/archives")
    def archive(request: Request, body: dict = Body(...)):
        kind = str(body.get("kind") or "match")
        if kind not in KINDS:
            raise HTTPException(400, "kind is match, practice or other")
        label = text(body, "label", 60, "a name for this archive (like Qualification 12)")
        return {"id": store.archive(label, kind, store.get("event") or store.get("nexus_event"), who(request))}

    @app.get("/api/pit/archives")
    def archives(before: float | None = None):
        return {"archives": store.archives(50, before)}

    @app.get("/api/pit/archives/{aid}")
    def archive_one(aid: int):
        return found(store.archive_one, aid)

    # ------------------------------------------------------------------ settings and the monitor
    @app.put("/api/pit/settings")
    def put_settings(body: dict = Body(...)):
        for key in ("event", "nexus_event"):
            if key in body:
                v = _text(body.get(key), 24).lower()
                if not EVENT_RE.match(v):
                    raise HTTPException(400, "an event key is the year and the event's code, like 2026cala")
                store.set(key, v)
        return settings()

    @app.get("/api/pit/monitor")
    def monitor():
        return feeds.monitor(s.team, store.get("event"), store.get("nexus_event"))

    return store

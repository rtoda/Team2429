"""Make2429: the team's own parts (the ones we cut, print or machine) with part numbers and revisions, and the requests to the shop to
make them.  Served by the Gear2429 app at /make (no subdomain of its own).

The ideas come from what FRC teams describe on Chief Delphi (part IDs that Onshape's search can filter, a revision letter on the part
itself, one card per part moving through the shop); the code is our own.

How it is kept (its own database, make.db, next to gear.db, skills.db and pit.db: a problem here can never touch the inventory):
  meta        settings: the season (27 for 2027), the shop's processes (CNC router, 3D print...)
  subsystems  the codes in a part number (INT = Intake), in the order the team lists them
  parts       one row per part number: 27-INT-014, its revision letter (A, B...), name, process, material, quantity on a robot,
              the Onshape link.  The app hands out the numbers, so two people never take the same one; a number is never reused.
  jobs        a request to the shop: make <qty> of a part at the revision it had then; requested -> making -> finishing -> done
              (or on hold, cancelled).  A job whose part has moved on to a newer revision is flagged, so nobody cuts the old one.
  notes       every status change and comment on a job, with who and when: the shared record of what happened.
  files       a part's files (DXF for the CNC router, a PDF drawing, STEP, STL, CAM output...), several per part, each marked
              with the revision the part had when it came, so an old DXF is easy to tell from the current one.  The files
              themselves are in make_files/ next to make.db, under names of the app's own; they are only ever sent as downloads.

Who: anyone signed in to Gear adds parts, asks for them and moves jobs along (students run the shop); deleting a part, changing a
part's number and the settings are for admins.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import urllib.parse
import uuid
from pathlib import Path

from fastapi import Body, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

STATUSES = ("requested", "making", "finishing", "done", "hold", "cancelled")
STATUS_NAMES = {"requested": "Requested", "making": "Making", "finishing": "Finishing", "done": "Done", "hold": "On hold",
                "cancelled": "Cancelled"}
OPEN = ("requested", "making", "finishing", "hold")
PRIORITIES = ("high", "normal", "low")
CODE_RE = re.compile(r"^[A-Z]{2,4}$")
SEASON_RE = re.compile(r"^\d{2}$")
SEED_SUBSYSTEMS = (("DRV", "Drivetrain"), ("INT", "Intake"), ("SHO", "Shooter"), ("ELV", "Elevator"), ("CLM", "Climber"),
                   ("FRM", "Frame & bellypan"), ("ELE", "Electrical"), ("MSC", "Other"))
SEED_PROCESSES = ("CNC router", "Mill", "Lathe", "3D print", "Hand tools")     # our shop's machines (no laser cutter)
# the first starting list, with a laser cutter the shop does not have: a shop still on exactly this list gets the one above
OLD_SEED_PROCESSES = ["CNC router", "Mill", "Lathe", "3D print", "Laser", "Hand tools"]
# the kinds of file a part may carry: cut files, drawings, 3D models, CAM output
FILE_KINDS = (".dxf", ".dwg", ".svg", ".pdf", ".step", ".stp", ".stl", ".3mf", ".obj", ".nc", ".gcode", ".tap", ".png", ".jpg", ".jpeg")

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS subsystems (code TEXT PRIMARY KEY, name TEXT NOT NULL, pos INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS parts (id INTEGER PRIMARY KEY, season TEXT NOT NULL, subsystem TEXT NOT NULL, num INTEGER NOT NULL,
    rev TEXT NOT NULL DEFAULT 'A', name TEXT NOT NULL, process TEXT NOT NULL DEFAULT '', material TEXT NOT NULL DEFAULT '',
    qty INTEGER NOT NULL DEFAULT 1, onshape TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, UNIQUE (season, subsystem, num));
CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, part_id INTEGER NOT NULL, rev TEXT NOT NULL, qty INTEGER NOT NULL,
    need_by TEXT NOT NULL DEFAULT '', priority TEXT NOT NULL DEFAULT 'normal', status TEXT NOT NULL DEFAULT 'requested',
    asked_by TEXT NOT NULL, taken_by TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL, text TEXT NOT NULL, by_name TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS files (id INTEGER PRIMARY KEY, part_id INTEGER NOT NULL, name TEXT NOT NULL, stored TEXT NOT NULL,
    size INTEGER NOT NULL, rev TEXT NOT NULL, by_name TEXT NOT NULL, at REAL NOT NULL);
"""


def _text(v, limit: int) -> str:
    return " ".join(str(v or "").split())[:limit]


def default_season(now: float | None = None) -> str:
    """The season being built for: from August on, next year's (the robot of early 2027 is designed in the fall of 2026)."""
    t = time.localtime(now)
    return f"{(t.tm_year + (1 if t.tm_mon >= 8 else 0)) % 100:02d}"


def next_rev(rev: str) -> str:
    """A, B ... Z, then AA, AB ... (the letter goes on the part, so it stays letters)."""
    if not rev:
        return "A"
    if rev[-1] != "Z":
        return rev[:-1] + chr(ord(rev[-1]) + 1)
    return next_rev(rev[:-1]) + "A" if len(rev) > 1 else "AA"


class NotFound(KeyError):
    pass


# ---------------------------------------------------------------------------------------------------------------- the database
class MakeStore:
    def __init__(self, data_dir: Path) -> None:
        data_dir = Path(data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(data_dir / "make.db", check_same_thread=False)
        self.files_dir = data_dir / "make_files"
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.executescript(SCHEMA)
            if self.get("seeded") != "1":                   # a new shop starts with common codes and processes, which the team edits
                for i, (code, name) in enumerate(SEED_SUBSYSTEMS):
                    self.db.execute("INSERT OR IGNORE INTO subsystems VALUES (?,?,?)", (code, name, i))
                self.db.execute("INSERT OR REPLACE INTO meta VALUES ('processes', ?)", (json.dumps(SEED_PROCESSES),))
                self.db.execute("INSERT OR REPLACE INTO meta VALUES ('seeded', '1')")
                self.db.commit()
            if self.processes == OLD_SEED_PROCESSES:        # untouched since the first version: drop the laser (a list a mentor edited stays)
                self.db.execute("INSERT OR REPLACE INTO meta VALUES ('processes', ?)", (json.dumps(SEED_PROCESSES),))
                self.db.commit()

    def _all(self, sql: str, args=()) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def get(self, key: str, default: str = "") -> str:
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set(self, key: str, value: str) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, value))
            self.db.commit()

    # ------------------------------------------------------------------ settings
    @property
    def season(self) -> str:
        return self.get("season") or default_season()

    @property
    def processes(self) -> list[str]:
        return json.loads(self.get("processes", "[]"))

    def subsystems(self) -> list[dict]:
        return self._all("SELECT code, name FROM subsystems ORDER BY pos, code")

    def set_subsystem(self, code: str, name: str) -> None:
        with self.lock:
            if self.db.execute("SELECT 1 FROM subsystems WHERE code=?", (code,)).fetchone():
                self.db.execute("UPDATE subsystems SET name=? WHERE code=?", (name, code))
            else:
                pos = self.db.execute("SELECT COALESCE(MAX(pos), -1) + 1 FROM subsystems").fetchone()[0]
                self.db.execute("INSERT INTO subsystems VALUES (?,?,?)", (code, name, pos))
            self.db.commit()

    def remove_subsystem(self, code: str) -> None:
        with self.lock:
            if self.db.execute("SELECT 1 FROM parts WHERE subsystem=?", (code,)).fetchone():
                raise ValueError(f"parts are numbered under {code}: it stays")
            self.db.execute("DELETE FROM subsystems WHERE code=?", (code,))
            self.db.commit()

    # ------------------------------------------------------------------ parts
    @staticmethod
    def _pid(p: dict) -> dict:
        p["pid"] = f"{p['season']}-{p['subsystem']}-{p['num']:03d}"
        return p

    def parts(self) -> list[dict]:
        rows = self._all("""SELECT p.*, (SELECT COUNT(*) FROM jobs j WHERE j.part_id=p.id AND j.status IN ('requested','making','finishing','hold'))
                            AS open_jobs, (SELECT COUNT(*) FROM files f WHERE f.part_id=p.id) AS n_files
                            FROM parts p ORDER BY p.season DESC, p.subsystem, p.num""")
        return [self._pid(p) for p in rows]

    def part(self, part_id: int) -> dict:
        r = self.db.execute("SELECT * FROM parts WHERE id=?", (part_id,)).fetchone()
        if not r:
            raise NotFound(part_id)
        return self._pid(dict(r))

    def add_part(self, by: str, subsystem: str, name: str, **kw) -> dict:
        now = time.time()
        with self.lock:
            if not self.db.execute("SELECT 1 FROM subsystems WHERE code=?", (subsystem,)).fetchone():
                raise ValueError(f"no subsystem {subsystem}")
            season = self.season
            # the next free number in this season and subsystem; a deleted part's number is never handed out again
            top = max(int(self.get(f"top:{season}:{subsystem}", "0")),
                      self.db.execute("SELECT COALESCE(MAX(num), 0) FROM parts WHERE season=? AND subsystem=?", (season, subsystem)).fetchone()[0])
            num = top + 1
            if num > 999:
                raise ValueError(f"{season}-{subsystem} has used all 999 numbers")
            cur = self.db.execute("""INSERT INTO parts (season, subsystem, num, name, process, material, qty, onshape, notes, created_by, created, updated)
                                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (season, subsystem, num, name, kw.get("process", ""), kw.get("material", ""),
                                                                         kw.get("qty", 1), kw.get("onshape", ""), kw.get("notes", ""), by, now, now))
            self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (f"top:{season}:{subsystem}", str(num)))
            self.db.commit()
            return self.part(cur.lastrowid)

    def update_part(self, part_id: int, **kw) -> None:
        self.part(part_id)
        cols = {k: v for k, v in kw.items() if k in ("name", "process", "material", "qty", "onshape", "notes", "rev")}
        if not cols:
            return
        with self.lock:
            self.db.execute(f"UPDATE parts SET {', '.join(k + '=?' for k in cols)}, updated=? WHERE id=?", (*cols.values(), time.time(), part_id))
            self.db.commit()

    def bump_rev(self, part_id: int, by: str, why: str) -> str:
        """The part changed after it was released: its next letter.  Open jobs at the old letter get a note saying so."""
        p = self.part(part_id)
        rev = next_rev(p["rev"])
        now = time.time()
        with self.lock:
            self.db.execute("UPDATE parts SET rev=?, updated=? WHERE id=?", (rev, now, part_id))
            for j in self._all("SELECT id FROM jobs WHERE part_id=? AND status IN ('requested','making','finishing','hold')", (part_id,)):
                self.db.execute("INSERT INTO notes (job_id, text, by_name, at) VALUES (?,?,?,?)",
                                (j["id"], f"CAD changed: the part is now rev {rev}" + (f" ({why})" if why else ""), by, now))
            self.db.commit()
        return rev

    def delete_part(self, part_id: int) -> None:
        self.part(part_id)
        with self.lock:
            ids = [r["id"] for r in self._all("SELECT id FROM jobs WHERE part_id=?", (part_id,))]
            self.db.executemany("DELETE FROM notes WHERE job_id=?", [(i,) for i in ids])
            self.db.execute("DELETE FROM jobs WHERE part_id=?", (part_id,))
            for f in self._all("SELECT stored FROM files WHERE part_id=?", (part_id,)):
                (self.files_dir / f["stored"]).unlink(missing_ok=True)
            self.db.execute("DELETE FROM files WHERE part_id=?", (part_id,))
            self.db.execute("DELETE FROM parts WHERE id=?", (part_id,))
            self.db.commit()

    # ------------------------------------------------------------------ a part's files
    def files(self, part_id: int) -> list[dict]:
        return self._all("SELECT id, part_id, name, size, rev, by_name, at FROM files WHERE part_id=? ORDER BY at DESC", (part_id,))

    def file(self, file_id: int) -> dict:
        r = self.db.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
        if not r:
            raise NotFound(file_id)
        return dict(r)

    def add_file(self, part_id: int, name: str, data: bytes, by: str) -> int:
        """Kept under a name of our own (the extension kept, so the download is the right kind); the name people gave it is kept to
        show and to download as."""
        p = self.part(part_id)
        ext = Path(name).suffix.lower()
        stored = f"{uuid.uuid4().hex}{ext}"
        self.files_dir.mkdir(parents=True, exist_ok=True)
        (self.files_dir / stored).write_bytes(data)
        with self.lock:
            cur = self.db.execute("INSERT INTO files (part_id, name, stored, size, rev, by_name, at) VALUES (?,?,?,?,?,?,?)",
                                  (part_id, name, stored, len(data), p["rev"], by, time.time()))
            self.db.commit()
            return cur.lastrowid

    def delete_file(self, file_id: int) -> None:
        f = self.file(file_id)
        with self.lock:
            self.db.execute("DELETE FROM files WHERE id=?", (file_id,))
            self.db.commit()
        (self.files_dir / f["stored"]).unlink(missing_ok=True)

    def all_files(self):
        """(the path in an export zip, the file on disk) for every part's file: make_files/27-INT-014/side_plate.dxf"""
        for f in self._all("SELECT f.id, f.name, f.stored, p.season, p.subsystem, p.num FROM files f JOIN parts p ON p.id=f.part_id"):
            path = self.files_dir / f["stored"]
            if path.exists():
                yield f"make_files/{f['season']}-{f['subsystem']}-{f['num']:03d}/{f['id']}_{f['name']}", path

    # ------------------------------------------------------------------ jobs (requests to the shop)
    def jobs(self, done_days: float = 14) -> list[dict]:
        """Every open job, and the ones done or cancelled in the last two weeks; each with its part and whether the part moved on."""
        since = time.time() - done_days * 86400
        rows = self._all("""SELECT j.*, p.season, p.subsystem, p.num, p.name, p.process, p.material, p.onshape, p.rev AS part_rev,
                            (SELECT COUNT(*) FROM notes n WHERE n.job_id=j.id) AS n_notes,
                            (SELECT COUNT(*) FROM files f WHERE f.part_id=j.part_id) AS n_files
                            FROM jobs j JOIN parts p ON p.id=j.part_id
                            WHERE j.status IN ('requested','making','finishing','hold') OR j.updated>=? ORDER BY j.created""", (since,))
        for j in rows:
            self._pid(j)
            j["stale"] = j["rev"] != j["part_rev"] and j["status"] in OPEN
        return rows

    def job(self, job_id: int) -> dict:
        j = next((x for x in self.jobs(done_days=1e6) if x["id"] == job_id), None)
        if not j:
            raise NotFound(job_id)
        j["notes"] = self._all("SELECT * FROM notes WHERE job_id=? ORDER BY at", (job_id,))
        j["files"] = self.files(j["part_id"])
        return j

    def add_job(self, part_id: int, by: str, qty: int, need_by: str = "", priority: str = "normal", note: str = "") -> int:
        p = self.part(part_id)
        now = time.time()
        with self.lock:
            cur = self.db.execute("""INSERT INTO jobs (part_id, rev, qty, need_by, priority, status, asked_by, note, created, updated)
                                     VALUES (?,?,?,?,?,'requested',?,?,?,?)""", (part_id, p["rev"], qty, need_by, priority, by, note, now, now))
            self.db.commit()
            return cur.lastrowid

    def update_job(self, job_id: int, by: str, **kw) -> None:
        j = self.job(job_id)
        cols = {k: v for k, v in kw.items() if k in ("status", "taken_by", "qty", "need_by", "priority", "note", "rev")}
        if not cols:
            return
        now = time.time()
        with self.lock:
            self.db.execute(f"UPDATE jobs SET {', '.join(k + '=?' for k in cols)}, updated=? WHERE id=?", (*cols.values(), now, job_id))
            said = []
            if "status" in cols and cols["status"] != j["status"]:
                said.append(f"{STATUS_NAMES[j['status']]} → {STATUS_NAMES[cols['status']]}")
            if "taken_by" in cols and cols["taken_by"] != j["taken_by"]:
                said.append(f"taken by {cols['taken_by']}" if cols["taken_by"] else "nobody has it now")
            if "rev" in cols and cols["rev"] != j["rev"]:
                said.append(f"now for rev {cols['rev']}")
            for k, label in (("qty", "quantity"), ("need_by", "needed by"), ("priority", "priority")):
                if k in cols and cols[k] != j[k]:
                    said.append(f"{label} {cols[k] or '–'}")
            if said:
                self.db.execute("INSERT INTO notes (job_id, text, by_name, at) VALUES (?,?,?,?)", (job_id, "; ".join(said), by, now))
            self.db.commit()

    def add_note(self, job_id: int, text: str, by: str) -> None:
        self.job(job_id)
        now = time.time()
        with self.lock:
            self.db.execute("INSERT INTO notes (job_id, text, by_name, at) VALUES (?,?,?,?)", (job_id, text, by, now))
            self.db.execute("UPDATE jobs SET updated=? WHERE id=?", (now, job_id))
            self.db.commit()


# ---------------------------------------------------------------------------------------------------------------- the routes
def register(app: FastAPI, s, level_of, who) -> MakeStore:
    """Adds /api/make/... to the Gear2429 app.  Gear's own middleware already keeps /api/ to signed-in team members."""
    store = MakeStore(s.data_dir)

    def admin(request: Request, what: str) -> None:
        if level_of(request) != "admin":
            raise HTTPException(403, f"only an admin can {what}")

    def found(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except NotFound:
            raise HTTPException(404, "not found (someone may have just removed it)")

    def need(body: dict, key: str, limit: int, what: str) -> str:
        v = _text(body.get(key), limit)
        if not v:
            raise HTTPException(400, f"{what}, please")
        return v

    def qty(v, what="quantity") -> int:
        try:
            n = int(v)
        except (TypeError, ValueError):
            raise HTTPException(400, f"{what}: a whole number")
        if not 1 <= n <= 999:
            raise HTTPException(400, f"{what}: 1 to 999")
        return n

    def link(v) -> str:
        u = str(v or "").strip()[:500]
        if u and not re.match(r"^https://[^\s<>\"']+$", u):
            raise HTTPException(400, "the Onshape link starts with https://")
        return u

    def date(v) -> str:
        d = str(v or "").strip()
        if d and not re.match(r"^\d{4}-\d{2}-\d{2}$", d):
            raise HTTPException(400, "needed by: a date")
        return d

    def part_fields(body: dict) -> dict:
        out = {}
        if "name" in body:
            out["name"] = need(body, "name", 80, "what the part is")
        if "process" in body:
            out["process"] = _text(body["process"], 40)
        if "material" in body:
            out["material"] = _text(body["material"], 40)
        if "qty" in body:
            out["qty"] = qty(body["qty"], "how many on a robot")
        if "onshape" in body:
            out["onshape"] = link(body["onshape"])
        if "notes" in body:
            out["notes"] = _text(body["notes"], 500)
        return out

    @app.get("/api/make/state")
    def state(request: Request):
        """Everything the pages show: the settings, every part, the open jobs and the recently finished ones."""
        return {"me": {"name": who(request), "admin": level_of(request) == "admin"}, "season": store.season,
                "subsystems": store.subsystems(), "processes": store.processes, "parts": store.parts(), "jobs": store.jobs(),
                "statuses": [{"key": k, "name": STATUS_NAMES[k]} for k in STATUSES], "now": time.time()}

    # ------------------------------------------------------------------ parts
    @app.post("/api/make/parts")
    def add_part(request: Request, body: dict = Body(...)):
        code = _text(body.get("subsystem"), 4).upper()
        fields = part_fields({"name": body.get("name"), **{k: v for k, v in body.items() if k in ("process", "material", "qty", "onshape", "notes")}})
        try:
            return store.add_part(who(request), code, **fields)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/make/parts/{part_id}")
    def one_part(part_id: int):
        p = found(store.part, part_id)
        return {**p, "jobs": [j for j in store.jobs(done_days=1e6) if j["part_id"] == part_id], "files": store.files(part_id)}

    # ------------------------------------------------------------------ a part's files (DXF, drawings, models)
    @app.post("/api/make/parts/{part_id}/files")
    async def upload(part_id: int, request: Request, files: list[UploadFile] = File(...)):
        found(store.part, part_id)
        limit = s.max_upload_mb * 1024 * 1024
        got = []
        for f in files:                                     # every file is checked before any is kept
            name = re.sub(r"[\x00-\x1f\\/:*?\"<>|]", "_", Path(f.filename or "").name).strip()[:120]
            if Path(name).suffix.lower() not in FILE_KINDS:
                raise HTTPException(400, f"{name or 'that file'}: a part takes {', '.join(k[1:].upper() for k in FILE_KINDS)} files")
            data = await f.read(limit + 1)
            if len(data) > limit:
                raise HTTPException(413, f"{name} is over {s.max_upload_mb} MB")
            if not data:
                raise HTTPException(400, f"{name} is empty")
            got.append((name, data))
        by = who(request)
        return {"ids": [store.add_file(part_id, name, data, by) for name, data in got]}

    @app.get("/api/make/files/{file_id}")
    def download(file_id: int):
        """Always a download (never shown in the browser: an SVG or PDF from anyone stays a file)."""
        f = found(store.file, file_id)
        path = store.files_dir / f["stored"]
        if not path.exists():
            raise HTTPException(404, "the file is gone from the server")
        ascii_name = re.sub(r"[^A-Za-z0-9._-]", "_", f["name"])
        return FileResponse(path, media_type="application/octet-stream", headers={
            "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(f['name'])}",
            "X-Content-Type-Options": "nosniff"})

    @app.delete("/api/make/files/{file_id}")
    def delete_file(file_id: int, request: Request):
        f = found(store.file, file_id)
        if level_of(request) != "admin" and f["by_name"] != who(request):
            raise HTTPException(403, "only the person who added it or an admin can remove a file")
        store.delete_file(file_id)
        return {"ok": True}

    @app.patch("/api/make/parts/{part_id}")
    def edit_part(part_id: int, request: Request, body: dict = Body(...)):
        fields = part_fields(body)
        if "rev" in body:                                   # setting the letter by hand: an admin fixing a mistake
            admin(request, "set a revision letter by hand (use New revision)")
            rev = _text(body["rev"], 3).upper()
            if not re.match(r"^[A-Z]{1,3}$", rev):
                raise HTTPException(400, "a revision is letters: A, B, C...")
            fields["rev"] = rev
        found(store.update_part, part_id, **fields)
        return {"ok": True}

    @app.post("/api/make/parts/{part_id}/rev")
    def new_rev(part_id: int, request: Request, body: dict = Body(default={})):
        return {"rev": found(store.bump_rev, part_id, who(request), _text(body.get("why"), 200))}

    @app.delete("/api/make/parts/{part_id}")
    def delete_part(part_id: int, request: Request):
        admin(request, "delete a part")
        found(store.delete_part, part_id)
        return {"ok": True}

    # ------------------------------------------------------------------ jobs
    @app.post("/api/make/jobs")
    def add_job(request: Request, body: dict = Body(...)):
        pr = str(body.get("priority") or "normal")
        if pr not in PRIORITIES:
            raise HTTPException(400, "priority: high, normal or low")
        try:
            pid = int(body.get("part_id"))
        except (TypeError, ValueError):
            raise HTTPException(400, "which part?")
        jid = found(store.add_job, pid, who(request), qty(body.get("qty", 1)), date(body.get("need_by")), pr, _text(body.get("note"), 500))
        return {"id": jid}

    @app.get("/api/make/jobs/{job_id}")
    def one_job(job_id: int):
        return found(store.job, job_id)

    @app.patch("/api/make/jobs/{job_id}")
    def edit_job(job_id: int, request: Request, body: dict = Body(...)):
        kw = {}
        if "status" in body:
            if body["status"] not in STATUSES:
                raise HTTPException(400, "unknown status")
            kw["status"] = body["status"]
        if "take" in body:                                  # "I'll make it" / "let it go": the job is the signed-in person's
            kw["taken_by"] = who(request) if body["take"] else ""
        if "qty" in body:
            kw["qty"] = qty(body["qty"])
        if "need_by" in body:
            kw["need_by"] = date(body["need_by"])
        if "priority" in body:
            if body["priority"] not in PRIORITIES:
                raise HTTPException(400, "priority: high, normal or low")
            kw["priority"] = body["priority"]
        if "note" in body:
            kw["note"] = _text(body["note"], 500)
        if body.get("current_rev"):                         # the part moved on and the job should follow it
            kw["rev"] = found(store.part, found(store.job, job_id)["part_id"])["rev"]
        found(store.update_job, job_id, who(request), **kw)
        return {"ok": True}

    @app.post("/api/make/jobs/{job_id}/notes")
    def add_note(job_id: int, request: Request, body: dict = Body(...)):
        found(store.add_note, job_id, need(body, "text", 500, "a comment"), who(request))
        return {"ok": True}

    # ------------------------------------------------------------------ settings (admins)
    @app.put("/api/make/settings")
    def settings(request: Request, body: dict = Body(...)):
        admin(request, "change the settings")
        if "season" in body:
            season = _text(body["season"], 10)
            if not SEASON_RE.match(season):
                raise HTTPException(400, "the season is two digits: 27 for 2027")
            store.set("season", season)
        if "processes" in body:
            procs = [p for p in (_text(x, 40) for x in (body["processes"] or [])) if p][:30]
            if not procs:
                raise HTTPException(400, "at least one process")
            store.set("processes", json.dumps(list(dict.fromkeys(procs))))
        return {"ok": True}

    @app.put("/api/make/subsystems/{code}")
    def put_subsystem(code: str, request: Request, body: dict = Body(...)):
        admin(request, "change the subsystem codes")
        code = code.upper()
        if not CODE_RE.match(code):
            raise HTTPException(400, "a subsystem code is 2 to 4 letters, like INT")
        store.set_subsystem(code, need(body, "name", 40, "the subsystem's name"))
        return {"ok": True}

    @app.delete("/api/make/subsystems/{code}")
    def delete_subsystem(code: str, request: Request):
        admin(request, "change the subsystem codes")
        try:
            store.remove_subsystem(code.upper())
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {"ok": True}

    return store

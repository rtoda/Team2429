"""Skill2429: each student's skills as trees that mentors sign off, served by the Gear2429 app at /skills (no subdomain of its own).

The idea follows Gearbox's Skill Tree (frcgearbox.com, by FRC 1648); the code here is our own, and only the tree file's layout
("format": "gearbox-skill-trees", version 1) is kept the same, so teams can pass tree files to each other.

How it is kept (its own database, skills.db, next to gear.db: a problem here can never touch the inventory):
  meta      'set' = the team's whole tree set as one JSON document, 'rev' = a counter that goes up with every save
  people    everyone who has opened the page (or was added by a mentor): id (the sign-in e-mail), name, hidden
  progress  one row per person per started skill: 'in-progress' or 'complete', who set it and when
  log       every change to progress, for the record

A tree set: trees -> categories -> skills, each named by a key.  A skill opens when the skills it requires (same category) are
complete, a category when the categories it requires (same tree) are, a tree when the one tree it requires is.  The page works
that out; the server only stores what mentors set, so a mentor can sign off a later skill directly.

Who: anyone signed in sees the trees and everyone's progress.  Mentors (Gear's admins, plus SKILL_MENTOR_EMAILS) sign off, edit
the trees and manage the list of people.  Students are the people who are not mentors.
"""
from __future__ import annotations

import csv
import hmac
import io
import json
import re
import secrets
import sqlite3
import threading
import time
import urllib.parse
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import Response

from .cf_access import email_set

FORMAT, VERSION = "gearbox-skill-trees", 1
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
STATUSES = ("in-progress", "complete")
SEED = Path(__file__).parent / "seed" / "skill_trees_2429.json"
MAX_TREES, MAX_CATS, MAX_SKILLS = 30, 30, 60          # per set, per tree, per category

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS people (id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', mentor INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0, added REAL NOT NULL, seen REAL);
CREATE TABLE IF NOT EXISTS progress (person TEXT NOT NULL, skill TEXT NOT NULL, status TEXT NOT NULL, by_id TEXT NOT NULL,
    by_name TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (person, skill));
CREATE TABLE IF NOT EXISTS requests (person TEXT NOT NULL, skill TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (person, skill));
CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY, person TEXT NOT NULL, skill TEXT NOT NULL, status TEXT NOT NULL,
    by_id TEXT NOT NULL, by_name TEXT NOT NULL, at REAL NOT NULL);
"""


# ---------------------------------------------------------------------------------------------------------------- the tree file
def _text(v, limit: int) -> str:
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()[:limit]


def _keys(v) -> list[str]:
    if v in (None, ""):
        return []
    return [str(x) for x in (v if isinstance(v, list) else [v])]


def _loop(graph: dict[str, list[str]]) -> str:
    """The key of something that (through what it requires) ends up requiring itself, or ""."""
    state: dict[str, int] = {}

    def visit(k: str) -> bool:
        if state.get(k) == 1:
            return True
        if state.get(k) == 2:
            return False
        state[k] = 1
        if any(visit(n) for n in graph.get(k, [])):
            return True
        state[k] = 2
        return False
    return next((k for k in graph if visit(k)), "")


def parse_set(doc) -> tuple[dict, list[str]]:
    """A tree file checked and tidied: (the set, the problems in words a mentor can act on).  With problems, the set is not used."""
    bad: list[str] = []
    if not isinstance(doc, dict) or not isinstance(doc.get("trees"), list):
        return {}, ['This is not a skill-tree file: it needs "trees": [ ... ] at the top.']
    if doc.get("format") not in (None, FORMAT):
        bad.append(f'"format" is {doc.get("format")!r}; a skill-tree file says "{FORMAT}".')
    out = {"format": FORMAT, "version": VERSION, "name": _text(doc.get("name"), 80) or "Skill trees", "trees": []}
    if len(doc["trees"]) > MAX_TREES:
        bad.append(f"More than {MAX_TREES} trees.")
    tree_keys, skill_keys = set(), set()
    for ti, t in enumerate(doc["trees"][:MAX_TREES], 1):
        if not isinstance(t, dict):
            bad.append(f"Tree {ti} is not an object."); continue
        tk, tname = str(t.get("key", "")), _text(t.get("name"), 60)
        where = f'Tree "{tname or tk or ti}"'
        if not KEY_RE.match(tk):
            bad.append(f"{where}: its key must be 1-40 letters, digits, - or _.")
        elif tk in tree_keys:
            bad.append(f'{where}: the key "{tk}" is used by two trees.')
        tree_keys.add(tk)
        if not tname:
            bad.append(f"{where}: it needs a name.")
        req = t.get("requires")
        tree = {"key": tk, "name": tname, "icon": _text(t.get("icon"), 8), "subtitle": _text(t.get("subtitle"), 120),
                "requires": str(req) if req not in (None, "", []) else None, "categories": []}
        cats = t.get("categories") if isinstance(t.get("categories"), list) else []
        if len(cats) > MAX_CATS:
            bad.append(f"{where}: more than {MAX_CATS} categories.")
        cat_keys, cat_graph = set(), {}
        for ci, c in enumerate(cats[:MAX_CATS], 1):
            if not isinstance(c, dict):
                bad.append(f"{where}: category {ci} is not an object."); continue
            ck, cname = str(c.get("key", "")), _text(c.get("name"), 60)
            cwhere = f'{where}, category "{cname or ck or ci}"'
            if not KEY_RE.match(ck):
                bad.append(f"{cwhere}: its key must be 1-40 letters, digits, - or _.")
            elif ck in cat_keys:
                bad.append(f'{cwhere}: the key "{ck}" is used by two categories of this tree.')
            cat_keys.add(ck)
            if not cname:
                bad.append(f"{cwhere}: it needs a name.")
            cat = {"key": ck, "name": cname, "requires": _keys(c.get("requires")), "skills": []}
            cat_graph[ck] = cat["requires"]
            skills = c.get("skills") if isinstance(c.get("skills"), list) else []
            if len(skills) > MAX_SKILLS:
                bad.append(f"{cwhere}: more than {MAX_SKILLS} skills.")
            mine, graph = set(), {}
            for si, k in enumerate(skills[:MAX_SKILLS], 1):
                if not isinstance(k, dict):
                    bad.append(f"{cwhere}: skill {si} is not an object."); continue
                sk, sname = str(k.get("key", "")), _text(k.get("name"), 80)
                swhere = f'{cwhere}, skill "{sname or sk or si}"'
                if not KEY_RE.match(sk):
                    bad.append(f"{swhere}: its key must be 1-40 letters, digits, - or _.")
                elif sk in skill_keys:
                    bad.append(f'{swhere}: the key "{sk}" is used by two skills (skill keys are unique in the whole file).')
                skill_keys.add(sk); mine.add(sk)
                if not sname:
                    bad.append(f"{swhere}: it needs a name.")
                skill = {"key": sk, "name": sname, "summary": _text(k.get("summary"), 120),
                         "description": str(k.get("description") or "").strip()[:1500], "requires": _keys(k.get("requires"))}
                graph[sk] = skill["requires"]
                cat["skills"].append(skill)
            for sk, reqs in graph.items():
                for r in reqs:
                    if r not in mine:
                        bad.append(f'{cwhere}: skill "{sk}" requires "{r}", which is not a skill of this category.')
            if (k := _loop({a: [r for r in b if r in mine] for a, b in graph.items()})):
                bad.append(f'{cwhere}: skill "{k}" ends up requiring itself.')
            tree["categories"].append(cat)
        for ck, reqs in cat_graph.items():
            for r in reqs:
                if r not in cat_keys:
                    bad.append(f'{where}: category "{ck}" requires "{r}", which is not a category of this tree.')
        if (k := _loop({a: [r for r in b if r in cat_keys] for a, b in cat_graph.items()})):
            bad.append(f'{where}: category "{k}" ends up requiring itself.')
        out["trees"].append(tree)
    for t in out["trees"]:
        if t["requires"] and t["requires"] not in tree_keys:
            bad.append(f'Tree "{t["name"]}" requires the tree "{t["requires"]}", which is not in the file.')
    if (k := _loop({t["key"]: [t["requires"]] if t["requires"] in tree_keys else [] for t in out["trees"]})):
        bad.append(f'Tree "{k}" ends up requiring itself.')
    return out, bad[:40]


# ---------------------------------------------------------------------------------------------------------------- names
SLACK_RE = re.compile(r"^[\w .'-]{1,80}$")        # a Slack display name: spaces are fine
PERSON_COLS = {"first": "TEXT NOT NULL DEFAULT ''", "last": "TEXT NOT NULL DEFAULT ''", "slack": "TEXT NOT NULL DEFAULT ''",
               "phone": "TEXT NOT NULL DEFAULT ''", "leader": "INTEGER NOT NULL DEFAULT 0", "role": "TEXT NOT NULL DEFAULT ''",
               "adult": "INTEGER NOT NULL DEFAULT 0",
               "interest": "TEXT NOT NULL DEFAULT ''",
               "signs": "TEXT NOT NULL DEFAULT '[]'"}   # signs: the tree keys a student leader may sign off (a JSON list)   # adult: listed with the mentors (signing off is still the .env lists)


def split_name(name: str, last_now: str = "") -> tuple[str, str]:
    """"Ana R" -> ("Ana", "R").  A last name already on the list that starts with the same letter is kept ("R" for "Rodriguez")."""
    parts = _text(name, 40).split(" ")
    if len(parts) < 2:
        return parts[0], ""
    first, last = " ".join(parts[:-1]), parts[-1].rstrip(".")
    if last_now and len(last) == 1 and last_now[:1].lower() == last.lower():
        last = last_now
    return first, last


def stand_in(pid: str) -> str:
    """A name for an e-mail nobody has named yet: "ana.rodriguez@..." -> "Ana R"; "arodriguez27@..." -> "Arodriguez".  Pages show
    names, never other people's e-mail addresses.  The other sites' roster.py has the same function: keep the two the same."""
    parts = [p for p in re.split(r"[._+-]+", re.sub(r"\d+", "", (pid or "").split("@")[0])) if p]
    if not parts:
        return "Someone"
    first = parts[0][:1].upper() + parts[0][1:].lower()
    return f"{first} {parts[-1][:1].upper()}" if len(parts) > 1 else first


def short_name(first: str, last: str) -> str:
    """What every team site shows: the first name and the last name's initial ("Ana R")."""
    return f"{first} {last[:1].upper()}".strip() if last else first


def clean_slack(v) -> str:
    v = " ".join(str(v or "").lstrip().lstrip("@").split())          # the Slack display name; runs of spaces become one
    if v and not SLACK_RE.match(v):
        raise HTTPException(400, "a Slack name is letters, digits, spaces, dots, - and ' (as it shows in Slack)")
    return v


INTEREST_MAX = 30


def clean_interest(v) -> str:
    """What someone is into (robot programming, CAD, outreach...): one short line, INTEREST_MAX characters."""
    v = re.sub(r"\s+", " ", str(v or "")).strip()
    if len(v) > INTEREST_MAX:
        raise HTTPException(400, f"an interest is {INTEREST_MAX} characters at most (yours is {len(v)})")
    return v


def skills_of(tree_set: dict) -> dict[str, dict]:
    """Every skill by key, with where it is."""
    return {k["key"]: {"name": k["name"], "tree": t["name"], "category": c["name"]}
            for t in tree_set.get("trees", []) for c in t["categories"] for k in c["skills"]}


# ---------------------------------------------------------------------------------------------------------------- the database
class SkillStore:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(data_dir / "skills.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self._names: dict[str, tuple[str, float, bool]] = {}
        with self.lock:
            self.db.execute("PRAGMA journal_mode = WAL")
            self.db.executescript(SCHEMA)
            have = {r[1] for r in self.db.execute("PRAGMA table_info(people)")}
            for col, decl in PERSON_COLS.items():
                if col not in have:
                    self.db.execute(f"ALTER TABLE people ADD COLUMN {col} {decl}")
            self.db.execute("UPDATE people SET phone='' WHERE phone<>''")      # the roster keeps no phone numbers: old ones are wiped
            for r in self.db.execute("SELECT id, name FROM people WHERE first=''").fetchall():
                if "@" in r["id"] and r["name"] in ("", r["id"].split("@")[0]):    # the old stand-in was the e-mail before the @
                    self.db.execute("UPDATE people SET name=? WHERE id=?", (stand_in(r["id"]), r["id"]))
                elif r["name"] and r["name"] != stand_in(r["id"]):                  # a name someone chose, not the e-mail's stand-in
                    self.db.execute("UPDATE people SET first=?, last=? WHERE id=?", (*split_name(r["name"]), r["id"]))
            if not self.db.execute("SELECT 1 FROM meta WHERE key='alias'").fetchone():   # the secret behind alias()
                self.db.execute("INSERT INTO meta VALUES ('alias', ?)", (secrets.token_hex(16),))
            if not self.db.execute("SELECT 1 FROM meta WHERE key='set'").fetchone():      # a new team starts on our starter trees
                seed, problems = parse_set(json.loads(SEED.read_text(encoding="utf-8")))
                if problems:
                    raise RuntimeError("the bundled skill trees do not check out: " + "; ".join(problems))
                self.db.execute("INSERT INTO meta VALUES ('set', ?)", (json.dumps(seed),))
                self.db.execute("INSERT INTO meta VALUES ('rev', '1')")
            self.db.commit()

    def alias(self, pid: str) -> str:
        """What a student's page calls a person instead of their e-mail: the same for the same person, and it cannot be turned back
        into the address without the secret kept in this database."""
        if not hasattr(self, "_alias_key"):
            self._alias_key = self._all("SELECT value FROM meta WHERE key='alias'")[0]["value"].encode()
        return "p" + hmac.new(self._alias_key, pid.encode(), "sha256").hexdigest()[:12]

    def _all(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    # ---- the tree set
    def tree_set(self) -> tuple[int, dict]:
        m = {r["key"]: r["value"] for r in self._all("SELECT * FROM meta")}
        return int(m["rev"]), json.loads(m["set"])

    def preview(self, new: dict) -> dict:
        """What saving this set would do: what is new, what goes, and whose progress goes with it."""
        _, old = self.tree_set()
        was, now = skills_of(old), skills_of(new)
        gone = [k for k in was if k not in now]
        lost = []
        if gone:
            names = {p["id"]: p["name"] or p["id"] for p in self._all("SELECT id, name FROM people")}
            for k in gone:
                rows = self._all("SELECT person FROM progress WHERE skill=?", (k,))
                if rows:
                    lost.append({"skill": was[k]["name"], "people": sorted(names.get(r["person"], r["person"]) for r in rows)})
        return {"added": [now[k]["name"] for k in now if k not in was], "removed": [was[k]["name"] for k in gone],
                "renamed": [f'{was[k]["name"]} → {now[k]["name"]}' for k in now if k in was and was[k]["name"] != now[k]["name"]],
                "lost": lost, "trees": len(new["trees"]), "skills": len(now)}

    def save_set(self, new: dict, rev: int) -> int:
        with self.lock:
            cur, _ = self.tree_set()
            if rev != cur:
                raise HTTPException(409, "someone else saved the trees while you were editing: reload, then make your changes again")
            keep = set(skills_of(new))
            for r in self._all("SELECT DISTINCT skill FROM progress"):
                if r["skill"] not in keep:                      # a skill that is gone takes its sign-offs with it (the log keeps them)
                    self.db.execute("DELETE FROM progress WHERE skill=?", (r["skill"],))
            for r in self._all("SELECT DISTINCT skill FROM requests"):
                if r["skill"] not in keep:
                    self.db.execute("DELETE FROM requests WHERE skill=?", (r["skill"],))
            self.db.execute("UPDATE meta SET value=? WHERE key='set'", (json.dumps(new),))
            self.db.execute("UPDATE meta SET value=? WHERE key='rev'", (str(cur + 1),))
            self.db.commit()
            return cur + 1

    # ---- people
    def seen(self, pid: str, name: str, mentor: bool, typed: bool = False) -> dict:
        """Whoever opens the page is on the list from then on.  A name typed in Gear's Settings replaces an empty one or the
        stand-in made from the e-mail address, never a name a person or a mentor chose."""
        auto = stand_in(pid)
        now = time.time()
        with self.lock:
            row = self.db.execute("SELECT * FROM people WHERE id=?", (pid,)).fetchone()
            if not row:
                self.db.execute("INSERT INTO people (id, name, mentor, added, seen) VALUES (?,?,?,?,?)", (pid, name, int(mentor), now, now))
            else:
                self.db.execute("UPDATE people SET seen=?, mentor=?, name=CASE WHEN name='' OR (? AND name=?) THEN ? ELSE name END WHERE id=?",
                                (now, int(mentor), int(typed), auto, name, pid))
            self.db.commit()
            return dict(self.db.execute("SELECT * FROM people WHERE id=?", (pid,)).fetchone())

    def people(self) -> list[dict]:
        return self._all("SELECT id, name, mentor, hidden, seen, first, last, slack, interest, leader, role, adult, signs FROM people ORDER BY lower(name), id")

    def person(self, pid: str) -> dict:
        r = self._all("SELECT * FROM people WHERE id=?", (pid,))
        if not r:
            raise HTTPException(404, "no such person")
        return r[0]

    def set_details(self, pid: str, **kw) -> None:
        """Roster details.  A new first or last name changes the short name every team site shows, which must stay unique."""
        with self.lock:
            p = self.person(pid)
            first, last = kw.get("first", p["first"]), kw.get("last", p["last"])
            if "first" in kw or "last" in kw:
                if not first:
                    raise HTTPException(400, "a first name, please")
                name = short_name(first, last)
                if self.taken(name, pid):
                    raise HTTPException(409, f"someone else is already {name}: use a nickname, or add a middle initial to the first name")
                kw["name"] = name
                self._names.pop(pid, None)
            cols = [c for c in ("first", "last", "name", "slack", "interest", "leader", "role", "adult", "signs") if c in kw]
            if cols:
                self.db.execute(f"UPDATE people SET {', '.join(c + '=?' for c in cols)} WHERE id=?", (*[kw[c] for c in cols], pid))
                self.db.commit()

    def add_person(self, pid: str, name: str) -> None:
        with self.lock:
            if self.taken(name, pid):
                raise HTTPException(409, f"someone else is already called {name}: add a last initial, or a second letter of it")
            self._names.pop(pid, None)
            first, last = split_name(name) if name != stand_in(pid) else ("", "")
            self.db.execute("""INSERT INTO people (id, name, first, last, added) VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                               name=excluded.name, first=excluded.first, last=excluded.last, hidden=0""", (pid, name, first, last, time.time()))
            self.db.commit()

    def name_of(self, pid: str, mentor: bool) -> str:
        """The team's name for a signed-in e-mail, putting them on the list the first time.  Kept in memory for a minute, so the
        many requests a page makes do not each write to the database."""
        now = time.time()
        hit = self._names.get(pid)
        if hit and now - hit[1] < 60 and hit[2] == mentor:
            return hit[0]
        name = self.seen(pid, stand_in(pid), mentor)["name"] or stand_in(pid)
        self._names[pid] = (name, now, mentor)
        return name

    def names(self) -> dict[str, str]:
        """Every signed-in person's name by e-mail: what the other team sites ask for (GET /roster.json)."""
        return {p["id"]: p["name"] or stand_in(p["id"]) for p in self._all("SELECT id, name FROM people") if "@" in p["id"]}

    def taken(self, name: str, pid: str) -> bool:
        return bool(self._all("SELECT 1 FROM people WHERE lower(name)=lower(?) AND id<>?", (name, pid)))

    def patch_person(self, pid: str, name: str | None, hidden: bool | None) -> None:
        with self.lock:
            if not self.db.execute("SELECT 1 FROM people WHERE id=?", (pid,)).fetchone():
                raise HTTPException(404, "no such person")
            if name is not None:
                if self.taken(name, pid):
                    raise HTTPException(409, f"someone else is already called {name}: add a last initial, or a second letter of it")
                last_now = self.db.execute("SELECT last FROM people WHERE id=?", (pid,)).fetchone()["last"]
                first, last = split_name(name, last_now)
                self.db.execute("UPDATE people SET name=?, first=?, last=? WHERE id=?", (name, first, last, pid))
                self._names.pop(pid, None)
            if hidden is not None:
                self.db.execute("UPDATE people SET hidden=? WHERE id=?", (int(hidden), pid))
            self.db.commit()

    # ---- progress
    def progress(self) -> dict[str, dict[str, list]]:
        out: dict[str, dict[str, list]] = {}
        for r in self._all("SELECT * FROM progress"):
            out.setdefault(r["person"], {})[r["skill"]] = [r["status"], r["by_name"], r["at"]]
        return out

    def requests(self) -> list[dict]:
        """Skills a student has asked to have signed off, oldest first."""
        return self._all("SELECT person, skill, at FROM requests ORDER BY at, person, skill")

    def set_request(self, person: str, skill: str, on: bool) -> bool:
        """Asks for (or withdraws, or dismisses) a sign-off; True if something changed."""
        with self.lock:
            if on:
                cur = self.db.execute("INSERT OR IGNORE INTO requests VALUES (?,?,?)", (person, skill, time.time()))
            else:
                cur = self.db.execute("DELETE FROM requests WHERE person=? AND skill=?", (person, skill))
            self.db.commit()
            return cur.rowcount > 0

    def mark(self, people: list[str], skills: list[str], status: str, by_id: str, by_name: str) -> int:
        """One status ('complete', 'in-progress' or '' = not started) for these people on these skills."""
        now, n = time.time(), 0
        with self.lock:
            for p in people:
                for k in skills:
                    self.db.execute("DELETE FROM requests WHERE person=? AND skill=?", (p, k))        # answered, whatever the answer
                    had = self.db.execute("SELECT status FROM progress WHERE person=? AND skill=?", (p, k)).fetchone()
                    if (had["status"] if had else "") == status:
                        continue
                    if status:
                        self.db.execute("INSERT OR REPLACE INTO progress VALUES (?,?,?,?,?,?)", (p, k, status, by_id, by_name, now))
                    else:
                        self.db.execute("DELETE FROM progress WHERE person=? AND skill=?", (p, k))
                    self.db.execute("INSERT INTO log (person, skill, status, by_id, by_name, at) VALUES (?,?,?,?,?,?)",
                                    (p, k, status or "not-started", by_id, by_name, now))
                    n += 1
            self.db.commit()
        return n


# ---------------------------------------------------------------------------------------------------------------- the API
def register(app: FastAPI, s, level_of, email_of) -> SkillStore:
    """Adds /api/skills/... to the Gear2429 app.  Gear's own middleware already keeps /api/ to signed-in team members."""
    store = SkillStore(s.data_dir)
    extra_mentors = email_set(getattr(s, "skill_mentor_emails", ""))

    def me(request: Request) -> dict:
        """Who is asking: the sign-in e-mail (Cloudflare), or the name typed in Gear's Settings where there is no sign-in."""
        email = email_of(request)
        mentor = level_of(request) == "admin" or email in extra_mentors
        if email:                                       # signed in: the team's list names you, whatever a phone has typed
            name = store.name_of(email, mentor)
            return {"id": email, "name": name, "mentor": mentor, "signs": [] if mentor else signed_trees(store.person(email))}
        typed = urllib.parse.unquote(request.headers.get("X-Gear-Who", "")).strip()[:40]
        if not typed:
            raise HTTPException(400, "type your name in Gear2429's Settings first")
        pid = "name:" + typed.lower()
        row = store.seen(pid, typed, mentor, typed=True)
        return {"id": pid, "name": row["name"] or typed, "mentor": mentor, "signs": []}

    def mentor(request: Request) -> dict:
        who = me(request)
        if not who["mentor"]:
            raise HTTPException(403, "only a mentor can do that")
        return who

    def signed_trees(p: dict) -> list[str]:
        """The trees a student leader may sign off (a mentor sets them on the roster); only for someone listed as a leader, and only
        trees that still exist.  Mentors sign off everything, so this is for leaders alone."""
        if not p.get("leader"):
            return []
        try:
            want = json.loads(p.get("signs") or "[]")
        except ValueError:
            return []
        have = {t["key"] for t in store.tree_set()[1].get("trees", [])}
        return [k for k in want if k in have]

    def signs_off(p: dict) -> bool:
        """May sign skills off and edit trees and the roster: Gear's admins and SKILL_MENTOR_EMAILS (the .env lists), nobody else."""
        return bool(p["mentor"]) or p["id"] in extra_mentors or p["id"] in email_set(getattr(s, "admin_emails", ""))

    def is_mentor(p: dict) -> bool:
        """Not a student: someone who signs off, or an adult a mentor listed with the mentors on the roster."""
        return signs_off(p) or bool(p.get("adult"))

    def signer(request: Request) -> dict:
        """A mentor, or a student leader who may sign off some trees."""
        who = me(request)
        if not who["mentor"] and not who["signs"]:
            raise HTTPException(403, "only a mentor, or a leader a mentor has given a tree to, can do that")
        return who

    def checked(body: dict) -> dict:
        new, problems = parse_set(body.get("set"))
        if problems:
            raise HTTPException(400, {"problems": problems})
        return new

    def tree_of_skills(tree_set: dict) -> dict[str, str]:
        return {sk["key"]: t["key"] for t in tree_set["trees"] for c in t["categories"] for sk in c["skills"]}

    def resolve(who: dict, ids: list[str]) -> list[str]:
        """People named by a page: a mentor's page uses e-mails, a student's (a leader's) page the aliases it was given."""
        if who["mentor"]:
            return ids
        real = {store.alias(p["id"]): p["id"] for p in store.people()}
        return [real.get(x, x) for x in ids]

    def visible_requests(who: dict, tree_set: dict) -> list[dict]:
        """Your own requests; for a mentor everyone's, for a leader those in the trees they sign off (never their own)."""
        tree_of = tree_of_skills(tree_set)
        return [r for r in store.requests() if r["skill"] in tree_of and (
            r["person"] == who["id"] or who["mentor"] or (tree_of[r["skill"]] in who["signs"]))]

    @app.post("/api/skills/request")
    def request_signoff(request: Request, body: dict = Body(...)):
        """A student asks to have a skill signed off (or takes the request back).  A mentor, or a leader for that tree, can dismiss one."""
        who = me(request)
        skill, on = str(body.get("skill") or ""), bool(body.get("on", True))
        pid = resolve(who, [str(body["person"])])[0] if body.get("person") else who["id"]
        _, tree_set = store.tree_set()
        tree_of = tree_of_skills(tree_set)
        if skill not in tree_of:
            raise HTTPException(400, f"there is no skill {skill}")
        if pid == who["id"]:
            if who["mentor"] or is_mentor(store.person(pid)):
                raise HTTPException(400, "skills are signed off for students: mentors do not ask")
        else:
            if on:
                raise HTTPException(403, "you can only ask for your own skills")
            if not (who["mentor"] or tree_of[skill] in who["signs"]):
                raise HTTPException(403, "that is not a tree you sign off")
        if on and (store.progress().get(pid, {}).get(skill) or [""])[0] == "complete":
            raise HTTPException(400, "that skill is already signed off")
        return {"changed": store.set_request(pid, skill, on)}

    @app.get("/api/skills/state")
    def state(request: Request):
        """Everything the page needs in one answer: who you are, the trees, the people and everyone's progress.  A mentor's page
        names people by e-mail (mentors add and rename them); everyone else's by alias, so a student never sees another's address."""
        who = me(request)
        rev, tree_set = store.tree_set()
        people = [{"id": p["id"], "name": p["name"] or stand_in(p["id"]), "mentor": is_mentor(p), "hidden": bool(p["hidden"])}
                  for p in store.people()]
        progress, requests = store.progress(), visible_requests(who, tree_set)
        if not who["mentor"]:
            people = [{**p, "id": store.alias(p["id"])} for p in people if not p["hidden"]]
            progress = {store.alias(k): v for k, v in progress.items()}
            requests = [{**r, "person": store.alias(r["person"])} for r in requests]
            who = {**who, "id": store.alias(who["id"])}
        return {"me": who, "rev": rev, "set": tree_set, "people": people, "progress": progress, "requests": requests}

    @app.put("/api/skills/me")
    def rename_me(request: Request, body: dict = Body(...)):
        """Your own name, the one every team site shows.  A student sets it once, while it is still the one made from the e-mail;
        after that a mentor changes it (People on the Overview), so nobody can take on someone else's name."""
        who = me(request)
        name = _text(body.get("name"), 40)
        if not name:
            raise HTTPException(400, "a name, please")
        if not who["mentor"] and store.person(who["id"])["first"]:          # a first name on the list: the name is set
            raise HTTPException(403, f"your name is already set to {who['name']}: ask a mentor to change it")
        store.patch_person(who["id"], name, None)
        return {"ok": True, "name": name}

    @app.get("/roster.json", include_in_schema=False)
    def roster(request: Request):
        """The team's names by sign-in e-mail, for the other team sites (portal, Scout, Scope), which ask over the shop network with
        the shared ROSTER_KEY.  Without a key set, there is no list to give."""
        key = getattr(s, "roster_key", "")
        if not key or not hmac.compare_digest(request.headers.get("X-Roster-Key", ""), key):
            raise HTTPException(404)
        return {"names": store.names()}

    @app.post("/api/skills/progress")
    def mark(request: Request, body: dict = Body(...)):
        who = signer(request)
        status = body.get("status") or ""
        if status not in ("", *STATUSES):
            raise HTTPException(400, "status is complete, in-progress or empty (not started)")
        people, skills = [str(x) for x in body.get("people") or []], [str(x) for x in body.get("skills") or []]
        people = resolve(who, people)
        if not people or not skills:
            raise HTTPException(400, "choose at least one person and one skill")
        if len(people) > 200 or len(skills) > 200 or len(people) * len(skills) > 4000:
            raise HTTPException(400, "too many at once: at most 4,000 marks in one go")
        known = {p["id"]: p for p in store.people()}
        for p in people:
            if p not in known:
                raise HTTPException(400, "someone chosen is not on the list of people: reload the page")
            if is_mentor(known[p]):
                raise HTTPException(400, f"{known[p]['name'] or p} is a mentor: skills are signed off for students")
        _, tree_set = store.tree_set()
        have = skills_of(tree_set)
        for k in skills:
            if k not in have:
                raise HTTPException(400, f"there is no skill {k}")
        if not who["mentor"]:                              # a leader: only their own trees, and never their own progress
            tree_of = {sk["key"]: t["key"] for t in tree_set["trees"] for c in t["categories"] for sk in c["skills"]}
            if who["id"] in people:
                raise HTTPException(403, "ask a mentor or another leader to sign off your own skills")
            off = sorted({tree_of[k] for k in skills} - set(who["signs"]))
            if off:
                raise HTTPException(403, f"you sign off {', '.join(who['signs'])} only, not {', '.join(off)}")
        return {"changed": store.mark(people, skills, status, who["id"], who["name"])}

    @app.post("/api/skills/set/preview")
    def preview(request: Request, body: dict = Body(...)):
        mentor(request)
        return store.preview(checked(body))

    @app.put("/api/skills/set")
    def save(request: Request, body: dict = Body(...)):
        mentor(request)
        new = checked(body)
        try:
            rev = int(body.get("rev"))
        except (TypeError, ValueError):
            raise HTTPException(400, "rev is missing")
        return {"rev": store.save_set(new, rev)}

    @app.get("/api/skills/starter")
    def starter(request: Request):
        """The trees a new team starts with, to go back to (through the editor's Load, which shows what would change first)."""
        mentor(request)
        return parse_set(json.loads(SEED.read_text(encoding="utf-8")))[0]

    @app.post("/api/skills/people")
    def add_person(request: Request, body: dict = Body(...)):
        mentor(request)
        pid, name = str(body.get("email") or "").strip().lower(), _text(body.get("name"), 40)
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", pid) or len(pid) > 120:
            raise HTTPException(400, "the person's sign-in e-mail, please (it is how their progress finds them when they sign in)")
        store.add_person(pid, name or stand_in(pid))
        return {"ok": True}

    @app.patch("/api/skills/people")
    def patch_person(request: Request, body: dict = Body(...)):
        mentor(request)
        name = _text(body["name"], 40) if "name" in body else None
        if name == "":
            raise HTTPException(400, "a name, please")
        store.patch_person(str(body.get("id") or ""), name, bool(body["hidden"]) if "hidden" in body else None)
        return {"ok": True}

    def roster_call(request: Request) -> str:
        """The portal asking, on behalf of a signed-in member: the shared key, and that member's e-mail (X-Roster-As)."""
        key = getattr(s, "roster_key", "")
        if not key or not hmac.compare_digest(request.headers.get("X-Roster-Key", ""), key):
            raise HTTPException(404)
        email = request.headers.get("X-Roster-As", "").strip().lower()
        if "@" not in email:
            raise HTTPException(400, "whose request is this?")
        mentor_now = email in extra_mentors or email in email_set(getattr(s, "admin_emails", ""))
        store.name_of(email, mentor_now)                 # on the list from their first visit, like Gear and Skill2429
        return email

    def category(p: dict) -> str:
        return "mentor" if is_mentor(p) else "leader" if p["leader"] else "student"

    def roster_row(p: dict, show_email: bool = True) -> dict:
        """One person on the roster.  Only a mentor, and the person themselves, see the e-mail; anyone else gets the alias."""
        return {"id": p["id"] if show_email else store.alias(p["id"]), "first": p["first"] or p["name"] or stand_in(p["id"]),
                "last": p["last"], "name": p["name"], "slack": p["slack"], "interest": p["interest"], "role": p["role"] if p["leader"] else "", "category": category(p),
                "signs_off": signs_off(p), "signs": signed_trees(p) if p["leader"] else []}

    @app.get("/roster/people", include_in_schema=False)
    def roster_people(request: Request):
        email = roster_call(request)
        me_row = next((p for p in store.people() if p["id"] == email), None)
        boss = bool(me_row and signs_off(me_row))
        people = [roster_row(p, boss or p["id"] == email) for p in store.people() if "@" in p["id"] and not p["hidden"]]
        return {"me": {"id": email, "mentor": boss, "auto": bool(me_row and not me_row["first"])}, "people": people,
                "trees": [{"key": t["key"], "name": t["name"]} for t in store.tree_set()[1].get("trees", [])]}

    @app.post("/roster/edit", include_in_schema=False)
    def roster_edit(request: Request, body: dict = Body(...)):
        """Your own details, or (a mentor) anyone's.  A student sets their first name once, while it is still the e-mail's stand-in,
        and can write their last name out or back to its initial; any other change of name is a mentor's."""
        email = roster_call(request)
        pid = str(body.get("id") or email).strip().lower()
        me_row, p = store.person(email), store.person(pid)
        boss = signs_off(me_row)
        if pid != email and not boss:
            raise HTTPException(403, "only a mentor can change someone else's details")
        kw = {}
        if "slack" in body:
            kw["slack"] = clean_slack(body["slack"])
        if "interest" in body:
            kw["interest"] = clean_interest(body["interest"])
        if "signs" in body:
            kw["signs"] = placed_signs(body["signs"], boss)
        if "first" in body and _text(body["first"], 30) != p["first"]:
            if not boss and p["first"]:
                raise HTTPException(403, f"your first name is set ({p['first']}): ask a mentor to change it")
            kw["first"] = _text(body["first"], 30)
        if "last" in body and _text(body["last"], 30) != p["last"]:
            new = _text(body["last"], 30)
            if not boss and p["last"] and new[:1].lower() != p["last"][:1].lower():
                raise HTTPException(403, "you can write your last name out, or shorten it to its initial; a different one is a mentor's change")
            kw["last"] = new
        kw.update(placed(body, boss, p))
        if "leader" in body or "role" in body:
            if not boss:
                raise HTTPException(403, "only a mentor sets who leads")
            if "leader" in body:
                kw["leader"] = int(bool(body["leader"]))
            if "role" in body:
                kw["role"] = _text(body["role"], 60)
        store.set_details(pid, **kw)
        return {"ok": True, "person": roster_row(store.person(pid))}

    def placed_signs(v, boss: bool) -> str:
        """The trees a leader may sign off, chosen by a mentor from the trees there are."""
        if not boss:
            raise HTTPException(403, "only a mentor chooses what a leader signs off")
        have = {t["key"] for t in store.tree_set()[1].get("trees", [])}
        if not isinstance(v, list) or any(k not in have for k in v):
            raise HTTPException(400, "signs is a list of tree keys that exist")
        return json.dumps([k for k in dict.fromkeys(v)])

    def placed(body: dict, boss: bool, p: dict | None) -> dict:
        """category: student, leader or mentor (a mentor's choice).  "mentor" lists an adult with the mentors; someone who signs off is
        a mentor whatever is chosen, because that comes from the .env lists."""
        if "category" not in body:
            return {}
        cat = body["category"]
        if cat not in ("student", "leader", "mentor"):
            raise HTTPException(400, "category is student, leader or mentor")
        if not boss:
            raise HTTPException(403, "only a mentor places people on the roster")
        if p is not None and signs_off(p) and cat != "mentor":
            raise HTTPException(400, f"{p['name'] or p['id']} signs off skills (Gear's settings), so they stay with the mentors")
        return {"adult": int(cat == "mentor"), "leader": int(cat == "leader")}

    @app.post("/roster/add", include_in_schema=False)
    def roster_add(request: Request, body: dict = Body(...)):
        email = roster_call(request)
        if not signs_off(store.person(email)):
            raise HTTPException(403, "only a mentor adds people")
        pid = str(body.get("email") or "").strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", pid) or len(pid) > 120:
            raise HTTPException(400, "their team e-mail, please (it is how they sign in)")
        first, last = _text(body.get("first"), 30), _text(body.get("last"), 30)
        kw = {}
        if body.get("slack"):
            kw["slack"] = clean_slack(body["slack"])
        if body.get("interest"):
            kw["interest"] = clean_interest(body["interest"])
        if "signs" in body:
            kw["signs"] = placed_signs(body["signs"], True)
        if "leader" in body:
            kw["leader"] = int(bool(body["leader"]))
        if body.get("role"):
            kw["role"] = _text(body["role"], 60)
        kw.update(placed(body, True, None))
        if first:
            kw["first"], kw["last"] = first, last          # the last name in full, if the mentor typed it so
        store.add_person(pid, short_name(first, last) if first else stand_in(pid))     # refuses a name already taken
        store.set_details(pid, **kw)
        return {"ok": True, "person": roster_row(store.person(pid))}

    @app.get("/api/skills/export.csv")
    def export(request: Request):
        mentor(request)
        _, tree_set = store.tree_set()
        prog = store.progress()
        students = [p for p in store.people() if not is_mentor(p) and not p["hidden"]]
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["tree", "category", "skill", "key"] + [p["name"] or p["id"] for p in students])
        for t in tree_set["trees"]:
            for c in t["categories"]:
                for k in c["skills"]:
                    w.writerow([t["name"], c["name"], k["name"], k["key"]] + [prog.get(p["id"], {}).get(k["key"], [""])[0] for p in students])
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="skill2429_{time.strftime("%Y-%m-%d")}.csv"'})

    return store

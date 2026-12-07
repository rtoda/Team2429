"""
Everything lives in one SQLite file (data/gear.db), plus the uploaded invoices and receipts (data/docs/).

    categories   like things together (Fasteners, Bearings, Hand tools ...), each with a colour for the bin lids and labels
    bins         a physical box, drawer or toolbox with a QR label.  The label's QR holds the bin's permanent `uid`, not its code, so
                 a bin can be renamed, re-coded, re-categorised or moved without reprinting (the Labels page lists bins whose printed
                 text is out of date).  `travels` = it goes to events, in crate `crate_id`
    crates       what bins travel in (pit cart, tote): the packing list is grouped by crate
    items        the catalog: parts AND tools (`kind`).  `track` = 'count' (motors, bearings: how many are left) or 'level'
                 (fasteners, zip ties: only plenty / low / out, stored as 2 / 1 / 0)
    stock        how many of an item are in a bin (an item can be in several bins)
    moves        every stock change: who, when, how many, why (taken, returned, counted, received, moved)
    audits       inventory checks: someone looked in a bin and confirmed or corrected its contents
    robots, bom  what each robot uses
    wishes       the wish list: what is needed, for what, how many, part number, price, lead time, who needs it, by when; becomes an
                 order line when the mentor orders it (`order_id`)
    orders       a purchase from one vendor: requested -> approved -> ordered -> shipped -> received (or cancelled)
    order_lines  what is on it; `received` counts what has arrived (it goes into a bin as stock)
    documents    invoices, receipts, quotes: a file on disk, with vendor, date and amount; on an order or on their own (a receipt with
                 no order is money spent too)
    trips        going to an event: packing -> away -> unpacking -> closed; trip_bins and trip_items are what was packed / came back

The duplicate guard is find_similar(): catalog items, open order lines and open wishes that look like the same thing.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS categories (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, color TEXT NOT NULL DEFAULT '#8a8f98',
                                       sort INTEGER NOT NULL DEFAULT 0, kind TEXT NOT NULL DEFAULT 'part', track TEXT NOT NULL DEFAULT 'count',
                                       parent_id INTEGER REFERENCES categories(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS crates (id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL DEFAULT '',
                                   notes TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS bins (id INTEGER PRIMARY KEY, uid TEXT NOT NULL UNIQUE, code TEXT NOT NULL UNIQUE COLLATE NOCASE,
                                 name TEXT NOT NULL DEFAULT '', category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
                                 crate_id INTEGER REFERENCES crates(id) ON DELETE SET NULL, spot TEXT NOT NULL DEFAULT '',
                                 travels INTEGER NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT '', updated REAL, label_printed REAL,
                                 checked_at REAL, checked_by TEXT);
CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'part', track TEXT NOT NULL DEFAULT 'count',
                                  sku TEXT NOT NULL DEFAULT '', vendor TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
                                  category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL, unit TEXT NOT NULL DEFAULT 'ea',
                                  unit_cost REAL NOT NULL DEFAULT 0, reorder_at INTEGER NOT NULL DEFAULT 0, pit_min INTEGER NOT NULL DEFAULT 0,
                                  notes TEXT NOT NULL DEFAULT '', archived INTEGER NOT NULL DEFAULT 0, created REAL, updated REAL,
                                  family TEXT NOT NULL DEFAULT '', part TEXT NOT NULL DEFAULT '', profile TEXT NOT NULL DEFAULT '',
                                  teeth INTEGER, width TEXT NOT NULL DEFAULT '', bore TEXT NOT NULL DEFAULT '', material TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS stock (item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                                  bin_id INTEGER NOT NULL REFERENCES bins(id) ON DELETE CASCADE, qty INTEGER NOT NULL DEFAULT 0,
                                  PRIMARY KEY (item_id, bin_id));
CREATE TABLE IF NOT EXISTS moves (id INTEGER PRIMARY KEY, ts REAL, who TEXT, item_id INTEGER, bin_id INTEGER, delta INTEGER,
                                  qty_after INTEGER, reason TEXT, note TEXT, ref TEXT);
CREATE TABLE IF NOT EXISTS audits (id INTEGER PRIMARY KEY, bin_id INTEGER NOT NULL REFERENCES bins(id) ON DELETE CASCADE, ts REAL, who TEXT,
                                   ok INTEGER NOT NULL, changes TEXT NOT NULL DEFAULT '[]', note TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS robots (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, season TEXT NOT NULL DEFAULT '',
                                   notes TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS bom (robot_id INTEGER NOT NULL REFERENCES robots(id) ON DELETE CASCADE,
                                item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE, qty INTEGER NOT NULL,
                                subsystem TEXT NOT NULL DEFAULT '', PRIMARY KEY (robot_id, item_id, subsystem));
CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, vendor TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'requested',
                                   requested_by TEXT, robot_id INTEGER REFERENCES robots(id) ON DELETE SET NULL, reason TEXT NOT NULL DEFAULT '',
                                   order_no TEXT NOT NULL DEFAULT '', tracking TEXT NOT NULL DEFAULT '', shipping REAL NOT NULL DEFAULT 0,
                                   tax REAL NOT NULL DEFAULT 0, created REAL, updated REAL, history TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS order_lines (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                                        item_id INTEGER REFERENCES items(id) ON DELETE SET NULL, description TEXT NOT NULL DEFAULT '',
                                        sku TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', qty INTEGER NOT NULL,
                                        unit_price REAL NOT NULL DEFAULT 0, received INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS wishes (id INTEGER PRIMARY KEY, created REAL, who TEXT NOT NULL DEFAULT '', needed_by TEXT NOT NULL DEFAULT '',
                                   purpose TEXT NOT NULL DEFAULT '', description TEXT NOT NULL, sku TEXT NOT NULL DEFAULT '',
                                   vendor TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', qty INTEGER NOT NULL DEFAULT 1,
                                   unit_price REAL NOT NULL DEFAULT 0, lead_days INTEGER NOT NULL DEFAULT 0, need_date TEXT NOT NULL DEFAULT '',
                                   priority TEXT NOT NULL DEFAULT 'normal', item_id INTEGER REFERENCES items(id) ON DELETE SET NULL,
                                   order_id INTEGER REFERENCES orders(id) ON DELETE SET NULL, dropped INTEGER NOT NULL DEFAULT 0,
                                   notes TEXT NOT NULL DEFAULT '', updated REAL);
CREATE TABLE IF NOT EXISTS documents (id INTEGER PRIMARY KEY, ts REAL, who TEXT, order_id INTEGER REFERENCES orders(id) ON DELETE SET NULL,
                                      kind TEXT NOT NULL DEFAULT 'receipt', vendor TEXT NOT NULL DEFAULT '', doc_date TEXT NOT NULL DEFAULT '',
                                      amount REAL NOT NULL DEFAULT 0, title TEXT NOT NULL DEFAULT '', filename TEXT NOT NULL, stored TEXT NOT NULL,
                                      mime TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS trips (id INTEGER PRIMARY KEY, name TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'packing', created REAL,
                                  left_at REAL, back_at REAL);
CREATE TABLE IF NOT EXISTS trip_bins (trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
                                      bin_id INTEGER NOT NULL REFERENCES bins(id) ON DELETE CASCADE,
                                      packed_at REAL, packed_by TEXT, back_at REAL, back_by TEXT, PRIMARY KEY (trip_id, bin_id));
CREATE TABLE IF NOT EXISTS trip_items (trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
                                       item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                                       packed_at REAL, packed_by TEXT, back_at REAL, back_by TEXT, PRIMARY KEY (trip_id, item_id));
CREATE TABLE IF NOT EXISTS purchases (id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                                      line INTEGER NOT NULL DEFAULT 0, sku TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
                                      qty REAL NOT NULL DEFAULT 1, unit_price REAL NOT NULL DEFAULT 0, total REAL NOT NULL DEFAULT 0,
                                      item_id INTEGER REFERENCES items(id) ON DELETE SET NULL);
CREATE INDEX IF NOT EXISTS purchases_doc ON purchases(doc_id, line);
CREATE INDEX IF NOT EXISTS moves_item ON moves(item_id, ts);
CREATE INDEX IF NOT EXISTS lines_item ON order_lines(item_id);
"""

# columns added after the first version: a database made by an older one gets them on start (SQLite cannot add a UNIQUE column)
MIGRATIONS = [("categories", "parent_id", "INTEGER REFERENCES categories(id) ON DELETE CASCADE"),
              ("items", "family", "TEXT NOT NULL DEFAULT ''"), ("items", "part", "TEXT NOT NULL DEFAULT ''"),
              ("items", "profile", "TEXT NOT NULL DEFAULT ''"), ("items", "teeth", "INTEGER"), ("items", "width", "TEXT NOT NULL DEFAULT ''"),
              ("items", "bore", "TEXT NOT NULL DEFAULT ''"), ("items", "material", "TEXT NOT NULL DEFAULT ''"),
              # reading the items off invoices and receipts: who bought it, the vendor's order number, and how the reading went
              # (read_status: '' not read yet, 'queued', 'done', 'check' (read, but the numbers do not add up), 'none' (nothing
              # found), 'failed', 'edited' (corrected by hand: never overwritten by a new reading unless asked))
              ("documents", "buyer", "TEXT NOT NULL DEFAULT ''"), ("documents", "order_no", "TEXT NOT NULL DEFAULT ''"),
              ("documents", "read_status", "TEXT NOT NULL DEFAULT ''"), ("documents", "read_note", "TEXT NOT NULL DEFAULT ''"),
              ("documents", "read_how", "TEXT NOT NULL DEFAULT ''"), ("documents", "read_at", "REAL"),
              # privacy: the text as read with phone numbers and addresses taken out (what a new reading uses once the file itself
              # has been blacked out), and how many places were blacked out (NULL: not looked at yet)
              ("documents", "read_text", "TEXT NOT NULL DEFAULT ''"), ("documents", "redacted", "INTEGER")]

# The category tree follows WCP's store (wcproducts.com): major category > group > type.  Bins and parts are filed under a type (any
# level works).  (name, colour, kind, track, groups); a group is (name, colour, types) and its types take its colour (bin lids,
# labels).  Hardware & Fasteners is tracked only as plenty / low / out (nobody counts screws); Machines & Tools holds tools.
CATEGORY_TREE = [
    ("Belts, Chain & Gears", "#1f6feb", "part", "count", [
        ("Belts & Pulleys", "#1f6feb", ["GT2 Pulleys & Belts", "HTD Pulleys", "HTD Belts", "RT25 Pulleys & Belts", "Round Belts & Cord"]),
        ("Sprocket & Chain", "#6d4c41", ["Sprockets", "Roller Chain"]),
        ("Gears", "#d1242f", ["Motor Gears", "Hex Bore Gears", "HXL Bore Gears", "SplineXL Gears", "MAXSpline Gears", "Round Bore Gears"]),
        ("Specialty Gears", "#7b2cbf", ["10DP & 32DP Gears", "Bevel & Shifting Gears", "Gear Racks"]),
    ]),
    ("Gearboxes", "#f57c00", "part", "count", []),
    ("Hardware & Fasteners", "#8a8f98", "part", "level", []),
    ("Machines & Tools", "#c2185b", "tool", "count", [("Tools", "#c2185b", ["Hand Tools"])]),
    ("Motors & Electronics", "#e0b400", "part", "count", []),
    ("Systems & Structure", "#546e7a", "part", "count", []),
    ("Wheels & Hubs", "#2d2d2d", "part", "count", []),
]
CATALOGS = {"bcg": "catalog_bcg.json",          # bundled starting catalogs (seed/): WCP + REV belts, pulleys, sprockets, gears,
            "ttb_am": "catalog_ttb_am.json",    # and ThriftyBot + AndyMark ones,
            "vendors": "catalog_vendors.json"}  # then every product of WCP, REV, AndyMark, ThriftyBot, goBILDA (docs/catalog_src)
# A type the catalog builder later split out of another: a catalog part still filed where the builder first put it moves to the
# new type once the rebuilt catalog loads.  A part the team filed anywhere else stays where they put it.
REFILED = {"hxl bore gears": ("round bore gears",)}     # 2026-11: WCP's HXL-bore gears had been filed with the round-bore ones
MAJOR_COLORS = {"Other Parts": "#9e9e9e"}       # a top category the vendor catalog adds that CATEGORY_TREE does not have
ORDER_FLOW = ["requested", "approved", "ordered", "shipped", "received"]
OPEN = ("requested", "approved", "ordered", "shipped")           # not yet in a bin: counts as "on order"
SPENT = ("ordered", "shipped", "received")                        # the money is gone
TRIP_FLOW = ["packing", "away", "unpacking", "closed"]
REASONS = {"take": "taken / used", "install": "put on a robot", "return": "returned", "count": "counted", "receive": "received",
           "move": "moved", "lost": "lost / broken", "add": "added", "check": "inventory check"}
LEVELS = {2: "plenty", 1: "low", 0: "out"}
DOC_KINDS = ("invoice", "receipt", "quote", "packing slip", "other")
CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,15}$")
UID_RE = re.compile(r"^[a-z0-9]{6,12}$")


class NotFound(KeyError):
    pass


class Conflict(Exception):
    """The request would duplicate something (an open order for the same part): details for the page, and it can be confirmed."""

    def __init__(self, message: str, details: dict):
        super().__init__(message)
        self.details = details


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def similar(a: str, b: str, m: difflib.SequenceMatcher | None = None) -> bool:
    """Names that contain one another, or read nearly the same.  For many b's against one a, pass m = a matcher whose second
    sequence is already a (difflib indexes the second sequence once and reuses it)."""
    if not (a and b):
        return False
    if len(a) >= 4 and (a in b or b in a):
        return True
    if 2 * min(len(a), len(b)) < 0.82 * (len(a) + len(b)):      # lengths alone rule it out (ratio <= 2*shorter/(sum))
        return False
    if m is None:
        m = difflib.SequenceMatcher(None, b, a)
    else:
        m.set_seq1(b)
    return m.real_quick_ratio() >= 0.82 and m.quick_ratio() >= 0.82 and m.ratio() >= 0.82   # cheap upper bounds first


def new_uid() -> str:
    return "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8))


class Store:
    def __init__(self, data_dir: Path, load_catalogs: bool = True) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.docs_dir = data_dir / "docs"
        self.docs_dir.mkdir(exist_ok=True)
        self.db = sqlite3.connect(data_dir / "gear.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode = WAL")
            self.db.executescript(SCHEMA)
            for table, col, decl in MIGRATIONS:
                if col not in {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            self.db.commit()
        if not self.get_meta("tree"):                   # the WCP tree, once (a first-version database gets it on its next start)
            self._build_tree()
        for key in CATALOGS:                            # each bundled catalog once, and again whenever an update brings a changed
            if load_catalogs and (self.get_meta("catalog_" + key) or {}).get("sha") != self.catalog_sha(key):   # file (new parts)
                self.load_catalog(key)

    # ------------------------------------------------------------------ plumbing
    def _all(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _one(self, sql: str, args=()) -> dict | None:
        with self.lock:
            r = self.db.execute(sql, args).fetchone()
            return dict(r) if r else None

    def _run(self, sql: str, args=()) -> int:
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur.lastrowid

    def get_meta(self, key: str, default=None):
        r = self._one("SELECT value FROM meta WHERE key=?", (key,))
        return json.loads(r["value"]) if r else default

    def set_meta(self, key: str, value) -> None:
        self._run("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, json.dumps(value)))

    def _update(self, table: str, rid: int, kw: dict, allowed: set) -> None:
        cols = {k: v for k, v in kw.items() if k in allowed}
        if not cols:
            return
        if not self._one(f"SELECT 1 FROM {table} WHERE id=?", (rid,)):
            raise NotFound(rid)
        if table in ("items", "bins", "wishes"):
            cols["updated"] = time.time()
        self._run(f"UPDATE {table} SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), rid))

    # ------------------------------------------------------------------ categories
    def _build_tree(self) -> None:
        """The WCP category tree.  Categories of the first (flat) version that nothing uses are removed; used ones are kept."""
        with self.lock:
            self.db.execute("""DELETE FROM categories WHERE parent_id IS NULL
                               AND id NOT IN (SELECT category_id FROM items WHERE category_id IS NOT NULL)
                               AND id NOT IN (SELECT category_id FROM bins WHERE category_id IS NOT NULL)""")
            n = 0
            for major, color, kind, track, groups in CATEGORY_TREE:
                n += 1
                mid = self._ensure_cat(major, None, color, kind, track, n)
                for group, gcolor, types in groups:
                    n += 1
                    gid = self._ensure_cat(group, mid, gcolor, kind, track, n)
                    for t in types:
                        n += 1
                        self._ensure_cat(t, gid, gcolor, kind, track, n)
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('tree', '2')")
            self.db.commit()

    def _ensure_cat(self, name: str, parent, color: str, kind: str, track: str, sort: int) -> int:
        r = self.db.execute("SELECT id FROM categories WHERE name=?", (name,)).fetchone()
        if r:
            self.db.execute("UPDATE categories SET parent_id=?, sort=? WHERE id=?", (parent, sort, r[0]))
            return r[0]
        return self.db.execute("INSERT INTO categories (name, color, sort, kind, track, parent_id) VALUES (?,?,?,?,?,?)",
                               (name, color, sort, kind, track, parent)).lastrowid

    def categories(self) -> list[dict]:
        """Every category in tree order, with its depth, its path (Belts, Chain & Gears › Gears › Motor Gears) and counts that
        include everything below it."""
        rows = self._all("SELECT c.* FROM categories c ORDER BY sort, name")
        # counted once per table (grouped), not once per category: the vendor catalog puts tens of thousands of parts here
        n_items = {r["k"]: r["n"] for r in self._all("SELECT category_id AS k, COUNT(*) AS n FROM items WHERE NOT archived GROUP BY category_id")}
        n_stock = {r["k"]: r["n"] for r in self._all("""SELECT i.category_id AS k, COUNT(*) AS n FROM items i WHERE NOT i.archived
                                                         AND EXISTS (SELECT 1 FROM stock s WHERE s.item_id=i.id AND s.qty>0) GROUP BY i.category_id""")}
        n_bins = {r["k"]: r["n"] for r in self._all("SELECT category_id AS k, COUNT(*) AS n FROM bins GROUP BY category_id")}
        for r in rows:
            r["own_items"], r["own_stocked"], r["own_bins"] = n_items.get(r["id"], 0), n_stock.get(r["id"], 0), n_bins.get(r["id"], 0)
        kids: dict = {}
        for r in rows:
            kids.setdefault(r["parent_id"], []).append(r)
        out: list = []

        def walk(parent, depth, path):
            for r in kids.get(parent, []):
                r["depth"], r["path"] = depth, " › ".join(path + [r["name"]])
                out.append(r)
                start = len(out)
                walk(r["id"], depth + 1, path + [r["name"]])
                below = out[start:]
                r["items"] = r["own_items"] + sum(x["own_items"] for x in below)
                r["stocked"] = r["own_stocked"] + sum(x["own_stocked"] for x in below)
                r["bins"] = r["own_bins"] + sum(x["own_bins"] for x in below)
                r["children"] = len(kids.get(r["id"], []))
        walk(None, 0, [])
        return out

    def descendants(self, cid: int) -> list[int]:
        """The category and everything below it."""
        ids, todo = [], [cid]
        while todo:
            c = todo.pop()
            ids.append(c)
            todo += [r["id"] for r in self._all("SELECT id FROM categories WHERE parent_id=?", (c,))]
        return ids

    def add_category(self, name: str, color: str = "", kind: str = "", track: str = "", parent_id: int | None = None) -> int:
        """A new category; under a parent it takes the parent's colour, kind and tracking unless given."""
        par = self.category(parent_id)
        if parent_id and not par:
            raise NotFound(parent_id)
        n = self._one("SELECT COALESCE(MAX(sort), 0) + 1 AS n FROM categories")["n"]
        return self._run("INSERT INTO categories (name, color, sort, kind, track, parent_id) VALUES (?,?,?,?,?,?)",
                         (name, color or (par or {}).get("color") or "#8a8f98", n, kind or (par or {}).get("kind") or "part",
                          track or (par or {}).get("track") or "count", parent_id))

    def category(self, cid: int | None) -> dict | None:
        return self._one("SELECT * FROM categories WHERE id=?", (cid,)) if cid else None

    def category_id(self, name: str, create: bool = True) -> int | None:
        if not name:
            return None
        r = self._one("SELECT id FROM categories WHERE name=?", (name,))
        return r["id"] if r else (self.add_category(name) if create else None)

    def update_category(self, cid: int, **kw) -> None:
        if kw.get("parent_id") and kw["parent_id"] in self.descendants(cid):
            raise ValueError("a category cannot go inside itself")
        self._update("categories", cid, kw, {"name", "color", "sort", "kind", "track", "parent_id"})

    def delete_category(self, cid: int) -> None:
        ids = self.descendants(cid)
        q = ",".join("?" * len(ids))
        if self._one(f"SELECT 1 FROM items WHERE category_id IN ({q}) AND NOT archived", ids) or \
                self._one(f"SELECT 1 FROM bins WHERE category_id IN ({q})", ids):
            raise ValueError("parts or bins are filed under it (or below it): move them first")
        self._run("DELETE FROM categories WHERE id=?", (cid,))

    # ------------------------------------------------------------------ the bundled starting catalog
    def load_catalogs(self) -> dict:
        """Every bundled catalog: what the mentor's "Load the built-in catalog" does (adds missing parts, fills empty fields)."""
        got = [self.load_catalog(k) for k in CATALOGS]
        return {"added": sum(g["added"] for g in got), "filled": sum(g["filled"] for g in got),
                "source": "; ".join(g["source"] for g in got if g["source"])}

    @staticmethod
    def catalog_sha(key: str) -> str:
        """A fingerprint of a bundled catalog file ("" if it is not there), so a rebuilt one is noticed on the next start."""
        file = Path(__file__).parent / "seed" / CATALOGS[key]
        return hashlib.sha256(file.read_bytes()).hexdigest() if file.exists() else ""

    def load_catalog(self, key: str) -> dict:
        """Add the bundled catalog's parts (WCP + REV, with part numbers, prices and fields) that are not in ours yet, filed under the
        tree's types, at 0 in stock.  A part already here (same part number) only gets its empty fields filled in."""
        file = Path(__file__).parent / "seed" / CATALOGS[key]
        if not file.exists():                           # catalog_vendors.json is only there once docs/catalog_src has built it
            return {"added": 0, "filled": 0, "source": ""}
        data = json.loads(file.read_text(encoding="utf-8"))
        cats = {r["name"].lower(): r["id"] for r in self._all("SELECT id, name FROM categories")}
        for p in data["parts"]:                         # a missing top category, group or type is made where the part says
            major, group, typ = p.get("major", ""), p.get("group", ""), p["type"]
            if major and major.lower() not in cats:
                cats[major.lower()] = self.add_category(major, color=MAJOR_COLORS.get(major, ""), kind="tool" if p["kind"] == "tool" else "part")
            if group and group.lower() not in cats and major:
                cats[group.lower()] = self.add_category(group, parent_id=cats[major.lower()])
            if typ.lower() not in cats and group.lower() in cats:
                cats[typ.lower()] = self.add_category(typ, parent_id=cats[group.lower()])
        have = {r["sku"].lower(): r for r in self._all("SELECT * FROM items WHERE sku<>''")}
        moved_from = {new: {cats[o] for o in olds if o in cats} for new, olds in REFILED.items()}
        added = filled = 0
        now = time.time()
        with self.lock:
            for p in data["parts"]:
                cid = cats.get(p["type"].lower())
                fields = {"family": p["family"], "part": p["part"], "profile": p["profile"], "teeth": p["teeth"], "width": p["width"],
                          "bore": p["bore"], "material": p["material"]}
                old = have.get(p["sku"].lower())
                if old:
                    empty = {k: v for k, v in fields.items() if v and not old[k]}
                    if cid and (not old["category_id"] or old["category_id"] in moved_from.get(p["type"].lower(), ())):
                        empty["category_id"] = cid
                    if empty:
                        self.db.execute(f"UPDATE items SET {', '.join(k + '=?' for k in empty)} WHERE id=?", (*empty.values(), old["id"]))
                        filled += 1
                    continue
                self.db.execute("""INSERT INTO items (name, kind, track, sku, vendor, url, category_id, unit_cost, created, updated, family,
                                   part, profile, teeth, width, bore, material) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                (p["name"], p["kind"], "count", p["sku"], p["vendor"], p["url"], cid, p["price"] or 0, now, now,
                                 *fields.values()))
                added += 1
            # a product once listed as one page ("REV options: maxtube-2x1") that the catalog now lists by option (REV-21-3580...):
            # the page entry goes, unless something uses it (stock, a robot, an order, a wish, a trip, a purchase)
            skus = {p["sku"].lower() for p in data["parts"]}
            gone = [r["id"] for r in self._all("SELECT id, sku FROM items WHERE sku LIKE '% options: %'") if r["sku"].lower() not in skus
                    and any(r["sku"].lower().startswith(v.split()[0].lower() + " options: ") for v in {p["vendor"] for p in data["parts"]})
                    and not self._all("""SELECT 1 FROM stock WHERE item_id=:i UNION ALL SELECT 1 FROM bom WHERE item_id=:i
                                         UNION ALL SELECT 1 FROM order_lines WHERE item_id=:i UNION ALL SELECT 1 FROM wishes WHERE item_id=:i
                                         UNION ALL SELECT 1 FROM trip_items WHERE item_id=:i UNION ALL SELECT 1 FROM purchases WHERE item_id=:i
                                         UNION ALL SELECT 1 FROM moves WHERE item_id=:i""", {"i": r["id"]})]
            self.db.executemany("DELETE FROM items WHERE id=?", [(i,) for i in gone])
            self.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (f"catalog_{key}", json.dumps({"loaded": now, "source": data["source"],
                                                                                        "sha": self.catalog_sha(key)})))
            self.db.commit()
        return {"added": added, "filled": filled, "removed": len(gone), "source": data["source"]}

    # ------------------------------------------------------------------ crates and bins
    def crates(self) -> list[dict]:
        return self._all("SELECT c.*, (SELECT COUNT(*) FROM bins b WHERE b.crate_id=c.id) AS bins FROM crates c ORDER BY code")

    def add_crate(self, code: str, name: str = "", notes: str = "") -> int:
        return self._run("INSERT INTO crates (code, name, notes) VALUES (?,?,?)", (code.upper(), name, notes))

    def crate(self, code: str) -> dict:
        c = self._one("SELECT * FROM crates WHERE code=?", (code,))
        if not c:
            raise NotFound(code)
        c["bins"] = self.bins(crate_id=c["id"])
        return c

    def update_crate(self, cid: int, **kw) -> None:
        if "code" in kw:
            kw["code"] = str(kw["code"]).upper()
        self._update("crates", cid, kw, {"code", "name", "notes"})

    def delete_crate(self, cid: int) -> None:
        self._run("DELETE FROM crates WHERE id=?", (cid,))

    def next_code(self, table: str, prefix: str) -> str:
        n = 0
        for r in self._all(f"SELECT code FROM {table} WHERE code LIKE ?", (prefix + "-%",)):
            m = re.match(rf"^{prefix}-(\d+)$", r["code"], re.I)
            if m:
                n = max(n, int(m[1]))
        return f"{prefix}-{n + 1:03d}"

    BIN_COLS = """b.*, c.name AS category, c.color, k.code AS crate, k.name AS crate_name,
                  (SELECT COUNT(*) FROM stock s JOIN items i ON i.id=s.item_id WHERE s.bin_id=b.id AND s.qty>0 AND NOT i.archived) AS kinds,
                  (SELECT COALESCE(SUM(s.qty),0) FROM stock s JOIN items i ON i.id=s.item_id WHERE s.bin_id=b.id AND i.track='count') AS pieces"""

    def bins(self, crate_id: int | None = None, category_id: int | None = None) -> list[dict]:
        sql = f"SELECT {self.BIN_COLS} FROM bins b LEFT JOIN categories c ON c.id=b.category_id LEFT JOIN crates k ON k.id=b.crate_id"
        where, args = [], []
        if crate_id is not None:
            where.append("b.crate_id=?")
            args.append(crate_id)
        if category_id is not None:
            where.append("b.category_id=?")
            args.append(category_id)
        out = self._all(sql + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY c.sort, b.code", args)
        away = self.away_bins()
        paths = {c["id"]: c["path"] for c in self.categories()}
        for b in out:
            b["category_path"] = paths.get(b["category_id"], "")
            b["away"] = away.get(b["id"])
            b["label_stale"] = b["label_printed"] is None or (b["updated"] or 0) > b["label_printed"]
        return out

    def add_bin(self, code: str = "", name: str = "", category_id: int | None = None, crate_id: int | None = None, spot: str = "",
                travels: bool = False, notes: str = "") -> str:
        code = (code or self.next_code("bins", "B")).upper()
        self._run("INSERT INTO bins (uid, code, name, category_id, crate_id, spot, travels, notes, updated) VALUES (?,?,?,?,?,?,?,?,?)",
                  (new_uid(), code, name, category_id, crate_id, spot, int(bool(travels)), notes, time.time()))
        return code

    def bin_row(self, key: str) -> dict:
        """A bin by its code (B-012) or its label's permanent uid."""
        b = self._one("SELECT * FROM bins WHERE code=? OR uid=?", (key, key.lower()))
        if not b:
            raise NotFound(key)
        return b

    def bin(self, key: str) -> dict:
        row = self.bin_row(key)
        b = next(x for x in self.bins() if x["id"] == row["id"])
        b["contents"] = self._all(f"""SELECT {self.ITEM_COLS}, s.qty FROM stock s JOIN items i ON i.id=s.item_id
                                      LEFT JOIN categories c ON c.id=i.category_id WHERE s.bin_id=? AND NOT i.archived
                                      ORDER BY i.kind, i.name""", (b["id"],))
        for it in b["contents"]:
            self._finish_item(it)
        b["trip"] = self.trip_for_bin(b["id"])
        b["audits"] = self.audits(b["id"], 5)
        return b

    def update_bin(self, bid: int, **kw) -> None:
        if "code" in kw:
            kw["code"] = str(kw["code"]).upper()
        if "travels" in kw:
            kw["travels"] = int(bool(kw["travels"]))
        self._update("bins", bid, kw, {"code", "name", "category_id", "crate_id", "spot", "travels", "notes"})

    def delete_bin(self, bid: int) -> None:
        if self._one("SELECT 1 FROM stock WHERE bin_id=? AND qty>0", (bid,)):
            raise ValueError("the bin still holds things: move them out (or merge the bin into another) first")
        self._run("DELETE FROM bins WHERE id=?", (bid,))

    def merge_bins(self, who: str, from_id: int, to_id: int) -> None:
        """Everything in one bin goes into another, and the first bin is deleted (its label then opens nothing)."""
        if from_id == to_id:
            raise ValueError("pick a different bin")
        for s in self._all("SELECT item_id, qty FROM stock WHERE bin_id=? AND qty>0", (from_id,)):
            self.move(who, s["item_id"], from_id, to_id, s["qty"])
        self._run("DELETE FROM bins WHERE id=?", (from_id,))

    def labels_printed(self, bin_ids: list[int]) -> None:
        with self.lock:
            self.db.executemany("UPDATE bins SET label_printed=? WHERE id=?", [(time.time(), b) for b in bin_ids])
            self.db.commit()

    # ------------------------------------------------------------------ items
    ITEM_COLS = """i.*, c.name AS category, c.color,
                   (SELECT CASE WHEN i.track='level' THEN COALESCE(MAX(qty),0) ELSE COALESCE(SUM(qty),0) END FROM stock WHERE item_id=i.id) AS total,
                   (SELECT COALESCE(SUM(l.qty - l.received),0) FROM order_lines l JOIN orders o ON o.id=l.order_id
                     WHERE l.item_id=i.id AND o.status IN ('requested','approved','ordered','shipped')) AS on_order,
                   (SELECT COALESCE(SUM(b.qty),0) FROM bom b JOIN robots r ON r.id=b.robot_id WHERE b.item_id=i.id AND r.active) AS on_robots"""

    @staticmethod
    def _finish_item(it: dict) -> dict:
        if it["track"] == "level":
            it["level"] = LEVELS.get(min(2, it["total"]), "out")
            it["low"] = it["total"] <= 1 and not it["on_order"]
        else:
            it["low"] = it["reorder_at"] > 0 and it["total"] + it["on_order"] < it["reorder_at"]
        return it

    SEARCH_TEXT = ("lower(i.name || ' ' || i.sku || ' ' || i.vendor || ' ' || COALESCE(c.name, '') || ' ' || COALESCE(i.notes, '') || ' ' || "
                   "i.kind || ' ' || COALESCE(i.family, '') || ' ' || COALESCE(i.profile, '') || ' ' || COALESCE(i.bore, ''))")

    def items(self, q: str = "", category_id: int | None = None, low: bool = False, archived: bool = False, kind: str = "",
              stocked: bool = False, filters: dict | None = None, limit: int | None = None, with_total: bool = False):
        """The catalog.  category_id includes everything below it; stocked = only what we have (or have on order); filters =
        {profile, bore, part, vendor, material, teeth_min, teeth_max} on the structured fields; every word of q must appear.
        All filtering happens in SQL and the stock / order totals are worked out only for the rows returned, so a catalog of tens of
        thousands of vendor parts stays fast.  limit = at most that many rows; with_total = {items, total} with the full count."""
        where, args = ["i.archived=?"], [int(archived)]
        if category_id is not None:
            ids = self.descendants(category_id)
            where.append(f"i.category_id IN ({','.join('?' * len(ids))})")
            args += ids
        for k, v in (filters or {}).items():
            if v in (None, ""):
                continue
            if k in ("profile", "bore", "part", "vendor", "material"):
                where.append(f"i.{k}=?")
                args.append(v)
            elif k == "teeth_min":
                where.append("i.teeth>=?")
                args.append(int(v))
            elif k == "teeth_max":
                where.append("i.teeth<=?")
                args.append(int(v))
        if kind:
            where.append("i.kind=?")
            args.append(kind)
        for w in (q or "").lower().split():
            where.append(f"{self.SEARCH_TEXT} LIKE ? ESCAPE '\\'")
            args.append("%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        if stocked:
            where.append("""(EXISTS (SELECT 1 FROM stock s WHERE s.item_id=i.id AND s.qty>0)
                             OR EXISTS (SELECT 1 FROM order_lines l JOIN orders o ON o.id=l.order_id WHERE l.item_id=i.id
                                        AND o.status IN ('requested','approved','ordered','shipped') AND l.qty>l.received))""")
        if low:                                         # only these can be low: a reorder point, or tracked by level
            where.append("(i.reorder_at>0 OR i.track='level')")
        base = f"FROM items i LEFT JOIN categories c ON c.id=i.category_id WHERE {' AND '.join(where)}"
        total = self._one(f"SELECT COUNT(*) AS n {base}", args)["n"] if with_total else None
        lim = int(limit) if limit and not low else None
        ids = [r["id"] for r in self._all(f"SELECT i.id {base} ORDER BY c.sort, i.profile, i.bore, i.teeth, i.width, i.name"
                                          + (" LIMIT ?" if lim else ""), args + ([lim] if lim else []))]
        rows, bins = [], {}
        for k in range(0, len(ids), 900):               # SQLite's limit on ? per statement
            chunk = ids[k:k + 900]
            marks = ",".join("?" * len(chunk))
            rows += self._all(f"SELECT {self.ITEM_COLS} FROM items i LEFT JOIN categories c ON c.id=i.category_id WHERE i.id IN ({marks})", chunk)
            for r in self._all(f"SELECT s.item_id, s.qty, b.code, i.track FROM stock s JOIN bins b ON b.id=s.bin_id JOIN items i ON i.id=s.item_id "
                               f"WHERE s.qty>0 AND s.item_id IN ({marks}) ORDER BY b.code", chunk):
                bins.setdefault(r["item_id"], []).append(r["code"] if r["track"] == "level" else f"{r['code']}×{r['qty']}")
        pos = {iid: n for n, iid in enumerate(ids)}
        rows.sort(key=lambda r: pos[r["id"]])
        for r in rows:
            r["bins"] = bins.get(r["id"], [])
            self._finish_item(r)
        if low:
            rows = [r for r in rows if r["low"]]
        return {"items": rows, "total": len(rows) if low else total} if with_total else rows

    def stock_by_item(self) -> dict:
        """{item_id: [{code, qty}]} for every bin holding something, in bin order."""
        out: dict = {}
        for r in self._all("SELECT s.item_id, b.code, s.qty FROM stock s JOIN bins b ON b.id=s.bin_id WHERE s.qty>0 ORDER BY b.code"):
            out.setdefault(r["item_id"], []).append({"code": r["code"], "qty": r["qty"]})
        return out

    def item_index(self) -> tuple[dict, dict]:
        """({part number lowercased: id}, {name lowercased: id}) over the live catalog, for matching imported rows."""
        rows = self._all("SELECT id, name, sku FROM items WHERE NOT archived ORDER BY id")
        by_sku, by_name = {}, {}
        for r in rows:
            if r["sku"]:
                by_sku.setdefault(r["sku"].lower(), r["id"])
            by_name.setdefault(r["name"].lower(), r["id"])
        return by_sku, by_name

    @staticmethod
    def _sku_key(s: str) -> str:
        return re.sub(r"[^a-z0-9]", "", str(s or "").lower())

    def find_sku(self, text: str) -> tuple[list[dict], list[dict]]:
        """(exact, close) parts for a part number a student typed, forgiving dashes, spaces, case, the vendor prefix and leading
        zeros: WCP-1754, wcp1754 and 1754 are WCP-1754; 21-3024 is REV-21-3024; 54 is WCP-0054.  `close` (only when nothing is
        exact) are the part numbers that contain what was typed: offered as choices, never added on their own, so a typo can
        not quietly stock the wrong part."""
        key = self._sku_key(text)
        if len(key) < 2:
            return [], []
        rows = self._all("SELECT id, sku FROM items WHERE NOT archived AND sku<>''")
        bare = lambda k: re.sub(r"^(wcp|rev|ttb|am|ctr|vex|tb)", "", k).lstrip("0")
        exact = [r["id"] for r in rows if key == self._sku_key(r["sku"]) or bare(key) == bare(self._sku_key(r["sku"]))]
        if exact:
            return [self.item(i) for i in exact], []
        close = [r["id"] for r in rows if len(key) >= 3 and key in self._sku_key(r["sku"])][:12]
        return [], [self.item(i) for i in close]

    def inventory(self) -> list[dict]:
        """Everything in every bin, bin by bin: the complete list of what we have and where."""
        return self._all("""SELECT b.code AS bin, b.name AS bin_name, b.spot, cb.name AS bin_category, i.id AS item_id, i.name, i.sku, i.url,
                                   i.vendor, i.kind, i.track, ci.name AS category, i.profile, i.teeth, i.width, i.bore, s.qty, i.unit_cost
                            FROM stock s JOIN bins b ON b.id=s.bin_id JOIN items i ON i.id=s.item_id
                            LEFT JOIN categories cb ON cb.id=b.category_id LEFT JOIN categories ci ON ci.id=i.category_id
                            WHERE s.qty>0 AND NOT i.archived ORDER BY b.code, i.kind, i.name""")

    def facets(self, category_id: int | None = None) -> dict:
        """The values the structured fields take (under a category), for the filter menus."""
        where, args = "WHERE NOT archived", []
        if category_id is not None:
            ids = self.descendants(category_id)
            where += f" AND category_id IN ({','.join('?' * len(ids))})"
            args = ids
        out = {}
        for k in ("profile", "bore", "part", "vendor", "material"):
            out[k] = [r[k] for r in self._all(f"SELECT {k}, COUNT(*) AS n FROM items {where} AND {k}<>'' GROUP BY {k} ORDER BY n DESC", args)]
        return out

    ITEM_FIELDS = ("kind", "track", "sku", "vendor", "url", "category_id", "unit", "unit_cost", "reorder_at", "pit_min", "notes",
                   "family", "part", "profile", "teeth", "width", "bore", "material")

    def add_item(self, name: str, **kw) -> int:
        now = time.time()
        cols = {k: v for k, v in kw.items() if k in self.ITEM_FIELDS}
        cat = self.category(cols.get("category_id"))
        if cat:                                   # a tool category makes a tool, a fastener category a level-only item, unless told
            cols.setdefault("kind", cat["kind"])
            cols.setdefault("track", cat["track"])
        cols.update(name=name, created=now, updated=now)
        return self._run(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))

    def item(self, iid: int) -> dict:
        it = self._one(f"SELECT {self.ITEM_COLS} FROM items i LEFT JOIN categories c ON c.id=i.category_id WHERE i.id=?", (iid,))
        if not it:
            raise NotFound(iid)
        it["stock"] = self._all("""SELECT b.id AS bin_id, b.uid, b.code, b.name, s.qty, b.travels, k.code AS crate FROM stock s
                                   JOIN bins b ON b.id=s.bin_id LEFT JOIN crates k ON k.id=b.crate_id
                                   WHERE s.item_id=? ORDER BY b.code""", (iid,))
        it["orders"] = self._all("""SELECT o.id, o.vendor, o.status, o.requested_by, o.created, l.qty, l.received, l.unit_price
                                    FROM order_lines l JOIN orders o ON o.id=l.order_id WHERE l.item_id=? ORDER BY o.created DESC""", (iid,))
        it["robots"] = self._all("""SELECT r.id, r.name, r.active, b.qty, b.subsystem FROM bom b JOIN robots r ON r.id=b.robot_id
                                    WHERE b.item_id=? ORDER BY r.name""", (iid,))
        it["wishes"] = [w for w in self.wishes(include_done=False) if w["item_id"] == iid]
        it["moves"] = self.moves(item_id=iid, limit=40)
        return self._finish_item(it)

    def update_item(self, iid: int, **kw) -> None:
        if "archived" in kw:
            kw["archived"] = int(bool(kw["archived"]))
        self._update("items", iid, kw, {*self.ITEM_FIELDS, "name", "archived"})

    def delete_item(self, iid: int) -> None:
        """A wrong entry goes: its stock counts, robot lists, trip ticks and history go with it, and a wish for it keeps its own text.
        Refused while it is on an order or a receipt, so what was bought stays true (archive it instead)."""
        if not self._one("SELECT 1 FROM items WHERE id=?", (iid,)):
            raise NotFound(iid)
        o = self._one("SELECT order_id FROM order_lines WHERE item_id=? ORDER BY order_id LIMIT 1", (iid,))
        if o or self._one("SELECT 1 FROM purchases WHERE item_id=?", (iid,)):
            raise ValueError((f"it is on order #{o['order_id']}" if o else "it is on a receipt") + ": archive it instead")
        with self.db:
            self.db.execute("DELETE FROM moves WHERE item_id=?", (iid,))
            self.db.execute("DELETE FROM items WHERE id=?", (iid,))

    # ------------------------------------------------------------------ the duplicate guard
    _normed: tuple = (None, [])

    def _normed_items(self) -> list:
        """[(id, normalised name, normalised part number)] of the live catalog, kept until the catalog changes (count, newest edit or
        archive): the duplicate check runs as a student types, over tens of thousands of vendor parts."""
        stamp = tuple(self._one("SELECT COUNT(*) AS n, MAX(updated) AS u, SUM(archived) AS a FROM items").values())
        if self._normed[0] != stamp:
            rows = self._all("SELECT id, name, sku FROM items WHERE NOT archived")
            self._normed = (stamp, [(r["id"], norm(r["name"]), norm(r["sku"])) for r in rows])
        return self._normed[1]

    def find_similar(self, name: str = "", sku: str = "", exclude_item: int | None = None, exclude_wish: int | None = None) -> dict:
        """Catalog items, open order lines and open wishes that look like the same thing: the same part number, or a name that
        contains the other or reads nearly the same.  Each item comes with its stock, what is on order and who asked."""
        n, k = norm(name), norm(sku)
        hits = []
        m = difflib.SequenceMatcher(None)
        m.set_seq2(n)                                    # the typed name is indexed once, not once per catalog part
        for iid, nn, ki in self._normed_items():
            if iid == exclude_item:
                continue
            if k and ki and k == ki:
                hits.append((0, iid, "same part number"))
            elif similar(n, nn, m):
                hits.append((1, iid, "similar name"))
        items = []
        for _rank, iid, why in sorted(hits)[:6]:
            it = self.item(iid)
            items.append({"id": iid, "name": it["name"], "sku": it["sku"], "vendor": it["vendor"], "why": why, "total": it["total"],
                          "track": it["track"], "level": it.get("level"), "on_order": it["on_order"],
                          "bins": [s["code"] for s in it["stock"] if s["qty"] > 0], "orders": [o for o in it["orders"] if o["status"] in OPEN]})
        lines = []
        for ln in self._all("""SELECT l.*, o.status, o.requested_by, o.vendor, o.created FROM order_lines l JOIN orders o ON o.id=l.order_id
                               WHERE l.item_id IS NULL AND o.status IN ('requested','approved','ordered','shipped')"""):
            if (k and norm(ln["sku"]) == k) or similar(n, norm(ln["description"])):
                lines.append({"order_id": ln["order_id"], "description": ln["description"], "sku": ln["sku"], "qty": ln["qty"],
                              "status": ln["status"], "requested_by": ln["requested_by"], "vendor": ln["vendor"], "created": ln["created"]})
        wishes = [w for w in self.wishes(include_done=False) if w["id"] != exclude_wish and not w["order_id"]
                  and ((k and norm(w["sku"]) == k) or similar(n, norm(w["description"])))]
        return {"items": items, "lines": lines, "wishes": wishes[:6]}

    # ------------------------------------------------------------------ stock
    def _stock(self, item_id: int, bin_id: int) -> int:
        r = self._one("SELECT qty FROM stock WHERE item_id=? AND bin_id=?", (item_id, bin_id))
        return r["qty"] if r else 0

    def adjust(self, who: str, item_id: int, bin_id: int, delta: int | None = None, set_to: int | None = None, reason: str = "take",
               note: str = "", ref: str = "") -> int:
        """Change how many of an item a bin holds, by `delta` or to `set_to` (a count, or a level 0-2), and log it.  Never below 0."""
        with self.lock:
            it = self._one("SELECT track FROM items WHERE id=?", (item_id,))
            if not it:
                raise NotFound(item_id)
            if not self._one("SELECT 1 FROM bins WHERE id=?", (bin_id,)):
                raise NotFound(bin_id)
            have = self._stock(item_id, bin_id)
            new = int(set_to) if set_to is not None else have + int(delta or 0)
            if new < 0:
                raise ValueError(f"the bin only holds {have}")
            if it["track"] == "level" and set_to is not None:
                new = min(2, new)
            self.db.execute("INSERT INTO stock (item_id, bin_id, qty) VALUES (?,?,?) ON CONFLICT(item_id, bin_id) DO UPDATE SET qty=excluded.qty",
                            (item_id, bin_id, new))
            self.db.execute("INSERT INTO moves (ts, who, item_id, bin_id, delta, qty_after, reason, note, ref) VALUES (?,?,?,?,?,?,?,?,?)",
                            (time.time(), who, item_id, bin_id, new - have, new, reason, note, ref))
            self.db.commit()
            return new

    def move(self, who: str, item_id: int, from_bin: int, to_bin: int, qty: int) -> None:
        with self.lock:
            if qty <= 0:
                raise ValueError("move at least one")
            if from_bin == to_bin:
                raise ValueError("that is the same bin")
            if self._stock(item_id, from_bin) < qty:
                raise ValueError(f"the bin only holds {self._stock(item_id, from_bin)}")
            to_code = self._one("SELECT code FROM bins WHERE id=?", (to_bin,))
            from_code = self._one("SELECT code FROM bins WHERE id=?", (from_bin,))
            if not to_code or not from_code:
                raise NotFound(to_bin)
            self.adjust(who, item_id, from_bin, -qty, reason="move", note=f"to {to_code['code']}")
            self.adjust(who, item_id, to_bin, qty, reason="move", note=f"from {from_code['code']}")
            self._run("DELETE FROM stock WHERE item_id=? AND bin_id=? AND qty=0", (item_id, from_bin))

    def moves(self, item_id: int | None = None, bin_id: int | None = None, limit: int = 100) -> list[dict]:
        sql = """SELECT m.*, i.name AS item, i.track, b.code AS bin FROM moves m LEFT JOIN items i ON i.id=m.item_id
                 LEFT JOIN bins b ON b.id=m.bin_id"""
        where, args = [], []
        if item_id is not None:
            where.append("m.item_id=?")
            args.append(item_id)
        if bin_id is not None:
            where.append("m.bin_id=?")
            args.append(bin_id)
        return self._all(sql + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY m.ts DESC, m.id DESC LIMIT ?", (*args, limit))

    # ------------------------------------------------------------------ inventory checks
    def check_bin(self, who: str, bin_id: int, found: list[dict], note: str = "") -> dict:
        """Someone looked in the bin.  found = [{item_id, qty}] for everything they saw (a count, or a level 0-2); an item the bin
        should hold that is not in the list is missing (0).  Differences become stock corrections; the bin is marked checked."""
        with self.lock:
            expected = {r["item_id"]: r["qty"] for r in self._all("SELECT item_id, qty FROM stock WHERE bin_id=? AND qty>0", (bin_id,))}
            seen = {int(f["item_id"]): max(0, int(f["qty"])) for f in found}
            changes = []
            for iid in sorted(set(expected) | set(seen)):
                was, now = expected.get(iid, 0), seen.get(iid, 0)
                if was != now:
                    self.adjust(who, iid, bin_id, set_to=now, reason="check", note=note[:120])
                    name = self._one("SELECT name FROM items WHERE id=?", (iid,))
                    changes.append({"item_id": iid, "name": name["name"] if name else "?", "was": was, "now": now})
            now_ts = time.time()
            self.db.execute("INSERT INTO audits (bin_id, ts, who, ok, changes, note) VALUES (?,?,?,?,?,?)",
                            (bin_id, now_ts, who, int(not changes), json.dumps(changes), note[:500]))
            self.db.execute("UPDATE bins SET checked_at=?, checked_by=? WHERE id=?", (now_ts, who, bin_id))
            self.db.commit()
        return {"ok": not changes, "changes": changes}

    def audits(self, bin_id: int | None = None, limit: int = 50) -> list[dict]:
        rows = self._all("""SELECT a.*, b.code FROM audits a JOIN bins b ON b.id=a.bin_id""" + (" WHERE a.bin_id=?" if bin_id else "")
                         + " ORDER BY a.ts DESC LIMIT ?", (bin_id, limit) if bin_id else (limit,))
        for r in rows:
            r["changes"] = json.loads(r["changes"] or "[]")
        return rows

    def check_status(self) -> dict:
        """The inventory-check round: every bin should be looked at every `days` days.  Never-checked and oldest first."""
        days = int(self.get_meta("check_days", 60))
        cut = time.time() - days * 86400
        bins = sorted(self.bins(), key=lambda b: b["checked_at"] or 0)
        for b in bins:
            b["due"] = (b["checked_at"] or 0) < cut
        done = sum(1 for b in bins if not b["due"])
        return {"days": days, "bins": bins, "done": done, "total": len(bins), "recent": self.audits(limit=20)}

    # ------------------------------------------------------------------ robots
    def robots(self) -> list[dict]:
        return self._all("""SELECT r.*, (SELECT COUNT(*) FROM bom WHERE robot_id=r.id) AS lines,
                                   (SELECT COALESCE(SUM(b.qty * i.unit_cost),0) FROM bom b JOIN items i ON i.id=b.item_id WHERE b.robot_id=r.id) AS value
                            FROM robots r ORDER BY r.active DESC, r.name""")

    def add_robot(self, name: str, season: str = "", notes: str = "") -> int:
        return self._run("INSERT INTO robots (name, season, notes) VALUES (?,?,?)", (name, season, notes))

    def robot(self, rid: int) -> dict:
        r = self._one("SELECT * FROM robots WHERE id=?", (rid,))
        if not r:
            raise NotFound(rid)
        r["bom"] = [self._finish_item(x) for x in self._all(f"""SELECT {self.ITEM_COLS}, b.qty AS used, b.subsystem FROM bom b
                                                               JOIN items i ON i.id=b.item_id LEFT JOIN categories c ON c.id=i.category_id
                                                               WHERE b.robot_id=? ORDER BY b.subsystem, i.name""", (rid,))]
        return r

    def update_robot(self, rid: int, **kw) -> None:
        if "active" in kw:
            kw["active"] = int(bool(kw["active"]))
        self._update("robots", rid, kw, {"name", "season", "notes", "active"})

    def delete_robot(self, rid: int) -> None:
        self._run("DELETE FROM robots WHERE id=?", (rid,))

    def set_bom(self, rid: int, item_id: int, qty: int, subsystem: str = "") -> None:
        if qty <= 0:
            self._run("DELETE FROM bom WHERE robot_id=? AND item_id=? AND subsystem=?", (rid, item_id, subsystem))
        else:
            self._run("INSERT OR REPLACE INTO bom VALUES (?,?,?,?)", (rid, item_id, qty, subsystem))

    # ------------------------------------------------------------------ wish list
    WISH_FIELDS = ("needed_by", "purpose", "description", "sku", "vendor", "url", "qty", "unit_price", "lead_days", "need_date",
                   "priority", "item_id", "notes", "dropped")

    def wishes(self, include_done: bool = True) -> list[dict]:
        rows = self._all("""SELECT w.*, o.status AS order_status, o.vendor AS order_vendor FROM wishes w
                            LEFT JOIN orders o ON o.id=w.order_id ORDER BY w.dropped, w.need_date='' , w.need_date, w.created""")
        for w in rows:
            w["state"] = "dropped" if w["dropped"] else (w["order_status"] or "wish")
            w["ordered"] = w["order_status"] in ("ordered", "shipped", "received")
            w["total"] = round(w["qty"] * w["unit_price"], 2)
            w["order_by"] = ""
            if w["need_date"] and w["lead_days"]:
                try:
                    t = time.mktime(time.strptime(w["need_date"], "%Y-%m-%d")) - w["lead_days"] * 86400
                    w["order_by"] = time.strftime("%Y-%m-%d", time.localtime(t))
                except ValueError:
                    pass
        if not include_done:
            rows = [w for w in rows if w["state"] in ("wish", "requested", "approved")]
        return rows

    def add_wish(self, who: str, **kw) -> int:
        cols = {k: v for k, v in kw.items() if k in self.WISH_FIELDS}
        it = self._one("SELECT * FROM items WHERE id=?", (cols["item_id"],)) if cols.get("item_id") else None
        if it:                                   # a wish for a catalog part: what the student left blank comes from the catalog
            for k, src in (("description", "name"), ("sku", "sku"), ("vendor", "vendor"), ("url", "url"), ("unit_price", "unit_cost")):
                if not cols.get(k):
                    cols[k] = it[src]
        now = time.time()
        cols.update(who=who, created=now, updated=now)
        return self._run(f"INSERT INTO wishes ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))

    def wish(self, wid: int) -> dict:
        w = next((x for x in self.wishes() if x["id"] == wid), None)
        if not w:
            raise NotFound(wid)
        return w

    def update_wish(self, wid: int, **kw) -> None:
        if "dropped" in kw:
            kw["dropped"] = int(bool(kw["dropped"]))
        self._update("wishes", wid, kw, set(self.WISH_FIELDS))

    def delete_wish(self, wid: int) -> None:
        self._run("DELETE FROM wishes WHERE id=?", (wid,))

    def order_wishes(self, who: str, wish_ids: list[int], vendor: str = "", reason: str = "") -> int:
        """The picked wishes become one order request (one line each), linked back so the wish list shows it is on its way."""
        ws = [self.wish(i) for i in wish_ids]
        if not ws:
            raise ValueError("pick at least one wish")
        if any(w["order_id"] for w in ws):
            raise ValueError("some of these are already on an order")
        vendor = vendor or next((w["vendor"] for w in ws if w["vendor"]), "")
        if not vendor:
            raise ValueError("which vendor?")
        lines = [{"item_id": w["item_id"], "description": w["description"], "sku": w["sku"], "url": w["url"], "qty": w["qty"],
                  "unit_price": w["unit_price"]} for w in ws]
        reason = reason or "; ".join(sorted({w["purpose"] for w in ws if w["purpose"]}))[:500]
        oid = self.add_order(who, vendor, lines, reason, confirm=True)
        with self.lock:
            self.db.executemany("UPDATE wishes SET order_id=?, updated=? WHERE id=?", [(oid, time.time(), w["id"]) for w in ws])
            self.db.commit()
        self._log_order(oid, who, "from the wish list: " + ", ".join(f"#{w['id']}" for w in ws))
        return oid

    # ------------------------------------------------------------------ orders
    def orders(self, status: str = "") -> list[dict]:
        sql = """SELECT o.*, r.name AS robot,
                        (SELECT COUNT(*) FROM order_lines WHERE order_id=o.id) AS lines,
                        (SELECT COALESCE(SUM(qty*unit_price),0) FROM order_lines WHERE order_id=o.id) AS subtotal,
                        (SELECT COUNT(*) FROM documents WHERE order_id=o.id) AS docs
                 FROM orders o LEFT JOIN robots r ON r.id=o.robot_id"""
        rows = self._all(sql + (" WHERE o.status=?" if status else "") + " ORDER BY o.updated DESC", (status,) if status else ())
        for o in rows:
            o["total"] = round(o["subtotal"] + o["shipping"] + o["tax"], 2)
            o["history"] = json.loads(o["history"] or "[]")
        return rows

    def order(self, oid: int) -> dict:
        o = next((x for x in self.orders() if x["id"] == oid), None)
        if not o:
            raise NotFound(oid)
        o["items"] = self._all("""SELECT l.*, i.name AS item_name, i.track,
                                         (SELECT COALESCE(SUM(qty),0) FROM stock WHERE item_id=l.item_id) AS in_stock
                                  FROM order_lines l LEFT JOIN items i ON i.id=l.item_id WHERE l.order_id=? ORDER BY l.id""", (oid,))
        o["documents"] = self.documents(order_id=oid)
        o["wishes"] = self._all("SELECT id, who, purpose, description FROM wishes WHERE order_id=?", (oid,))
        return o

    def _log_order(self, oid: int, who: str, what: str) -> None:
        o = self._one("SELECT history FROM orders WHERE id=?", (oid,))
        h = json.loads(o["history"] or "[]") + [{"ts": time.time(), "who": who, "what": what}]
        self._run("UPDATE orders SET history=?, updated=? WHERE id=?", (json.dumps(h), time.time(), oid))

    def open_lines_for(self, item_id: int | None, sku: str = "", exclude_order: int | None = None) -> list[dict]:
        rows = self._all("""SELECT l.order_id, l.qty, l.received, l.description, l.sku, o.status, o.requested_by, o.vendor, o.created
                            FROM order_lines l JOIN orders o ON o.id=l.order_id
                            WHERE o.status IN ('requested','approved','ordered','shipped')
                              AND ((? IS NOT NULL AND l.item_id=?) OR (?<>'' AND l.item_id IS NULL AND lower(l.sku)=lower(?)))""",
                         (item_id, item_id, sku, sku))
        return [r for r in rows if r["order_id"] != exclude_order]

    def add_order(self, who: str, vendor: str, lines: list[dict], reason: str = "", robot_id: int | None = None,
                  confirm: bool = False) -> int:
        if not lines:
            raise ValueError("an order needs at least one line")
        if not confirm:
            self._check_dupes(lines, None)
        now = time.time()
        oid = self._run("INSERT INTO orders (vendor, status, requested_by, robot_id, reason, created, updated) VALUES (?,?,?,?,?,?,?)",
                        (vendor, "requested", who, robot_id, reason, now, now))
        for ln in lines:
            self._insert_line(oid, ln)
        self._log_order(oid, who, "requested")
        return oid

    def _check_dupes(self, lines: list[dict], order_id: int | None) -> None:
        dupes = []
        for ln in lines:
            hits = self.open_lines_for(ln.get("item_id"), ln.get("sku", ""), order_id)
            if hits:
                name = ln.get("description") or (self.item(ln["item_id"])["name"] if ln.get("item_id") else ln.get("sku"))
                dupes.append({"line": name, "open": hits})
        if dupes:
            raise Conflict("already on an open order: " + "; ".join(
                f"{d['line']} (order #{d['open'][0]['order_id']}, {d['open'][0]['status']}, {d['open'][0]['qty']} by "
                f"{d['open'][0]['requested_by'] or '?'})" for d in dupes), {"duplicates": dupes})

    def _insert_line(self, oid: int, ln: dict) -> int:
        qty = int(ln.get("qty") or 0)
        if qty <= 0:
            raise ValueError("each line needs a quantity of at least 1")
        item_id = ln.get("item_id")
        desc, sku, url, price = str(ln.get("description") or ""), str(ln.get("sku") or ""), str(ln.get("url") or ""), float(ln.get("unit_price") or 0)
        if item_id is not None:
            it = self._one("SELECT * FROM items WHERE id=?", (item_id,))
            if not it:
                raise NotFound(item_id)
            desc, sku, url = desc or it["name"], sku or it["sku"], url or it["url"]
            price = price or it["unit_cost"]
        elif not desc:
            raise ValueError("a line needs a catalog item or a description")
        return self._run("INSERT INTO order_lines (order_id, item_id, description, sku, url, qty, unit_price) VALUES (?,?,?,?,?,?,?)",
                         (oid, item_id, desc[:200], sku[:80], url[:400], qty, price))

    def add_line(self, who: str, oid: int, line: dict, confirm: bool = False) -> int:
        o = self._one("SELECT status FROM orders WHERE id=?", (oid,))
        if not o:
            raise NotFound(oid)
        if o["status"] not in ("requested", "approved"):
            raise ValueError(f"the order is already {o['status']}: start a new request")
        if not confirm:
            self._check_dupes([line], oid)
        lid = self._insert_line(oid, line)
        self._log_order(oid, who, f"added {line.get('qty')} × {line.get('description') or line.get('item_id')}")
        return lid

    def delete_line(self, who: str, oid: int, lid: int) -> None:
        o = self._one("SELECT status FROM orders WHERE id=?", (oid,))
        if not o:
            raise NotFound(oid)
        if o["status"] not in ("requested", "approved"):
            raise ValueError(f"the order is already {o['status']}")
        self._run("DELETE FROM order_lines WHERE id=? AND order_id=?", (lid, oid))
        self._log_order(oid, who, f"removed line {lid}")

    def update_order(self, who: str, oid: int, **kw) -> None:
        cols = {k: v for k, v in kw.items() if k in ("vendor", "reason", "order_no", "tracking", "shipping", "tax", "robot_id")}
        if not cols:
            return
        if not self._one("SELECT 1 FROM orders WHERE id=?", (oid,)):
            raise NotFound(oid)
        self._run(f"UPDATE orders SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), oid))
        self._log_order(oid, who, "edited " + ", ".join(cols))

    def set_status(self, who: str, oid: int, status: str) -> None:
        o = self._one("SELECT status FROM orders WHERE id=?", (oid,))
        if not o:
            raise NotFound(oid)
        if status not in ORDER_FLOW + ["cancelled"]:
            raise ValueError(f"unknown status {status}")
        if status == "received":
            raise ValueError("receive the lines into bins instead (that sets it to received)")
        self._run("UPDATE orders SET status=? WHERE id=?", (status, oid))
        if status == "cancelled":                       # its wishes go back on the wish list
            self._run("UPDATE wishes SET order_id=NULL WHERE order_id=?", (oid,))
        self._log_order(oid, who, status)

    def receive(self, who: str, oid: int, got: list[dict]) -> dict:
        """[{line_id, qty, bin_id}]: the parts go into the bins as stock.  A line with no catalog item becomes one (named after the
        line).  The order is received once every line has all its parts."""
        o = self.order(oid)
        if o["status"] in ("requested", "cancelled"):
            raise ValueError(f"the order is {o['status']}: it cannot have arrived")
        lines = {ln["id"]: ln for ln in o["items"]}
        for g in got:
            ln = lines.get(int(g["line_id"]))
            if not ln:
                raise NotFound(g["line_id"])
            n = int(g.get("qty") or 0)
            if n <= 0:
                continue
            if n > ln["qty"] - ln["received"]:
                raise ValueError(f"{ln['description']}: only {ln['qty'] - ln['received']} still to come")
            item_id = ln["item_id"]
            if item_id is None:
                b = self._one("SELECT category_id FROM bins WHERE id=?", (int(g["bin_id"]),))
                item_id = self.add_item(ln["description"], sku=ln["sku"], vendor=o["vendor"], url=ln["url"], unit_cost=ln["unit_price"],
                                        category_id=b["category_id"] if b else None)
                self._run("UPDATE order_lines SET item_id=? WHERE id=?", (item_id, ln["id"]))
                self._run("UPDATE wishes SET item_id=? WHERE order_id=? AND item_id IS NULL AND description=?", (item_id, oid, ln["description"]))
            track = self._one("SELECT track FROM items WHERE id=?", (item_id,))["track"]
            if track == "level":                        # a box of screws arrived: the bin is full again
                self.adjust(who, item_id, int(g["bin_id"]), set_to=2, reason="receive", ref=f"order #{oid}")
            else:
                self.adjust(who, item_id, int(g["bin_id"]), n, reason="receive", ref=f"order #{oid}")
            self._run("UPDATE order_lines SET received=received+? WHERE id=?", (n, ln["id"]))
            if ln["unit_price"]:
                self._run("UPDATE items SET unit_cost=? WHERE id=? AND unit_cost=0", (ln["unit_price"], item_id))
        left = self._one("SELECT COALESCE(SUM(qty-received),0) AS n FROM order_lines WHERE order_id=?", (oid,))["n"]
        if left == 0:
            self._run("UPDATE orders SET status='received' WHERE id=?", (oid,))
            self._log_order(oid, who, "received (all of it)")
        else:
            self._log_order(oid, who, f"received part of it ({left} still to come)")
        return self.order(oid)

    def delete_order(self, oid: int) -> None:
        self._run("UPDATE wishes SET order_id=NULL WHERE order_id=?", (oid,))
        self._run("DELETE FROM orders WHERE id=?", (oid,))

    # ------------------------------------------------------------------ documents: invoices, receipts, quotes
    def add_document(self, who: str, filename: str, data: bytes, mime: str, **kw) -> int:
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)[-80:] or "file"
        cols = {k: v for k, v in kw.items() if k in ("order_id", "kind", "vendor", "doc_date", "amount", "title", "notes")}
        cols.update(ts=time.time(), who=who, filename=filename[:200], stored="", mime=mime[:80], size=len(data))
        did = self._run(f"INSERT INTO documents ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))
        stored = f"{did:05d}_{safe}"
        (self.docs_dir / stored).write_bytes(data)
        self._run("UPDATE documents SET stored=? WHERE id=?", (stored, did))
        if cols.get("order_id"):
            self._log_order(cols["order_id"], who, f"attached {cols.get('kind', 'document')}: {filename[:60]}")
        return did

    def replace_document_file(self, did: int, data: bytes, mime: str) -> None:
        """The stored file, replaced (with its private parts blacked out): written beside it, then moved over it."""
        d = self.document(did)
        f = self.docs_dir / d["stored"]
        tmp = f.with_name(f.name + ".new")
        tmp.write_bytes(data)
        tmp.replace(f)
        self.update_document(did, size=len(data), mime=mime)

    def documents(self, q: str = "", order_id: int | None = None, kind: str = "", year: str = "") -> list[dict]:
        sql = """SELECT d.id, d.ts, d.who, d.order_id, d.kind, d.vendor, d.doc_date, d.amount, d.title, d.filename, d.stored, d.mime, d.size,
                        d.notes, d.buyer, d.order_no, d.read_status, d.read_note, d.read_how, d.read_at, d.redacted,
                        o.vendor AS order_vendor, o.status AS order_status,
                        (SELECT COUNT(*) FROM purchases p WHERE p.doc_id=d.id) AS lines
                 FROM documents d LEFT JOIN orders o ON o.id=d.order_id"""
        where, args = [], []
        if order_id is not None:
            where.append("d.order_id=?")
            args.append(order_id)
        if kind:
            where.append("d.kind=?")
            args.append(kind)
        if year:
            where.append("(d.doc_date LIKE ? OR (d.doc_date='' AND strftime('%Y', d.ts, 'unixepoch')=?))")
            args += [year + "%", year]
        rows = self._all(sql + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY COALESCE(NULLIF(d.doc_date,''), date(d.ts,'unixepoch')) DESC, d.id DESC", args)
        if q:
            words = q.lower().split()
            bought = {}
            for p in self._all("SELECT doc_id, sku, description FROM purchases"):
                bought[p["doc_id"]] = bought.get(p["doc_id"], "") + f" {p['sku']} {p['description']}"
            rows = [r for r in rows if all(w in f"{r['title']} {r['vendor']} {r['order_vendor'] or ''} {r['filename']} {r['notes']} "
                                                f"{r['kind']} #{r['order_id'] or ''} {r['order_no']} {r['buyer']} {bought.get(r['id'], '')}".lower()
                                           for w in words)]
        return rows

    def document(self, did: int) -> dict:
        d = self._one("SELECT * FROM documents WHERE id=?", (did,))
        if not d:
            raise NotFound(did)
        return d

    def update_document(self, did: int, **kw) -> None:
        self.document(did)
        cols = {k: v for k, v in kw.items() if k in ("order_id", "kind", "vendor", "doc_date", "amount", "title", "notes", "buyer",
                                                       "order_no", "read_status", "read_note", "read_how", "read_at", "read_text",
                                                       "redacted", "size", "mime")}
        if cols:
            self._run(f"UPDATE documents SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), did))

    def delete_document(self, did: int) -> None:
        d = self.document(did)
        (self.docs_dir / d["stored"]).unlink(missing_ok=True)
        self._run("DELETE FROM purchases WHERE doc_id=?", (did,))
        self._run("DELETE FROM documents WHERE id=?", (did,))

    # ------------------------------------------------------------------ purchased items: the lines read off invoices and receipts
    def set_purchases(self, did: int, lines: list[dict]) -> None:
        """Replace what a document says was bought.  A line whose part number is in the catalog is linked to that part."""
        self.document(did)
        rows = []
        for n, ln in enumerate(lines):
            exact, _ = self.find_sku(ln.get("sku") or "") if (ln.get("sku") or "") else ([], [])
            rows.append((did, n, str(ln.get("sku") or "")[:60], str(ln.get("description") or "")[:300], float(ln.get("qty") or 0),
                         float(ln.get("unit_price") or 0), float(ln.get("total") if ln.get("total") not in (None, "") else
                                                                 float(ln.get("qty") or 0) * float(ln.get("unit_price") or 0)),
                         exact[0]["id"] if len(exact) == 1 else None))
        with self.lock:
            self.db.execute("DELETE FROM purchases WHERE doc_id=?", (did,))
            self.db.executemany("INSERT INTO purchases (doc_id, line, sku, description, qty, unit_price, total, item_id) VALUES (?,?,?,?,?,?,?,?)", rows)
            self.db.commit()

    def doc_purchases(self, did: int) -> list[dict]:
        return self._all("SELECT * FROM purchases WHERE doc_id=? ORDER BY line", (did,))

    def purchases(self, q: str = "", year: str = "") -> list[dict]:
        """Everything bought, newest first: each line with its document's date, vendor, order number and buyer."""
        rows = self._all("""SELECT p.*, d.kind, d.filename, d.order_id, d.order_no, d.read_status,
                                   COALESCE(NULLIF(d.doc_date,''), date(d.ts,'unixepoch')) AS date,
                                   COALESCE(NULLIF(d.vendor,''), o.vendor, '') AS vendor, COALESCE(NULLIF(d.buyer,''), d.who, '') AS buyer
                            FROM purchases p JOIN documents d ON d.id=p.doc_id LEFT JOIN orders o ON o.id=d.order_id
                            ORDER BY date DESC, p.doc_id DESC, p.line""")
        if year:
            rows = [r for r in rows if r["date"].startswith(year)]
        if q:
            words = q.lower().split()
            rows = [r for r in rows if all(w in f"{r['sku']} {r['description']} {r['vendor']} {r['buyer']} {r['date']} {r['order_no']} "
                                                f"{r['filename']}".lower() for w in words)]
        return rows

    # ------------------------------------------------------------------ budget
    def budget(self) -> dict:
        b = self.get_meta("budget", {"season": "", "amount": 0.0})
        sums = {s: 0.0 for s in ORDER_FLOW + ["cancelled"]}
        by_vendor: dict = {}
        for o in self.orders():
            sums[o["status"]] = sums.get(o["status"], 0.0) + o["total"]
            if o["status"] in SPENT:
                by_vendor[o["vendor"]] = by_vendor.get(o["vendor"], 0.0) + o["total"]
        # receipts with no order (a hardware-store run paid on the spot) are money spent too
        loose = self._all("SELECT vendor, amount FROM documents WHERE order_id IS NULL AND kind='receipt' AND amount>0")
        for r in loose:
            by_vendor[r["vendor"] or "(receipt)"] = by_vendor.get(r["vendor"] or "(receipt)", 0.0) + r["amount"]
        spent = sum(sums[s] for s in SPENT) + sum(r["amount"] for r in loose)
        wish = sum(w["total"] for w in self.wishes(include_done=False) if not w["order_id"])
        return {**b, "spent": round(spent, 2), "approved": round(sums["approved"], 2), "requested": round(sums["requested"], 2),
                "wished": round(wish, 2), "receipts": round(sum(r["amount"] for r in loose), 2),
                "left": round(float(b.get("amount") or 0) - spent - sums["approved"], 2),
                "by_vendor": sorted(({"vendor": k, "spent": round(v, 2)} for k, v in by_vendor.items()), key=lambda x: -x["spent"])}

    # ------------------------------------------------------------------ trips (shop <-> pit)
    def trips(self) -> list[dict]:
        return self._all("""SELECT t.*, (SELECT COUNT(*) FROM trip_bins WHERE trip_id=t.id) AS bins,
                                   (SELECT COUNT(*) FROM trip_bins WHERE trip_id=t.id AND packed_at IS NOT NULL) AS packed,
                                   (SELECT COUNT(*) FROM trip_bins WHERE trip_id=t.id AND back_at IS NOT NULL) AS back
                            FROM trips t ORDER BY t.created DESC""")

    def active_trip(self) -> dict | None:
        return self._one("SELECT * FROM trips WHERE status<>'closed' ORDER BY created DESC LIMIT 1")

    def add_trip(self, name: str) -> int:
        if self.active_trip():
            raise ValueError("finish (close) the current trip first")
        tid = self._run("INSERT INTO trips (name, status, created) VALUES (?,?,?)", (name, "packing", time.time()))
        with self.lock:                                   # the packing list: every bin marked as travelling
            self.db.executemany("INSERT INTO trip_bins (trip_id, bin_id) VALUES (?,?)",
                                [(tid, r["id"]) for r in self.db.execute("SELECT id FROM bins WHERE travels").fetchall()])
            self.db.commit()
        return tid

    def trip(self, tid: int) -> dict:
        t = self._one("SELECT * FROM trips WHERE id=?", (tid,))
        if not t:
            raise NotFound(tid)
        t["bins"] = self._all("""SELECT tb.*, b.code, b.uid, b.name, b.spot, c.name AS category, c.color, k.code AS crate, k.name AS crate_name
                                 FROM trip_bins tb JOIN bins b ON b.id=tb.bin_id LEFT JOIN categories c ON c.id=b.category_id
                                 LEFT JOIN crates k ON k.id=b.crate_id WHERE tb.trip_id=? ORDER BY k.code, c.sort, b.code""", (tid,))
        t["items"] = self.trip_items(tid)
        return t

    def trip_items(self, tid: int) -> list[dict]:
        """What should travel but is not (enough) in this trip's bins: tools on the wall, a part below its pit minimum.  Each is
        packed (and checked back) on its own.  Items already checked stay on the list."""
        rows = self._all("""SELECT i.id, i.name, i.kind, i.track, i.sku, i.vendor, i.pit_min, c.color,
                                   COALESCE((SELECT CASE WHEN i.track='level' THEN MAX(s.qty) ELSE SUM(s.qty) END FROM stock s
                                             JOIN trip_bins tb ON tb.bin_id=s.bin_id WHERE s.item_id=i.id AND tb.trip_id=?), 0) AS in_bins,
                                   (SELECT CASE WHEN i.track='level' THEN COALESCE(MAX(qty),0) ELSE COALESCE(SUM(qty),0) END FROM stock WHERE item_id=i.id) AS total,
                                   (SELECT group_concat(b.code, ', ') FROM stock s JOIN bins b ON b.id=s.bin_id WHERE s.item_id=i.id AND s.qty>0) AS where_now,
                                   ti.packed_at, ti.packed_by, ti.back_at, ti.back_by
                            FROM items i LEFT JOIN categories c ON c.id=i.category_id
                            LEFT JOIN trip_items ti ON ti.item_id=i.id AND ti.trip_id=?
                            WHERE NOT i.archived AND (ti.item_id IS NOT NULL OR i.pit_min>0)
                            ORDER BY i.kind DESC, i.name""", (tid, tid))
        out = []
        for r in rows:
            need = 1 if r["track"] == "level" else r["pit_min"]
            r["short"] = max(0, need - r["in_bins"]) if r["track"] != "level" else (0 if r["in_bins"] >= 1 else 1)
            if r["short"] or r["packed_at"]:
                out.append(r)
        return out

    def trip_for_bin(self, bin_id: int) -> dict | None:
        t = self.active_trip()
        if not t:
            return None
        tb = self._one("SELECT * FROM trip_bins WHERE trip_id=? AND bin_id=?", (t["id"], bin_id))
        return {"id": t["id"], "name": t["name"], "status": t["status"], "on_list": bool(tb),
                "packed": bool(tb and tb["packed_at"]), "back": bool(tb and tb["back_at"])}

    def away_bins(self) -> dict:
        t = self.active_trip()
        if not t or t["status"] == "packing":
            return {}
        return {r["bin_id"]: t["name"] for r in self._all("SELECT bin_id FROM trip_bins WHERE trip_id=? AND packed_at IS NOT NULL AND back_at IS NULL",
                                                          (t["id"],))}

    def _trip_open(self, tid: int) -> dict:
        t = self._one("SELECT * FROM trips WHERE id=?", (tid,))
        if not t:
            raise NotFound(tid)
        if t["status"] not in ("packing", "unpacking"):
            raise ValueError(f"the trip is {t['status']}: scanning packs while packing and checks things in while unpacking")
        return t

    def trip_scan(self, who: str, tid: int, bin_id: int, undo: bool = False) -> dict:
        """Packing: a scanned bin is packed (a bin not on the list joins it).  Unpacking: it is back."""
        t = self._trip_open(tid)
        now = None if undo else time.time()
        if t["status"] == "packing":
            self._run("INSERT OR IGNORE INTO trip_bins (trip_id, bin_id) VALUES (?,?)", (tid, bin_id))
            self._run("UPDATE trip_bins SET packed_at=?, packed_by=? WHERE trip_id=? AND bin_id=?", (now, None if undo else who, tid, bin_id))
        else:
            if not self._one("SELECT 1 FROM trip_bins WHERE trip_id=? AND bin_id=? AND packed_at IS NOT NULL", (tid, bin_id)):
                raise ValueError("this bin did not go on this trip")
            self._run("UPDATE trip_bins SET back_at=?, back_by=? WHERE trip_id=? AND bin_id=?", (now, None if undo else who, tid, bin_id))
        return self.trip(tid)

    def trip_item(self, who: str, tid: int, item_id: int, undo: bool = False) -> dict:
        """A tool (or a part not in a travelling bin) packed on its own, or checked back in."""
        t = self._trip_open(tid)
        now = None if undo else time.time()
        if t["status"] == "packing":
            self._run("INSERT OR IGNORE INTO trip_items (trip_id, item_id) VALUES (?,?)", (tid, item_id))
            self._run("UPDATE trip_items SET packed_at=?, packed_by=? WHERE trip_id=? AND item_id=?", (now, None if undo else who, tid, item_id))
        else:
            if not self._one("SELECT 1 FROM trip_items WHERE trip_id=? AND item_id=? AND packed_at IS NOT NULL", (tid, item_id)):
                raise ValueError("this did not go on this trip")
            self._run("UPDATE trip_items SET back_at=?, back_by=? WHERE trip_id=? AND item_id=?", (now, None if undo else who, tid, item_id))
        return self.trip(tid)

    def trip_status(self, tid: int, status: str) -> dict:
        if status not in TRIP_FLOW:
            raise ValueError(f"unknown status {status}")
        if not self._one("SELECT 1 FROM trips WHERE id=?", (tid,)):
            raise NotFound(tid)
        col = {"away": "left_at", "closed": "back_at"}.get(status)
        self._run(f"UPDATE trips SET status=?{', ' + col + '=?' if col else ''} WHERE id=?",
                  (status, time.time(), tid) if col else (status, tid))
        return self.trip(tid)

    def drop_from_trip(self, tid: int, bin_id: int) -> None:
        self._run("DELETE FROM trip_bins WHERE trip_id=? AND bin_id=? AND packed_at IS NULL", (tid, bin_id))

    # ------------------------------------------------------------------ the front page
    def summary(self) -> dict:
        items = self.items()
        trip = self.active_trip()
        counts = {s: 0 for s in ORDER_FLOW + ["cancelled"]}
        for o in self._all("SELECT status, COUNT(*) AS n FROM orders GROUP BY status"):
            counts[o["status"]] = o["n"]
        checks = self.check_status()
        wishes = [w for w in self.wishes(include_done=False) if not w["order_id"]]
        today = time.strftime("%Y-%m-%d")
        have = [i for i in items if i["total"] > 0]
        return {"items": sum(1 for i in have if i["kind"] == "part"), "tools": sum(1 for i in have if i["kind"] == "tool"),
                "catalog": len(items),
                "bins": checks["total"], "value": round(sum(i["total"] * i["unit_cost"] for i in items if i["track"] == "count"), 2),
                "low": [i for i in items if i["low"]][:30], "orders": counts, "budget": self.budget(),
                "wishes": len(wishes), "order_now": [w for w in wishes if w["order_by"] and w["order_by"] <= today],
                "checks": {"done": checks["done"], "total": checks["total"], "days": checks["days"]},
                "trip": self.trip(trip["id"]) if trip else None, "recent": self.moves(limit=12)}

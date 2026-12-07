"""The WCP category tree, the bundled WCP + REV catalog, filtering by part fields, filling a bin, the mentor's export."""
import io
import json
import sqlite3
import zipfile

import pytest
from conftest import ADMIN, TEAM

from gear_web.app import create_app
from gear_web.config import Settings
from gear_web.store import Store


@pytest.fixture
def full(tmp_path, monkeypatch):
    """An app with the curated catalogs (WCP + REV, ThriftyBot + AndyMark) loaded, as on the NAS.  The generated every-product
    catalog (catalog_vendors.json) is left out here, so these counts do not move each time it is rebuilt; see test_vendor_catalog."""
    from fastapi.testclient import TestClient
    from gear_web import store as S
    monkeypatch.setattr(S, "CATALOGS", {k: v for k, v in S.CATALOGS.items() if k != "vendors"})
    return TestClient(create_app(Settings(data_dir=tmp_path / "full", team_code="team", admin_code="mentor")), headers=TEAM)


def test_vendor_catalog(tmp_path, monkeypatch):
    """The every-product catalog: makes the top category, group and type a part names, keeps tools as tools, keeps the vendor link;
    a part number already in the database only gets empty fields filled.  Without the file the app just starts without it."""
    from fastapi.testclient import TestClient
    from gear_web import store as S
    part = lambda sku, name, major, group, typ, kind="part": {"vendor": "goBILDA", "sku": sku, "name": name, "price": 4.99,
        "url": f"https://www.gobilda.com/{sku}/", "family": name, "section": "MOTION", "major": major, "group": group, "type": typ, "kind": kind,
        "profile": "", "teeth": None, "width": "", "bore": "", "material": "", "part": ""}
    f = tmp_path / "catalog_vendors.json"
    f.write_text(json.dumps({"source": "test", "parts": [
        part("3203-0001-0005", "Yellow Jacket Planetary Gear Motor (5.2:1 Ratio)", "Motors & Electronics", "Motors & Controllers", "Motors"),
        part("9999-0001", "Mystery widget", "Other Parts", "Other", "Unsorted"),
        part("3600-0001", "Hex Key Set (Metric)", "Machines & Tools", "Tools", "Hand Tools", "tool"),
        part("WCP-1178", "a different name for a WCP part we already have", "Belts, Chain & Gears", "Belts & Pulleys", "GT2 Pulleys & Belts")]}),
        encoding="utf-8")
    monkeypatch.setitem(S.CATALOGS, "vendors", str(f))
    c = TestClient(create_app(Settings(data_dir=tmp_path / "v", team_code="team", admin_code="mentor")), headers=TEAM)
    cats = {x["name"]: x for x in c.get("/api/categories").json()}
    assert cats["Motors"]["path"] == "Motors & Electronics › Motors & Controllers › Motors"
    assert cats["Unsorted"]["path"] == "Other Parts › Other › Unsorted" and cats["Other Parts"]["depth"] == 0
    m = c.get("/api/items", params={"q": "3203-0001-0005"}).json()[0]
    assert (m["vendor"], m["category"], m["url"], m["unit_cost"]) == ("goBILDA", "Motors", "https://www.gobilda.com/3203-0001-0005/", 4.99)
    assert c.get("/api/items", params={"q": "3600-0001"}).json()[0]["kind"] == "tool"
    assert c.get("/api/items", params={"q": "WCP-1178"}).json()[0]["name"].startswith("16t x 9mm Wide"), "an existing part keeps its name"
    monkeypatch.setitem(S.CATALOGS, "vendors", str(tmp_path / "not_built_yet.json"))
    c2 = TestClient(create_app(Settings(data_dir=tmp_path / "w", team_code="team", admin_code="mentor")), headers=TEAM)
    assert c2.get("/api/items", params={"limit": 1}).json()["total"] > 1000, "no vendor file: the curated catalogs still load"


def test_find_pages_the_catalog(full):
    """Find asks for the first 300 and the count; search words are matched literally (a % or _ in them is not a wildcard)."""
    r = full.get("/api/items", params={"limit": 5}).json()
    assert len(r["items"]) == 5 and r["total"] > 1000
    assert r["items"] == full.get("/api/items").json()[:5], "the same order as the whole list"
    r = full.get("/api/items", params={"q": "maxspline 20dp", "limit": 300}).json()
    assert r["total"] == len(r["items"]) > 0 and all("maxspline" in (i["name"] + i["bore"]).lower() for i in r["items"])
    assert full.get("/api/items", params={"q": "100%", "limit": 10}).json()["total"] == 0
    hit = full.get("/api/items", params={"q": "5209_250", "limit": 10}).json()      # AndyMark numbers have real underscores
    assert [i["sku"] for i in hit["items"]] == ["am-5209_250T"]
    assert full.get("/api/items", params={"stocked": True, "limit": 10}).json() == {"items": [], "total": 0}


def cid(client, name):
    return next(c["id"] for c in client.get("/api/categories").json() if c["name"] == name)


def test_the_tree_follows_wcp_and_the_catalog_is_loaded(full):
    cats = {c["name"]: c for c in full.get("/api/categories").json()}
    assert [c["name"] for c in full.get("/api/categories").json() if c["depth"] == 0] == [
        "Belts, Chain & Gears", "Gearboxes", "Hardware & Fasteners", "Machines & Tools", "Motors & Electronics", "Systems & Structure", "Wheels & Hubs"]
    assert cats["HTD Pulleys"]["path"] == "Belts, Chain & Gears › Belts & Pulleys › HTD Pulleys"
    assert cats["Belts, Chain & Gears"]["items"] > 700 and cats["MAXSpline Gears"]["items"] == 21
    assert cats["Hardware & Fasteners"]["track"] == "level" and cats["Hand Tools"]["kind"] == "tool"
    p = full.get("/api/items", params={"q": "WCP-1178"}).json()[0]
    assert (p["vendor"], p["unit_cost"], p["profile"], p["teeth"], p["width"], p["bore"], p["part"]) == ("WCP", 13.99, "GT2 3mm", 16, "9mm", "SplineXS", "pulley")
    rev = full.get("/api/items", params={"q": "REV-21-3010"}).json()[0]
    assert (rev["name"], rev["bore"], rev["teeth"], rev["category"]) == ("32T - MAXSpline - 20DP Gear", "MAXSpline", 32, "MAXSpline Gears")
    assert full.get("/api/items", params={"stocked": True}).json() == [], "nothing is in stock until someone counts it"
    assert full.post("/api/catalog/load").status_code == 403
    assert full.post("/api/catalog/load", headers=ADMIN).json()["added"] == 0, "loading again adds nothing"


def test_filtering_by_the_part_fields(full):
    gears = cid(full, "Gears")
    hex20 = full.get("/api/items", params={"category": gears, "bore": '1/2" hex', "profile": "20DP", "teeth_min": 30, "teeth_max": 40}).json()
    assert hex20 and all(g["bore"] == '1/2" hex' and g["profile"] == "20DP" and 30 <= g["teeth"] <= 40 for g in hex20)
    assert {g["vendor"] for g in hex20} >= {"WCP", "REV Robotics", "AndyMark"}, "every vendor's gears in one list"
    f = full.get("/api/facets", params={"category": cid(full, "HTD Pulleys")}).json()
    assert "1/2\" hex" in f["bore"] and f["profile"] == ["HTD 5mm"]


def test_filling_a_bin_from_its_type(full):
    b = full.post("/api/bins", json={"name": "HTD pulleys", "category_id": cid(full, "HTD Pulleys")}).json()["code"]
    ps = full.get("/api/items", params={"category": cid(full, "HTD Pulleys")}).json()[:3]
    r = full.post(f"/api/bins/{b}/fill", json={"items": [{"item_id": ps[0]["id"], "qty": 4}, {"item_id": ps[1]["id"], "qty": 2}]}).json()
    assert r == {"set": 2}
    stocked = full.get("/api/items", params={"stocked": True}).json()
    assert {(i["id"], i["total"]) for i in stocked} == {(ps[0]["id"], 4), (ps[1]["id"], 2)}
    bins = full.get("/api/bins").json()
    assert bins[0]["category_path"].endswith("› HTD Pulleys")
    cats = {c["name"]: c for c in full.get("/api/categories").json()}
    assert cats["HTD Pulleys"]["stocked"] == 2 and cats["Belts, Chain & Gears"]["bins"] == 1


def test_sub_categories_are_the_mentors(full):
    gb = cid(full, "Gearboxes")
    assert full.post("/api/categories", json={"name": "MAXPlanetary", "parent_id": gb}).status_code == 403
    new = full.post("/api/categories", json={"name": "MAXPlanetary", "parent_id": gb}, headers=ADMIN).json()["id"]
    c = next(x for x in full.get("/api/categories").json() if x["id"] == new)
    assert c["path"] == "Gearboxes › MAXPlanetary" and c["color"] == "#f57c00", "a new type takes its parent's colour"
    r = full.patch(f"/api/categories/{gb}", json={"parent_id": new}, headers=ADMIN)
    assert r.status_code == 400, "not inside itself"
    hp = cid(full, "HTD Pulleys")
    assert full.delete(f"/api/categories/{hp}", headers=ADMIN).status_code == 400, "parts are filed under it"


def test_the_mentor_exports_everything(full):
    oid = full.post("/api/orders", json={"vendor": "WCP", "lines": [{"description": "x", "qty": 1}]}).json()["id"]
    full.post("/api/docs", files={"file": ("inv.pdf", b"%PDF-1.4 invoice", "application/pdf")}, data={"kind": "invoice", "order_id": str(oid)})
    assert full.get("/api/export/all.zip").status_code == 403
    r = full.get("/api/export/all.zip", headers=ADMIN)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert {"gear2429.json", "gear.db", "items.csv", "orders.csv", "wishlist.csv", "inventory.csv", "purchased_items.csv",
            "README.md", "CLAUDE.md", "source/gear_web/app.py", "source/static/app.js", "source/Dockerfile"} <= set(names)
    # never the codes, the link key or the data folder
    assert not [n for n in names if n.startswith("source/") and (n.split("/")[-1].startswith((".env", ".link")) and not n.endswith(".example")
                                                                 or "/data/" in n)]
    # the notes describe every table and column in the database as it is now
    notes = z.read("CLAUDE.md").decode()
    assert "(not described" not in notes and "### purchases" in notes and "| redacted | INTEGER |" in notes
    assert "gear.db" in z.read("README.md").decode()
    db = tmp_dir = None
    import sqlite3, tempfile
    tmp_dir = tempfile.mkdtemp()
    with open(f"{tmp_dir}/gear.db", "wb") as fh:
        fh.write(z.read("gear.db"))
    db = sqlite3.connect(f"{tmp_dir}/gear.db")
    assert db.execute("SELECT COUNT(*) FROM items").fetchone()[0] > 700
    db.close()
    doc = [n for n in names if n.startswith("docs/")]
    assert len(doc) == 1 and z.read(doc[0]) == b"%PDF-1.4 invoice"
    dump = json.loads(z.read("gear2429.json"))
    assert len(dump["tables"]["items"]) > 700 and dump["tables"]["orders"][0]["vendor"] == "WCP"


def test_a_first_version_database_is_upgraded_without_losing_anything(tmp_path, monkeypatch):
    from gear_web import store as S          # the curated catalogs only: the vendor catalog makes its own "Pneumatics" type
    monkeypatch.setattr(S, "CATALOGS", {k: v for k, v in S.CATALOGS.items() if k != "vendors"})
    d = tmp_path / "old"
    d.mkdir()
    db = sqlite3.connect(d / "gear.db")      # the first version: flat categories, no part fields
    db.executescript("""
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, color TEXT NOT NULL DEFAULT '#8a8f98',
                                 sort INTEGER NOT NULL DEFAULT 0, kind TEXT NOT NULL DEFAULT 'part', track TEXT NOT NULL DEFAULT 'count');
        CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'part', track TEXT NOT NULL DEFAULT 'count',
                            sku TEXT NOT NULL DEFAULT '', vendor TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', category_id INTEGER,
                            unit TEXT NOT NULL DEFAULT 'ea', unit_cost REAL NOT NULL DEFAULT 0, reorder_at INTEGER NOT NULL DEFAULT 0,
                            pit_min INTEGER NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT '', archived INTEGER NOT NULL DEFAULT 0, created REAL, updated REAL);
        INSERT INTO meta VALUES ('seeded', '1');
        INSERT INTO categories (id, name) VALUES (1, 'Power tools'), (2, 'Pneumatics');
        INSERT INTO items (name, sku, category_id) VALUES ('Cordless drill', '', 1), ('16t GT2 pulley', 'WCP-1178', NULL);
    """)
    db.commit()
    db.close()
    s = Store(d)
    names = {c["name"] for c in s.categories()}
    assert "Power tools" in names and "Pneumatics" not in names, "a used old category stays, an unused one goes"
    assert "HTD Pulleys" in names
    old = next(i for i in s.items() if i["sku"] == "WCP-1178")
    assert old["name"] == "16t GT2 pulley" and old["bore"] == "SplineXS" and old["category"] == "GT2 Pulleys & Belts", \
        "our own entry is kept; the catalog only fills in what it lacked"
    assert len([i for i in s.items() if i["sku"] == "WCP-1178"]) == 1


def test_adding_to_a_bin_by_part_number(full):
    """A student types a part number (with or without the vendor prefix and dashes) and a quantity; the part goes into the bin."""
    code = full.post("/api/bins", json={"name": "HTD pulleys", "category_id": cid(full, "HTD Pulleys")}).json()["code"]
    for typed in ("WCP-1754", "wcp1754", "1754", " 1754 "):
        assert full.get("/api/sku", params={"code": typed}).json()["item"]["sku"] == "WCP-1754"
    assert full.get("/api/sku", params={"code": "21-3024"}).json()["item"]["sku"] == "REV-21-3024"
    r = full.post(f"/api/bins/{code}/add", json={"sku": "1754", "qty": 3}).json()
    assert r["item"]["sku"] == "WCP-1754" and r["added"] == 3 and r["in_bin"] == 3
    assert full.post(f"/api/bins/{code}/add", json={"sku": "WCP-1754", "qty": 2}).json()["in_bin"] == 5   # adds, does not replace
    assert full.post(f"/api/bins/{code}/add", json={"sku": "WCP-99999", "qty": 1}).status_code == 404
    near = full.post(f"/api/bins/{code}/add", json={"sku": "21-30", "qty": 1})    # only part of a number: choices, nothing added
    assert near.status_code == 409 and all("2130" in c["sku"].replace("-", "") for c in near.json()["choices"])
    assert full.get("/api/sku", params={"code": "528"}).json()["item"]["sku"] == "WCP-0528"      # leading zeros
    contents = {c["sku"]: c["qty"] for c in full.get(f"/api/bins/{code}").json()["contents"]}
    assert contents == {"WCP-1754": 5}


def test_the_complete_inventory_list(full):
    a = full.post("/api/bins", json={"name": "HTD pulleys", "spot": "rack 1"}).json()["code"]
    b = full.post("/api/bins", json={"name": "Gears"}).json()["code"]
    full.post(f"/api/bins/{a}/add", json={"sku": "1754", "qty": 4})
    full.post(f"/api/bins/{b}/add", json={"sku": "21-3024", "qty": 2})
    rows = full.get("/api/inventory").json()
    assert [(r["bin"], r["sku"], r["qty"]) for r in rows] == [(a, "WCP-1754", 4), (b, "REV-21-3024", 2)]
    csv_text = full.get("/api/export/inventory.csv").text
    assert "WCP-1754" in csv_text and "REV-21-3024" in csv_text and csv_text.startswith("\ufeffbin,")


def test_thriftybot_and_andymark_are_in_the_catalog(full):
    """The second bundled catalog: AndyMark and ThriftyBot belts, chain and gears, filed in the same tree, with their fields."""
    vendors = {}
    for i in full.get("/api/items").json():
        vendors[i["vendor"]] = vendors.get(i["vendor"], 0) + 1
    assert vendors.get("AndyMark", 0) > 250 and vendors.get("ThriftyBot", 0) > 100
    g = full.get("/api/items", params={"q": "am-4212"}).json()[0]                     # one option of AndyMark's "Standard 20 DP Gears"
    assert (g["teeth"], g["profile"], g["bore"], g["material"], g["category"]) == (18, "20DP", '1/2" hex', "Steel", "Hex Bore Gears")
    assert full.get("/api/sku", params={"code": "TTB-0252"}).json()["item"]["vendor"] == "ThriftyBot"
    assert full.get("/api/sku", params={"code": "ttb0252"}).json()["item"]["sku"] == "TTB-0252"   # forgiving, like WCP numbers
    names = [c["name"] for c in full.get("/api/categories").json()]
    assert "Round Bore Gears" in names
    # loading again adds nothing
    assert full.post("/api/catalog/load", headers=ADMIN).json()["added"] == 0


def test_an_older_database_gets_the_new_catalog_and_type(tmp_path):
    """A database made before the ThriftyBot + AndyMark catalog existed gets it (and the Round Bore Gears type) on its next start."""
    d = tmp_path / "old"
    s = Store(d)
    s.db.execute("DELETE FROM meta WHERE key='catalog_ttb_am'")
    s.db.execute("DELETE FROM items WHERE vendor IN ('AndyMark', 'ThriftyBot')")
    s.db.execute("DELETE FROM categories WHERE name='Round Bore Gears'")
    s.db.commit()
    s.db.close()
    s2 = Store(d)
    assert s2._one("SELECT COUNT(*) AS n FROM items WHERE vendor='AndyMark'")["n"] > 250
    assert s2._one("SELECT COUNT(*) AS n FROM items i JOIN categories c ON c.id=i.category_id WHERE c.name='Round Bore Gears'")["n"] >= 3


def test_rev_options_become_parts(tmp_path, monkeypatch):
    """A REV product once listed as one page ("REV options: maxtube-2x1") and now by option (REV-21-3580...): the options are added
    and the page entry goes, unless the team has used it (here: stock in a bin)."""
    from gear_web import store as S
    part = lambda sku, name: {"vendor": "REV Robotics", "sku": sku, "name": name, "price": 0, "url": "https://www.revrobotics.com/maxtube-2x1/",
        "family": "MAXTube - 2x1", "section": "", "major": "Systems & Structure", "group": "Tube & Extrusion", "type": "Tube & Extrusion",
        "kind": "part", "profile": "", "teeth": None, "width": "", "bore": "", "material": "", "part": ""}
    f = tmp_path / "catalog_vendors.json"
    monkeypatch.setattr(S, "CATALOGS", {"vendors": str(f)})
    f.write_text(json.dumps({"source": "old", "parts": [part("REV options: maxtube-2x1", "MAXTube - 2x1"),
                                                        part("REV options: maxtube-1x1", "MAXTube - 1x1")]}), encoding="utf-8")
    st = Store(tmp_path / "d")
    used = st._one("SELECT id FROM items WHERE sku='REV options: maxtube-1x1'")["id"]
    st.add_bin("A1")
    st.adjust("t", used, st._one("SELECT id FROM bins WHERE code=?", ("A1",))["id"], set_to=3)
    f.write_text(json.dumps({"source": "new", "parts": [part("REV-21-3580", "MAXTube - 2x1 - 1/8in Wall - MAX Pattern - 23-Pos (47in)"),
                                                        part("REV-21-2160", "MAXTube - 1x1 - 47in")]}), encoding="utf-8")
    st = Store(tmp_path / "d")                                  # a restart notices the rebuilt file
    skus = {r["sku"] for r in st._all("SELECT sku FROM items")}
    assert {"REV-21-3580", "REV-21-2160", "REV options: maxtube-1x1"} == skus, "the unused page entry went; the stocked one stays"


def test_hxl_bore_gears_get_their_own_type(tmp_path, monkeypatch):
    """WCP's HXL parts: the builder reads an HXL bore from the name (not from "HXL OD"), files HXL-bore gears under their own type,
    and a database that had them under Round Bore Gears moves them once; a gear the team filed elsewhere themselves stays put."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parents[1] / "docs" / "catalog_src"))
    from catalog_lib import fields, place
    f = fields('40t Steel Spur Gear (20 DP, HXL Bore)')
    assert f["bore"] == "HXL" and place('40t Steel Spur Gear (20 DP, HXL Bore)', f) == ("Gears", "HXL Bore Gears")
    assert fields('1/2" Hex ID x HXL OD Aluminum Roller Hub')["bore"] == '1/2" hex'
    assert fields('0.750" ID x HXL x .375" WD Plastic Sleeve (Flanged) (5-Pack)')["bore"] == ""
    from gear_web import store as S
    gear = lambda sku, typ, bore: {"vendor": "WCP", "sku": sku, "name": f"{sku} Steel Spur Gear (20 DP, HXL Bore)", "price": 9.99,
        "url": "", "family": "", "section": "", "major": "Belts, Chain & Gears", "group": "Gears", "type": typ, "kind": "part",
        "profile": "20DP", "teeth": 40, "width": "", "bore": bore, "material": "Steel", "part": "gear"}
    file = tmp_path / "catalog_vendors.json"
    monkeypatch.setattr(S, "CATALOGS", {"vendors": str(file)})
    file.write_text(json.dumps({"source": "old", "parts": [gear("T-1", "Round Bore Gears", ""), gear("T-2", "Round Bore Gears", "")]}))
    st = S.Store(tmp_path / "d")
    st.db.execute("UPDATE items SET category_id=(SELECT id FROM categories WHERE name='Hex Bore Gears') WHERE sku='T-2'")
    st.db.commit()
    file.write_text(json.dumps({"source": "new", "parts": [gear("T-1", "HXL Bore Gears", "HXL"), gear("T-2", "HXL Bore Gears", "HXL")]}))
    st = S.Store(tmp_path / "d")                                  # a restart loads the rebuilt file
    got = {r["sku"]: (r["cat"], r["bore"]) for r in st._all(
        "SELECT i.sku, c.name AS cat, i.bore FROM items i JOIN categories c ON c.id=i.category_id")}
    assert got == {"T-1": ("HXL Bore Gears", "HXL"), "T-2": ("Hex Bore Gears", "HXL")}
    assert st._one("SELECT p.name FROM categories c JOIN categories p ON p.id=c.parent_id WHERE c.name='HXL Bore Gears'")["name"] == "Gears"

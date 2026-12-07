"""Make2429 (/make): part numbers handed out by the app, revisions, requests to the shop and their history."""
from conftest import ADMIN

from gear_web import make


def new_part(c, sub="INT", name="Intake side plate", **kw):
    r = c.post("/api/make/parts", json={"subsystem": sub, "name": name, "process": "CNC router", "material": "AL250", "qty": 2, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_page_and_its_starting_settings(client):
    r = client.get("/make")
    assert r.status_code == 200 and "Make<b>2429</b>" in r.text and "/static/make.js?v=" in r.text
    st = client.get("/api/make/state").json()
    assert "INT" in [x["code"] for x in st["subsystems"]] and "CNC router" in st["processes"]
    assert st["me"] == {"name": "Alex", "admin": False} and len(st["season"]) == 2


def test_numbers_are_handed_out_in_order_and_never_reused(client):
    client.put("/api/make/settings", json={"season": "27"}, headers=ADMIN)
    a, b = new_part(client), new_part(client, name="Intake roller tube")
    o = new_part(client, sub="sho", name="Hood plate")                          # any case
    assert (a["pid"], a["rev"], b["pid"], o["pid"]) == ("27-INT-001", "A", "27-INT-002", "27-SHO-001")
    assert client.delete(f"/api/make/parts/{b['id']}").status_code == 403, "students do not delete parts"
    assert client.delete(f"/api/make/parts/{b['id']}", headers=ADMIN).status_code == 200
    assert new_part(client)["pid"] == "27-INT-003", "a deleted part's number is not handed out again"
    client.put("/api/make/settings", json={"season": "28"}, headers=ADMIN)
    assert new_part(client)["pid"] == "28-INT-001", "a new season starts again at 001"
    assert client.post("/api/make/parts", json={"subsystem": "XYZ", "name": "x"}).status_code == 400
    assert client.post("/api/make/parts", json={"subsystem": "INT", "name": ""}).status_code == 400
    assert client.post("/api/make/parts", json={"subsystem": "INT", "name": "x", "onshape": "javascript:alert(1)"}).status_code == 400


def test_a_request_moves_through_the_shop_with_its_history(client):
    p = new_part(client)
    jid = client.post("/api/make/jobs", json={"part_id": p["id"], "qty": 4, "need_by": "2027-01-20", "priority": "high"}).json()["id"]
    assert client.patch(f"/api/make/jobs/{jid}", json={"take": True, "status": "making"}, headers=ADMIN).status_code == 200
    client.post(f"/api/make/jobs/{jid}/notes", json={"text": "cut 4, deburring"})
    client.patch(f"/api/make/jobs/{jid}", json={"status": "done"})
    j = client.get(f"/api/make/jobs/{jid}").json()
    assert (j["status"], j["taken_by"], j["asked_by"], j["rev"], j["qty"]) == ("done", "Coach R", "Alex", "A", 4)
    texts = [n["text"] for n in j["notes"]]
    assert texts == ["Requested → Making; taken by Coach R", "cut 4, deburring", "Making → Done"]
    assert [n["by_name"] for n in j["notes"]] == ["Coach R", "Alex", "Alex"]
    assert client.patch(f"/api/make/jobs/{jid}", json={"status": "lost"}).status_code == 400
    assert client.post("/api/make/jobs", json={"part_id": p["id"], "qty": 0}).status_code == 400
    assert client.post("/api/make/jobs", json={"part_id": 999, "qty": 1}).status_code == 404


def test_a_new_revision_flags_the_open_requests(client):
    p = new_part(client)
    old = client.post("/api/make/jobs", json={"part_id": p["id"], "qty": 2}).json()["id"]
    assert client.post(f"/api/make/parts/{p['id']}/rev", json={"why": "bearing hole moved"}).json() == {"rev": "B"}
    jobs = {j["id"]: j for j in client.get("/api/make/state").json()["jobs"]}
    assert jobs[old]["stale"] and jobs[old]["part_rev"] == "B"
    assert "CAD changed: the part is now rev B (bearing hole moved)" in [n["text"] for n in client.get(f"/api/make/jobs/{old}").json()["notes"]]
    client.patch(f"/api/make/jobs/{old}", json={"current_rev": True})
    j = client.get(f"/api/make/jobs/{old}").json()
    assert (j["rev"], j["stale"]) == ("B", False), "the request follows the part to rev B"
    new = client.post("/api/make/jobs", json={"part_id": p["id"], "qty": 1}).json()["id"]
    assert client.get(f"/api/make/jobs/{new}").json()["rev"] == "B", "a new request is for the part's current letter"
    assert client.patch(f"/api/make/parts/{p['id']}", json={"rev": "A"}).status_code == 403, "setting a letter by hand is for admins"


def test_revision_letters():
    assert [make.next_rev(r) for r in ("", "A", "B", "Y", "Z", "AZ")] == ["A", "B", "C", "Z", "AA", "BA"]


def test_settings_are_for_admins(client):
    assert client.put("/api/make/settings", json={"season": "27"}).status_code == 403
    assert client.put("/api/make/settings", json={"season": "2027"}, headers=ADMIN).status_code == 400
    assert client.put("/api/make/subsystems/ARM", json={"name": "Arm"}, headers=ADMIN).status_code == 200
    assert client.put("/api/make/subsystems/A1", json={"name": "x"}, headers=ADMIN).status_code == 400
    new_part(client, sub="ARM", name="Arm plate")
    assert client.delete("/api/make/subsystems/ARM", headers=ADMIN).status_code == 409, "parts are numbered under it"
    assert client.delete("/api/make/subsystems/MSC", headers=ADMIN).status_code == 200
    client.put("/api/make/settings", json={"processes": ["Router", "Router", " Lathe ", ""]}, headers=ADMIN)
    assert client.get("/api/make/state").json()["processes"] == ["Router", "Lathe"]


def test_the_export_holds_make_db(client):
    import io
    import zipfile
    new_part(client)
    r = client.get("/api/export/all.zip", headers=ADMIN)
    assert r.status_code == 200 and "make.db" in zipfile.ZipFile(io.BytesIO(r.content)).namelist()


def test_default_season():
    import time
    assert make.default_season(time.mktime((2026, 11, 1, 12, 0, 0, 0, 0, -1))) == "27"
    assert make.default_season(time.mktime((2027, 3, 1, 12, 0, 0, 0, 0, -1))) == "27"


def test_a_part_holds_several_files_marked_with_their_revision(client):
    p = new_part(client)
    up = lambda *files, **kw: client.post(f"/api/make/parts/{p['id']}/files", files=[("files", f) for f in files], **kw)
    r = up(("side_plate.dxf", b"0\nSECTION\n", "application/dxf"), ("drawing.pdf", b"%PDF-1.4", "application/pdf"))
    assert r.status_code == 200 and len(r.json()["ids"]) == 2
    client.post(f"/api/make/parts/{p['id']}/rev", json={})
    up(("side_plate_B.dxf", b"0\nSECTION\nB", "application/dxf"))
    got = {f["name"]: f for f in client.get(f"/api/make/parts/{p['id']}").json()["files"]}
    assert {n: f["rev"] for n, f in got.items()} == {"side_plate.dxf": "A", "drawing.pdf": "A", "side_plate_B.dxf": "B"}
    assert [x for x in client.get("/api/make/state").json()["parts"] if x["id"] == p["id"]][0]["n_files"] == 3
    d = client.get(f"/api/make/files/{got['side_plate.dxf']['id']}")
    assert d.status_code == 200 and d.content == b"0\nSECTION\n"
    assert d.headers["content-type"] == "application/octet-stream" and d.headers["content-disposition"].startswith("attachment;")
    jid = client.post("/api/make/jobs", json={"part_id": p["id"], "qty": 1}).json()["id"]
    assert len(client.get(f"/api/make/jobs/{jid}").json()["files"]) == 3, "the machinist sees the part's files on the request"
    # only cut files, drawings and models; nothing empty; no paths
    assert up(("evil.html", b"<script>", "text/html")).status_code == 400
    assert up(("empty.dxf", b"", "application/dxf")).status_code == 400
    assert up(("ok.dxf", b"x", "application/dxf"), ("bad.exe", b"MZ", "application/octet-stream")).status_code == 400
    assert len(client.get(f"/api/make/parts/{p['id']}").json()["files"]) == 3, "one bad file: none of the batch is kept"
    up(("../../etc/x.dxf", b"x", "application/dxf"))
    assert "x.dxf" in [f["name"] for f in client.get(f"/api/make/parts/{p['id']}").json()["files"]]
    # removing: the person who added it, or an admin
    fid = got["drawing.pdf"]["id"]
    assert client.delete(f"/api/make/files/{fid}", headers={"X-Gear-Code": "team", "X-Gear-Who": "Someone"}).status_code == 403
    assert client.delete(f"/api/make/files/{fid}").status_code == 200
    assert client.get(f"/api/make/files/{fid}").status_code == 404
    # the export keeps them; deleting the part removes them
    import io
    import zipfile
    names = zipfile.ZipFile(io.BytesIO(client.get("/api/export/all.zip", headers=ADMIN).content)).namelist()
    assert any(n.startswith(f"make_files/{p['pid']}/") and n.endswith("_side_plate.dxf") for n in names)
    client.delete(f"/api/make/parts/{p['id']}", headers=ADMIN)
    assert client.get(f"/api/make/files/{got['side_plate.dxf']['id']}").status_code == 404


def test_no_laser_cutter(tmp_path):
    """The shop has no laser cutter: a new shop's list leaves it out, a shop still on the first list loses it on its next start,
    and a list a mentor edited is left alone."""
    import json
    st = make.MakeStore(tmp_path / "a")
    assert "Laser" not in st.processes and "CNC router" in st.processes
    st.set("processes", json.dumps(make.OLD_SEED_PROCESSES)); st.db.close()
    assert "Laser" not in make.MakeStore(tmp_path / "a").processes, "the first starting list is updated on start"
    st = make.MakeStore(tmp_path / "b")
    st.set("processes", json.dumps(["CNC router", "Laser"])); st.db.close()
    assert make.MakeStore(tmp_path / "b").processes == ["CNC router", "Laser"], "a mentor's own list stays"

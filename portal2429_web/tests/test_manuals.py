"""The tile order, the Team Roster and Manuals tiles, and the manuals shelf (items with a category and several files):
who may add, read, change and export."""
import io
import json
import sys
import zipfile
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portal_web.app import Settings, create_app  # noqa: E402

ANA, BEN, COACH = "ana@example.org", "ben@example.org", "coach@example.org"
PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"


class FakeGear:
    """Gear2429's roster: COACH is a mentor, nobody else is."""
    def call(self, method, path, as_email, body=None):
        return 200, {"me": {"id": as_email, "mentor": as_email == COACH}, "people": []}

    def name(self, email):
        return {ANA: "Ana R", BEN: "Ben K", COACH: "Coach R"}.get(email, email.split("@")[0])


@pytest.fixture
def c(tmp_path):
    env = {"CF_ACCESS_TEAM_DOMAIN": "team", "CF_ACCESS_AUD": "aud", "DATA_DIR": str(tmp_path / "data"), "MANUALS_MAX_MB": "1", "MIN_FREE_GB": "0"}
    client = TestClient(create_app(Settings(env), verifier=lambda t: t, roster=FakeGear()))
    client.shelf = tmp_path / "data" / "manuals"                      # where the files and notes land on disk
    return client


def H(who, name=None, note=None, title=None, category=None, **more):
    h = {"Cf-Access-Jwt-Assertion": who}
    for key, value in (("X-Filename", name), ("X-Note", note), ("X-Title", title), ("X-Category", category)):
        if value is not None:
            h[key] = quote(value)
    return {**h, **more}


def add(c, who, name, data=PDF, note="", title=None, category="Build", **more):
    """A new item, made with one file."""
    return c.post("/api/manuals", content=data, headers=H(who, name, note, title, category, **more))


def add_to(c, who, mid, name, data, **more):
    """One more file for an item."""
    return c.post(f"/api/manuals/{mid}/files", content=data, headers=H(who, name, **more))


def items(c, who=ANA):
    return c.get("/api/manuals", headers=H(who)).json()["items"]


MP4 = b"\x00\x00\x00\x18ftypmp42" + bytes(300)
PPTX = b"PK\x03\x04" + bytes(60)
TXT = b"Blade: 93.5 inch, 3 TPI\n"


def test_tiles_are_alphabetical_and_the_team_pages_come_last(c):
    page = c.get("/", headers=H(ANA)).text
    order = [page.index(f'<span class="name">{n}</span>') for n in ("Gear2429", "Scope2429", "Scout2429", "Skill2429", "Team Roster", "Manuals")]
    assert order == sorted(order)
    assert 'href="/roster"' in page and 'href="/manuals"' in page
    assert '<a class="out" href="/roster">' not in page, "the Roster link left the top right: it is a tile now"


def test_help_lists_the_new_tiles_too(c):
    text = c.get("/help").text
    assert "Team Roster" in text and "Manuals" in text


def test_only_signed_in_members_use_the_shelf(c):
    assert c.get("/manuals").status_code == 403 and c.get("/api/manuals").status_code == 403
    assert c.get("/manuals", headers=H(ANA)).status_code == 200 and "Manuals" in c.get("/manuals", headers=H(ANA)).text


def test_the_categories_are_fixed_and_in_order(c):
    cats = c.get("/api/manuals", headers=H(ANA)).json()["categories"]
    assert cats == ["Safety", "Build", "Design", "Electrical", "Programming", "Competition", "Team", "Other"], "Skill2429's trees, then Other"


def test_add_list_view_and_download(c):
    r = add(c, ANA, "Bandsaw manual.pdf", note="Blade change on page 14", title="Bandsaw", category="Build")
    assert r.status_code == 200, r.text
    m = r.json()
    assert (m["title"], m["category"], m["note"], m["by_name"], m["can_edit"]) == ("Bandsaw", "Build", "Blade change on page 14", "Ana R", True)
    assert "@" not in str(items(c, BEN)), "who added it shows by name, never by e-mail"
    assert [f["name"] for f in m["files"]] == ["Bandsaw manual.pdf"] and m["files"][0]["kind"] == "PDF"
    listed = items(c, BEN)
    assert [i["title"] for i in listed] == ["Bandsaw"] and not listed[0]["can_edit"]
    url = m["files"][0]["url"]
    v = c.get(url, headers=H(BEN))
    assert v.status_code == 200 and v.content == PDF and v.headers["content-type"] == "application/pdf" and v.headers["content-disposition"].startswith("inline")
    assert c.get(url + "?download=1", headers=H(BEN)).headers["content-disposition"].startswith("attachment")
    assert c.get(url).status_code == 403, "files are for the team, not for anyone with the link"


def test_no_title_means_the_file_name_and_no_category_means_other(c):
    m = c.post("/api/manuals", content=PDF, headers=H(ANA, "Drill_press-guide.pdf")).json()
    assert m["title"] == "Drill press-guide" and m["category"] == "Other"


def test_a_category_not_on_the_list_is_refused(c):
    r = add(c, ANA, "a.pdf", category="Snacks")
    assert r.status_code == 400 and "Competition" in r.json()["detail"]
    assert items(c) == []


def test_one_item_holds_several_kinds_of_file(c):
    m = add(c, ANA, "Lathe manual.pdf", title="Lathe").json()
    for name, data in (("Lathe tutorial.mp4", MP4), ("Lathe safety.pptx", PPTX), ("Lathe settings.txt", TXT)):
        r = add_to(c, ANA, m["id"], name, data)
        assert r.status_code == 200, r.text
    got = items(c)
    assert len(got) == 1, "still one item"
    files = got[0]["files"]
    assert [f["name"] for f in files] == ["Lathe manual.pdf", "Lathe tutorial.mp4", "Lathe safety.pptx", "Lathe settings.txt"]
    assert [f["kind"] for f in files] == ["PDF", "Video", "Slides", "Text"] and got[0]["size"] == sum(f["size"] for f in files)
    assert c.get(files[3]["url"], headers=H(BEN)).content == TXT
    r = c.get(files[1]["url"], headers=H(BEN, Range="bytes=0-99"))
    assert r.status_code == 206 and len(r.content) == 100 and r.headers["content-type"] == "video/mp4", "a video streams with ranges"


def test_two_files_with_one_name_in_one_item_are_both_kept(c):
    m = add(c, ANA, "manual.pdf").json()
    add_to(c, ANA, m["id"], "manual.pdf", PDF + b"v2")
    assert sorted(p.name for p in (c.shelf / "files" / m["id"]).iterdir()) == ["manual-2.pdf", "manual.pdf"]
    files = items(c)[0]["files"]
    assert [c.get(f["url"], headers=H(ANA)).content for f in files] == [PDF, PDF + b"v2"]


def test_what_is_refused(c):
    assert add(c, ANA, "run.exe", b"MZ" + bytes(50)).status_code == 415
    assert add(c, ANA, "page.html", b"<script>alert(1)</script>").status_code == 415, "nothing that runs script in the page"
    assert add(c, ANA, "fake.pdf", b"<script>alert(1)</script>").status_code == 415, "its first bytes must be what the extension says"
    assert add(c, ANA, "empty.pdf", b"").status_code == 400
    assert add(c, ANA, "big.pdf", PDF + bytes(1024 * 1024)).status_code == 413
    assert c.post("/api/manuals", content=PDF, headers=H(ANA)).status_code == 415, "no file name"
    m = add(c, ANA, "ok.pdf").json()
    assert add_to(c, ANA, m["id"], "page.html", b"<html>").status_code == 415, "the same rules for an item's later files"
    assert len(items(c)[0]["files"]) == 1
    assert sorted(p.name for p in (c.shelf / "files").iterdir()) == [m["id"]] and not list((c.shelf / "tmp").glob("*")), \
        "nothing kept from a refused upload"


def test_the_same_file_twice_is_refused_even_in_another_item(c):
    m = add(c, ANA, "a.pdf", title="Bandsaw").json()
    r = add(c, BEN, "copy.pdf")
    assert r.status_code == 409 and "a.pdf" in r.json()["detail"] and "Bandsaw" in r.json()["detail"]
    assert add_to(c, ANA, m["id"], "again.pdf", PDF).status_code == 409


def test_names_titles_and_notes_are_made_safe(c):
    m = add(c, ANA, "../../etc/pass wd?.pdf", note="line one\nline two " + "x" * 400, title="t\nitle " + "y" * 200).json()
    assert m["files"][0]["name"] == "pass wd?.pdf" and "\n" not in m["note"] and len(m["note"]) <= 300
    assert "\n" not in m["title"] and len(m["title"]) <= 120
    assert [p.name for p in (c.shelf / "files" / m["id"]).iterdir()] == ["pass_wd.pdf"], "plain characters only on disk, inside its own folder"


def test_only_the_owner_or_a_mentor_changes_adds_or_deletes(c):
    m = add(c, ANA, "a.pdf", note="first", title="Saw").json()
    mid = m["id"]
    assert c.patch(f"/api/manuals/{mid}", json={"note": "hacked"}, headers=H(BEN)).status_code == 403
    assert add_to(c, BEN, mid, "b.pdf", PDF + b"b").status_code == 403
    assert c.delete(f"/api/manuals/{mid}/files/{m['files'][0]['fid']}", headers=H(BEN)).status_code == 403
    assert c.delete(f"/api/manuals/{mid}", headers=H(BEN)).status_code == 403
    r = c.patch(f"/api/manuals/{mid}", json={"title": "Bandsaw", "category": "Safety", "note": "better"}, headers=H(ANA)).json()
    assert (r["title"], r["category"], r["note"]) == ("Bandsaw", "Safety", "better")
    assert c.patch(f"/api/manuals/{mid}", json={"note": "by a mentor"}, headers=H(COACH)).json()["title"] == "Bandsaw", "only what is sent changes"
    assert add_to(c, COACH, mid, "c.pdf", PDF + b"c").status_code == 200, "a mentor may add to anyone's item"
    assert c.delete(f"/api/manuals/{mid}", headers=H(COACH)).status_code == 200
    assert c.get(m["files"][0]["url"], headers=H(ANA)).status_code == 404 and c.delete(f"/api/manuals/{mid}", headers=H(COACH)).status_code == 404
    assert not (c.shelf / "files" / mid).exists()


def test_an_edit_needs_a_title_and_a_listed_category(c):
    mid = add(c, ANA, "a.pdf").json()["id"]
    assert c.patch(f"/api/manuals/{mid}", json={"title": "  "}, headers=H(ANA)).status_code == 400
    assert c.patch(f"/api/manuals/{mid}", json={"category": "Snacks"}, headers=H(ANA)).status_code == 400


def test_removing_files_and_the_last_one_takes_the_item(c):
    m = add(c, ANA, "a.pdf").json()
    m = add_to(c, ANA, m["id"], "a.txt", TXT).json()
    pdf, txt = m["files"]
    r = c.delete(f"/api/manuals/{m['id']}/files/{pdf['fid']}", headers=H(ANA)).json()
    assert [f["name"] for f in r["item"]["files"]] == ["a.txt"] and c.get(pdf["url"], headers=H(ANA)).status_code == 404
    assert [p.name for p in (c.shelf / "files" / m["id"]).iterdir()] == ["a.txt"]
    assert add(c, BEN, "again.pdf").status_code == 200, "a removed file may be added again"
    assert c.delete(f"/api/manuals/{m['id']}/files/{txt['fid']}", headers=H(ANA)).json()["item"] is None
    assert [i["title"] for i in items(c)] == ["again"], "the emptied item is gone"
    assert c.delete(f"/api/manuals/{m['id']}/files/{txt['fid']}", headers=H(ANA)).status_code == 404


def test_an_older_one_file_manual_becomes_an_item(c, tmp_path):
    """A shelf from before items (meta with "file", no "files"), as an old export unpacks: it shows up as an item in Other."""
    old_id = "0123456789ab"
    (c.shelf / "files" / old_id).mkdir(parents=True)
    (c.shelf / "files" / old_id / "Bandsaw_manual.pdf").write_bytes(PDF)
    (c.shelf / "meta").mkdir(parents=True, exist_ok=True)
    (c.shelf / "meta" / f"{old_id}.json").write_text(json.dumps({"id": old_id, "name": "Bandsaw manual.pdf", "file": "Bandsaw_manual.pdf",
        "note": "page 14", "by": ANA, "at": 1700000000, "size": len(PDF), "sha256": "x", "kind": "PDF"}))
    got = items(c)
    assert [(i["title"], i["category"], i["note"], i["by_name"]) for i in got] == [("Bandsaw manual", "Other", "page 14", "Ana R")]
    f = got[0]["files"][0]
    assert f["name"] == "Bandsaw manual.pdf" and c.get(f["url"], headers=H(BEN)).content == PDF
    meta = json.loads((c.shelf / "meta" / f"{old_id}.json").read_text())
    assert "files" in meta and "file" not in meta, "the upgrade is written back"
    old = c.get(f"/manuals/file/{old_id}?download=1", headers=H(BEN), follow_redirects=False)
    assert old.status_code == 307 and old.headers["location"] == f"/manuals/file/{old_id}/{f['fid']}?download=1", "an old link still works"
    assert c.patch(f"/api/manuals/{old_id}", json={"category": "Build"}, headers=H(ANA)).json()["category"] == "Build"


def test_an_item_under_an_earlier_category_name_moves_to_its_tree(c):
    m = add(c, ANA, "a.pdf").json()
    meta = c.shelf / "meta" / f"{m['id']}.json"
    for old, tree in (("Shop Tools & Machines", "Build"), ("Game & Rules", "Competition"), ("CAD & Design", "Design")):
        meta.write_text(json.dumps({**json.loads(meta.read_text()), "category": old}))
        assert items(c)[0]["category"] == tree
        assert json.loads(meta.read_text())["category"] == tree, "the move is written back"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "category": "Snacks"}))
    assert items(c)[0]["category"] == "Other", "a name nobody knows shows under Other"


def test_ids_cannot_reach_other_files(c):
    m = add(c, ANA, "a.pdf").json()
    for bad in ("%2e%2e", "..%2F..%2Fapp.py", "0" * 12, "x", "A" * 12):
        assert c.get(f"/manuals/file/{bad}", headers=H(ANA)).status_code in (404, 422)
        assert c.get(f"/manuals/file/{m['id']}/{bad}", headers=H(ANA)).status_code in (404, 422)
        assert c.delete(f"/api/manuals/{bad}", headers=H(COACH)).status_code in (404, 405, 422)
        assert c.delete(f"/api/manuals/{m['id']}/files/{bad}", headers=H(COACH)).status_code in (404, 405, 422)


def test_a_page_on_another_site_cannot_add_or_delete(c):
    assert add(c, ANA, "a.pdf", **{"Sec-Fetch-Site": "cross-site"}).status_code == 403
    m = add(c, ANA, "a.pdf").json()
    assert add_to(c, ANA, m["id"], "b.txt", TXT, **{"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert c.delete(f"/api/manuals/{m['id']}", headers=H(ANA, **{"Sec-Fetch-Site": "cross-site"})).status_code == 403


def test_mentors_export_the_whole_shelf(c):
    a = add(c, ANA, "Bandsaw.pdf", note="saw").json()
    add_to(c, ANA, a["id"], "Bandsaw video.mp4", MP4)
    add(c, BEN, "Lathe.pdf", PDF + b"2", note="lathe")
    assert c.get("/api/manuals/export.zip", headers=H(ANA)).status_code == 403, "students cannot export"
    assert c.get("/api/manuals", headers=H(ANA)).json()["me"]["mentor"] is False and c.get("/api/manuals", headers=H(COACH)).json()["me"]["mentor"] is True
    r = c.get("/api/manuals/export.zip", headers=H(COACH))
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip" and "team2429_manuals_" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "README.txt" in names and "index.json" in names
    assert {f"files/{a['id']}/Bandsaw.pdf", f"files/{a['id']}/Bandsaw_video.mp4", f"meta/{a['id']}.json"} <= set(names)
    assert sum(n.startswith("files/") for n in names) == 3 and z.read(f"files/{a['id']}/Bandsaw.pdf") == PDF


def test_an_export_rebuilds_the_shelf_in_a_new_place(c, tmp_path):
    m = add(c, ANA, "Bandsaw.pdf", note="saw", title="Bandsaw", category="Safety").json()
    add_to(c, ANA, m["id"], "Bandsaw.txt", TXT)
    z = zipfile.ZipFile(io.BytesIO(c.get("/api/manuals/export.zip", headers=H(COACH)).content))
    new = tmp_path / "rebuilt"
    z.extractall(new / "manuals")                                       # "unpack it into the manuals folder"
    env = {"CF_ACCESS_TEAM_DOMAIN": "team", "CF_ACCESS_AUD": "aud", "DATA_DIR": str(new), "MIN_FREE_GB": "0"}
    c2 = TestClient(create_app(Settings(env), verifier=lambda t: t, roster=FakeGear()))
    got = items(c2, BEN)
    assert [(i["title"], i["category"], i["note"], i["by_name"]) for i in got] == [("Bandsaw", "Safety", "saw", "Ana R")]
    assert [c2.get(f["url"], headers=H(BEN)).content for f in got[0]["files"]] == [PDF, TXT]


def test_no_export_left_behind(c):
    add(c, ANA, "a.pdf")
    assert c.get("/api/manuals/export.zip", headers=H(COACH)).status_code == 200
    assert list((c.shelf / "tmp").glob("*")) == [], "the export is deleted once it has been sent"


def test_local_preview_works_without_cloudflare(tmp_path):
    lc = TestClient(create_app(Settings({"LOCAL_MODE": "1", "DATA_DIR": str(tmp_path), "MIN_FREE_GB": "0"})))
    assert lc.post("/api/manuals", content=PDF, headers={"X-Filename": "a.pdf"}).status_code == 200
    assert lc.get("/api/manuals").json()["me"]["mentor"] is True and lc.get("/api/manuals/export.zip").status_code == 200


class PhoneGear(FakeGear):
    """A Gear that still holds a phone number, and records what the portal sends it."""
    sent = None

    def call(self, method, path, as_email, body=None):
        PhoneGear.sent = body
        return 200, {"me": {"id": as_email, "mentor": True}, "people": [{"id": ANA, "first": "Ana", "slack": "ana", "phone": "(818) 555-0123"}]}


def test_the_roster_carries_no_phone_numbers(tmp_path):
    env = {"CF_ACCESS_TEAM_DOMAIN": "team", "CF_ACCESS_AUD": "aud", "DATA_DIR": str(tmp_path), "MIN_FREE_GB": "0"}
    pc = TestClient(create_app(Settings(env), verifier=lambda t: t, roster=PhoneGear()))
    assert "phone" not in pc.get("/api/roster", headers=H(COACH)).text and "555" not in pc.get("/api/backup.json", headers=H(COACH)).text
    pc.post("/api/roster/edit", json={"id": ANA, "slack": "ana", "phone": "(818) 555-0123"}, headers=H(COACH))
    assert PhoneGear.sent == {"id": ANA, "slack": "ana"}
    assert "hone" not in open("static/roster.js").read().replace("phone numbers", "")

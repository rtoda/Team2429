"""The tile order, the Team Roster and Manuals tiles, and the manuals shelf: who may add, read, change and export."""
import io
import sys
import zipfile
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portal_web.app import Settings, create_app  # noqa: E402

ANA, BEN, COACH = "ana@lacanadaengineeringclub.org", "ben@lacanadaengineeringclub.org", "coach@lacanadaengineeringclub.org"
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


def H(who, name=None, note=None, **more):
    h = {"Cf-Access-Jwt-Assertion": who}
    if name:
        h["X-Filename"] = quote(name)
    if note is not None:
        h["X-Note"] = quote(note)
    return {**h, **more}


def add(c, who, name, data=PDF, note="", **more):
    return c.post("/api/manuals", content=data, headers=H(who, name, note, **more))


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
    assert add(c, "someone@gmail.com", "a.pdf").status_code == 403
    assert c.get("/manuals", headers=H(ANA)).status_code == 200 and "Manuals" in c.get("/manuals", headers=H(ANA)).text


def test_add_list_view_and_download(c):
    r = add(c, ANA, "Bandsaw manual.pdf", note="Blade change on page 14")
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["name"] == "Bandsaw manual.pdf" and m["note"] == "Blade change on page 14" and m["by_name"] == "Ana R" and m["can_edit"]
    items = c.get("/api/manuals", headers=H(BEN)).json()["items"]
    assert [i["name"] for i in items] == ["Bandsaw manual.pdf"] and not items[0]["can_edit"]
    v = c.get(m["url"], headers=H(BEN))
    assert v.status_code == 200 and v.content == PDF and v.headers["content-type"] == "application/pdf" and v.headers["content-disposition"].startswith("inline")
    d = c.get(m["url"] + "?download=1", headers=H(BEN))
    assert d.headers["content-disposition"].startswith("attachment")
    assert c.get(m["url"]).status_code == 403, "files are for the team, not for anyone with the link"


def test_a_video_streams_with_ranges(c):
    mp4 = b"\x00\x00\x00\x18ftypmp42" + bytes(300)
    m = add(c, ANA, "Lathe tutorial.mp4", mp4).json()
    r = c.get(m["url"], headers=H(BEN, Range="bytes=0-99"))
    assert r.status_code == 206 and len(r.content) == 100 and r.headers["content-type"] == "video/mp4"


def test_what_is_refused(c):
    assert add(c, ANA, "run.exe", b"MZ" + bytes(50)).status_code == 415
    assert add(c, ANA, "page.html", b"<script>alert(1)</script>").status_code == 415, "nothing that runs script in the page"
    assert add(c, ANA, "fake.pdf", b"<script>alert(1)</script>").status_code == 415, "its first bytes must be what the extension says"
    assert add(c, ANA, "empty.pdf", b"").status_code == 400
    assert add(c, ANA, "big.pdf", PDF + bytes(1024 * 1024)).status_code == 413
    assert c.post("/api/manuals", content=PDF, headers=H(ANA)).status_code == 415, "no file name"
    assert c.get("/api/manuals", headers=H(ANA)).json()["items"] == []
    assert not list((c.shelf / "files").glob("*")) and not list((c.shelf / "tmp").glob("*")), "nothing kept from a refused upload"


def test_the_same_file_twice_is_refused(c):
    assert add(c, ANA, "a.pdf").status_code == 200
    r = add(c, BEN, "copy.pdf")
    assert r.status_code == 409 and "a.pdf" in r.json()["detail"]


def test_names_and_notes_are_made_safe(c):
    m = add(c, ANA, "../../etc/pass wd?.pdf", note="line one\nline two " + "x" * 400).json()
    assert m["name"] == "pass wd?.pdf" and "\n" not in m["note"] and len(m["note"]) <= 300
    assert [p.name for p in (c.shelf / "files" / m["id"]).iterdir()] == ["pass_wd.pdf"], "plain characters only on disk, inside its own folder"


def test_only_the_owner_or_a_mentor_changes_or_deletes(c):
    m = add(c, ANA, "a.pdf", note="first").json()
    assert c.patch(f"/api/manuals/{m['id']}", json={"note": "hacked"}, headers=H(BEN)).status_code == 403
    assert c.delete(f"/api/manuals/{m['id']}", headers=H(BEN)).status_code == 403
    assert c.patch(f"/api/manuals/{m['id']}", json={"note": "better"}, headers=H(ANA)).json()["note"] == "better"
    assert c.patch(f"/api/manuals/{m['id']}", json={"note": "by a mentor"}, headers=H(COACH)).status_code == 200
    assert c.delete(f"/api/manuals/{m['id']}", headers=H(COACH)).status_code == 200
    assert c.get(m["url"], headers=H(ANA)).status_code == 404 and c.delete(f"/api/manuals/{m['id']}", headers=H(COACH)).status_code == 404


def test_ids_cannot_reach_other_files(c):
    for bad in ("%2e%2e", "..%2F..%2Fapp.py", "0" * 12, "x", "A" * 12):
        assert c.get(f"/manuals/file/{bad}", headers=H(ANA)).status_code in (404, 422)
        assert c.delete(f"/api/manuals/{bad}", headers=H(COACH)).status_code in (404, 405, 422)


def test_a_page_on_another_site_cannot_add_or_delete(c):
    assert add(c, ANA, "a.pdf", **{"Sec-Fetch-Site": "cross-site"}).status_code == 403
    m = add(c, ANA, "a.pdf").json()
    assert c.delete(f"/api/manuals/{m['id']}", headers=H(ANA, **{"Sec-Fetch-Site": "cross-site"})).status_code == 403


def test_mentors_export_the_whole_shelf(c):
    a = add(c, ANA, "Bandsaw.pdf", note="saw").json()
    add(c, BEN, "Lathe.pdf", PDF + b"2", note="lathe")
    assert c.get("/api/manuals/export.zip", headers=H(ANA)).status_code == 403, "students cannot export"
    assert c.get("/api/manuals", headers=H(ANA)).json()["me"]["mentor"] is False and c.get("/api/manuals", headers=H(COACH)).json()["me"]["mentor"] is True
    r = c.get("/api/manuals/export.zip", headers=H(COACH))
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip" and "team2429_manuals_" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "README.txt" in names and "index.json" in names
    assert f"files/{a['id']}/Bandsaw.pdf" in names and f"meta/{a['id']}.json" in names and sum(n.startswith("files/") for n in names) == 2
    assert z.read(f"files/{a['id']}/Bandsaw.pdf") == PDF


def test_an_export_rebuilds_the_shelf_in_a_new_place(c, tmp_path):
    add(c, ANA, "Bandsaw.pdf", note="saw")
    z = zipfile.ZipFile(io.BytesIO(c.get("/api/manuals/export.zip", headers=H(COACH)).content))
    new = tmp_path / "rebuilt"
    z.extractall(new / "manuals")                                       # "unpack it into the manuals folder"
    env = {"CF_ACCESS_TEAM_DOMAIN": "team", "CF_ACCESS_AUD": "aud", "DATA_DIR": str(new), "MIN_FREE_GB": "0"}
    c2 = TestClient(create_app(Settings(env), verifier=lambda t: t, roster=FakeGear()))
    items = c2.get("/api/manuals", headers=H(BEN)).json()["items"]
    assert [(i["name"], i["note"], i["by_name"]) for i in items] == [("Bandsaw.pdf", "saw", "Ana R")]
    assert c2.get(items[0]["url"], headers=H(BEN)).content == PDF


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

"""The Sim Playground: its tile's place, who may add, open, change and export simulators, and the sandbox every simulator runs in."""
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
SIM = b"""<!doctype html><html><head><meta charset="utf-8"><title>Arm  &amp; PID sim</title></head>
<body><canvas id="c"></canvas><script>document.title += "";</script></body></html>"""


class FakeGear:
    def call(self, method, path, as_email, body=None):
        return 200, {"me": {"id": as_email, "mentor": as_email == COACH}, "people": []}

    def name(self, email):
        return {ANA: "Ana R", BEN: "Ben K", COACH: "Coach R"}.get(email, email.split("@")[0])


@pytest.fixture
def c(tmp_path):
    env = {"CF_ACCESS_TEAM_DOMAIN": "team", "CF_ACCESS_AUD": "aud", "DATA_DIR": str(tmp_path / "data"), "SIMS_MAX_MB": "1", "MIN_FREE_GB": "0"}
    client = TestClient(create_app(Settings(env), verifier=lambda t: t, roster=FakeGear()))
    client.box = tmp_path / "data" / "sims"
    return client


def H(who, name=None, note=None, **more):
    h = {"Cf-Access-Jwt-Assertion": who}
    if name:
        h["X-Filename"] = quote(name)
    if note is not None:
        h["X-Note"] = quote(note)
    return {**h, **more}


def add(c, who, name="arm_sim.html", data=SIM, note="Arm on a 1:60 gearbox: drag the setpoint", **more):
    return c.post("/api/sims", content=data, headers=H(who, name, note, **more))


def test_the_tile_sits_with_the_team_pages_under_the_sites(c):
    page = c.get("/", headers=H(ANA)).text
    sites, team = page.split('<div class="grid team">')
    assert "Pit2429" in sites and "Sim Playground" not in sites
    assert team.index("Team Roster") < team.index("Manuals") < team.index("Sim Playground") and 'href="/sims"' in team
    assert "Sim Playground" in c.get("/help").text


def test_add_list_and_open(c):
    r = add(c, ANA)
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["title"] == "Arm & PID sim" and m["note"].startswith("Arm on a 1:60") and m["kind"] == "Simulator" and m["by_name"] == "Ana R"
    items = c.get("/api/sims", headers=H(BEN)).json()["items"]
    assert [i["title"] for i in items] == ["Arm & PID sim"] and not items[0]["can_edit"]
    assert c.get("/sims", headers=H(BEN)).status_code == 200
    run = c.get(m["url"], headers=H(BEN))
    assert run.status_code == 200 and run.content == SIM and run.headers["content-type"].startswith("text/html")
    d = c.get(m["url"] + "?download=1", headers=H(BEN))
    assert d.headers["content-disposition"].startswith("attachment") and d.headers["content-type"] == "application/octet-stream"


def test_a_simulator_runs_in_a_sandbox_never_as_this_site(c):
    m = add(c, ANA).json()
    csp = c.get(m["url"], headers=H(BEN)).headers["content-security-policy"]
    assert "sandbox allow-scripts" in csp and "allow-same-origin" not in csp, "an origin of its own: no cookies, no same-site requests"
    assert "frame-ancestors 'none'" in csp, "the site-wide policy is kept as well"
    assert "sandbox" not in c.get("/sims", headers=H(BEN)).headers["content-security-policy"], "the playground page itself is not sandboxed"


def test_only_signed_in_members(c):
    m = add(c, ANA).json()
    assert c.get("/sims").status_code == 403 and c.get("/api/sims").status_code == 403 and c.get(m["url"]).status_code == 403
    assert add(c, "someone@gmail.com").status_code == 403


def test_a_note_is_needed(c):
    r = add(c, ANA, note="   ")
    assert r.status_code == 400 and "note" in r.json()["detail"]
    m = add(c, ANA).json()
    assert c.patch(f"/api/sims/{m['id']}", json={"note": ""}, headers=H(ANA)).status_code == 400


def test_what_is_refused(c):
    assert add(c, ANA, "sim.pdf", b"%PDF-1.4").status_code == 415, "web pages only"
    assert add(c, ANA, "sim.html", b"MZ\x90\x00" + bytes(40)).status_code == 415, "a renamed program is not a page"
    assert add(c, ANA, "sim.html", b"just some words, no page").status_code == 415
    assert add(c, ANA, "sim.html", b"").status_code == 400
    assert add(c, ANA, "big.html", SIM + b" " * (1024 * 1024)).status_code == 413
    assert c.get("/api/sims", headers=H(ANA)).json()["items"] == []
    assert not list((c.box / "files").glob("*")) and not list((c.box / "tmp").glob("*")), "nothing kept from a refused upload"


def test_a_page_without_a_title_is_named_by_its_file(c):
    m = add(c, ANA, "Shooter sim.htm", b"<html><body><script>1</script></body></html>").json()
    assert m["title"] == "Shooter sim"


def test_the_same_file_twice_is_kept_and_shown_as_a_copy_for_a_mentor_to_delete(c):
    first = add(c, ANA).json()
    assert first["same_as"] == []
    r = add(c, BEN, "2429 off-season copy.html", note="our own version")
    assert r.status_code == 200, "a duplicate is taken, not refused"
    assert r.json()["same_as"] == ["Arm & PID sim"], "and it says which one it copies"
    items = {i["name"]: i for i in c.get("/api/sims", headers=H(COACH)).json()["items"]}
    assert items["arm_sim.html"]["same_as"] == ["Arm & PID sim"] and items["arm_sim.html"]["can_edit"], "both carry the flag; a mentor may delete"
    assert c.delete(f"/api/sims/{r.json()['id']}", headers=H(COACH)).status_code == 200
    assert c.get("/api/sims", headers=H(ANA)).json()["items"][0]["same_as"] == [], "once the copy is gone, the flag goes too"
    assert c.post("/api/manuals", content=b"%PDF-1.4", headers=H(ANA, "a.pdf")).status_code == 200
    assert c.post("/api/manuals", content=b"%PDF-1.4", headers=H(ANA, "b.pdf")).status_code == 409, "the manuals still refuse copies"


def test_a_page_whose_first_tag_comes_late_is_still_a_page(c):
    late = b"<!-- " + b"x" * 20000 + b" -->\n<html><body><script>1</script></body></html>"
    assert add(c, ANA, "late.html", late).status_code == 200


def test_only_the_owner_or_a_mentor_changes_or_deletes(c):
    m = add(c, ANA).json()
    assert c.patch(f"/api/sims/{m['id']}", json={"note": "mine now"}, headers=H(BEN)).status_code == 403
    assert c.delete(f"/api/sims/{m['id']}", headers=H(BEN)).status_code == 403
    assert c.patch(f"/api/sims/{m['id']}", json={"note": "better"}, headers=H(ANA)).json()["note"] == "better"
    assert c.delete(f"/api/sims/{m['id']}", headers=H(COACH)).status_code == 200
    assert c.get(m["url"], headers=H(ANA)).status_code == 404


def test_mentors_and_admins_remove_obsolete_or_inappropriate_ones(tmp_path):
    lead = "lead@lacanadaengineeringclub.org"                          # an admin, though Gear does not list them as a mentor
    env = {"CF_ACCESS_TEAM_DOMAIN": "team", "CF_ACCESS_AUD": "aud", "DATA_DIR": str(tmp_path), "MIN_FREE_GB": "0", "ADMIN_EMAILS": lead}
    c = TestClient(create_app(Settings(env), verifier=lambda t: t, roster=FakeGear()))
    a, b = add(c, ANA).json(), add(c, BEN, "other.html", SIM + b" ").json()
    assert all(i["can_edit"] for i in c.get("/api/sims", headers=H(COACH)).json()["items"]), "a mentor gets Delete on everyone's"
    assert all(i["can_edit"] for i in c.get("/api/sims", headers=H(lead)).json()["items"]), "so does an admin"
    assert c.delete(f"/api/sims/{a['id']}", headers=H(lead)).status_code == 200
    assert c.delete(f"/api/sims/{b['id']}", headers=H(COACH)).status_code == 200
    assert c.get("/api/sims", headers=H(ANA)).json()["items"] == []
    assert c.get("/api/sims/export.zip", headers=H(lead)).status_code == 200


def test_a_page_on_another_site_cannot_add_or_delete(c):
    assert add(c, ANA, **{"Sec-Fetch-Site": "cross-site"}).status_code == 403
    m = add(c, ANA).json()
    assert c.delete(f"/api/sims/{m['id']}", headers=H(ANA, **{"Sec-Fetch-Site": "cross-site"})).status_code == 403


def test_ids_cannot_reach_other_files(c):
    for bad in ("%2e%2e", "..%2F..%2Fapp.py", "0" * 12, "x"):
        assert c.get(f"/sims/run/{bad}", headers=H(ANA)).status_code in (404, 422)


def test_mentors_export_the_playground(c):
    m = add(c, ANA).json()
    assert c.get("/api/sims/export.zip", headers=H(ANA)).status_code == 403
    r = c.get("/api/sims/export.zip", headers=H(COACH))
    assert r.status_code == 200 and "team2429_sims_" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert "Sim Playground" in z.read("README.txt").decode() and z.read(f"files/{m['id']}/arm_sim.html") == SIM


def test_the_playground_and_the_manuals_are_apart(c):
    add(c, ANA)
    assert c.get("/api/manuals", headers=H(ANA)).json()["items"] == [], "a simulator is not a manual"
    pdf = c.post("/api/manuals", content=b"%PDF-1.4\n%%EOF", headers=H(ANA, "a.pdf"))
    assert pdf.status_code == 200 and len(c.get("/api/sims", headers=H(ANA)).json()["items"]) == 1
    assert c.post("/api/manuals", content=SIM, headers=H(ANA, "page.html")).status_code == 415, "the manuals still take no web pages"

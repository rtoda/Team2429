"""Signing in through Cloudflare Access (the team portal's e-mailed code) instead of the shared codes."""
import pytest
from fastapi.testclient import TestClient

from scout_web.app import create_app
from scout_web.config import ConfigError, Settings

from conftest import EVENT

CLUB = "lacanadaengineeringclub.org"


def verify(token):                     # a stand-in for Cloudflare's signature check: the "token" is the e-mail, "forged" fails
    if token == "forged":
        raise ValueError("bad signature")
    return token


@pytest.fixture
def sso(tmp_path, http):
    s = Settings(data_dir=tmp_path / "d", team=1012, event=EVENT, cf_team_domain="team", cf_aud="aud",
                 admin_emails="lead@example.com", extra_emails="parent@gmail.com", scout_code="oldscout", admin_code="worker-key")
    return TestClient(create_app(s, http=http, verifier=verify))


def as_(email, **extra):
    return {"Cf-Access-Jwt-Assertion": email, **extra} if email else extra


def test_config_says_sso_and_asks_for_no_code(sso):
    c = sso.get("/api/config").json()
    assert c["sso"] is True and c["scout_code"] is False


def test_levels_come_from_the_email(sso):
    assert sso.post("/api/check", headers=as_(f"Ana@{CLUB}")).json() == {"ok": True, "level": "scout", "email": f"ana@{CLUB}", "name": "ana"}
    assert sso.post("/api/check?level=admin", headers=as_("lead@example.com")).json()["level"] == "admin"
    assert sso.post("/api/check", headers=as_("parent@gmail.com")).json()["level"] == "scout"
    assert sso.post("/api/check?level=admin", headers=as_(f"ana@{CLUB}")).status_code == 403


@pytest.mark.parametrize("email", [None, "forged", "someone@gmail.com", f"x@{CLUB}.evil.com"])
def test_outsiders_see_nothing(sso, email):
    assert sso.get(f"/api/event/{EVENT}/teams", headers=as_(email)).status_code == 403


def test_a_scout_submits_and_only_an_admin_edits_the_pick_list(sso):
    m = sso.get(f"/api/event/{EVENT}/matches", headers=as_(f"ana@{CLUB}")).json()["matches"][0]
    body = {"event": EVENT, "match_key": m["key"], "scouter": "ana", "entries": [{"team": m["red"][0], "data": {"role": 0}}]}
    assert sso.post("/api/scout", json=body, headers=as_(f"ana@{CLUB}")).json() == {"saved": [m["red"][0]]}
    assert sso.put(f"/api/event/{EVENT}/picks", json={"dnp": [1]}, headers=as_(f"ana@{CLUB}")).status_code == 403
    assert sso.put(f"/api/event/{EVENT}/picks", json={"dnp": [1]}, headers=as_("lead@example.com")).json()["dnp"] == [1]


def test_old_scout_code_means_nothing_but_the_worker_key_still_works(sso):
    assert sso.get(f"/api/event/{EVENT}/teams", headers={"X-Scout-Code": "oldscout"}).status_code == 403
    assert sso.put(f"/api/event/{EVENT}/picks", json={"dnp": [2]}, headers={"X-Scout-Code": "worker-key"}).status_code == 200


def test_open_paths(sso):
    assert sso.get("/healthz").status_code == 200
    assert sso.get("/apple-touch-icon.png").headers["content-type"] == "image/png"


def test_sso_needs_admin_emails_but_not_an_admin_code(tmp_path):
    with pytest.raises(ConfigError):
        Settings(data_dir=tmp_path, cf_team_domain="team", cf_aud="aud").check()
    Settings(data_dir=tmp_path, cf_team_domain="team", cf_aud="aud", admin_emails="a@b.org").check()


def test_a_request_from_another_site_is_refused_and_pages_cannot_be_framed(sso):
    body = {"dnp": [3]}
    lead = as_("lead@example.com")
    assert sso.put(f"/api/event/{EVENT}/picks", json=body, headers={**lead, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert sso.put(f"/api/event/{EVENT}/picks", json=body, headers={**lead, "Origin": "https://evil.example"}).status_code == 403
    assert sso.put(f"/api/event/{EVENT}/picks", json=body, headers={**lead, "Sec-Fetch-Site": "same-origin"}).status_code == 200
    assert sso.put(f"/api/event/{EVENT}/picks", json=body, headers={"X-Scout-Code": "worker-key"}).status_code == 200, "the worker: no browser headers"
    assert sso.get("/").headers["x-frame-options"] == "DENY"


def test_check_gives_the_team_lists_name(tmp_path, http):
    from scout_web.roster import Roster
    s = Settings(data_dir=tmp_path / "r", team=1012, event=EVENT, cf_team_domain="team", cf_aud="aud", admin_emails="lead@example.com")
    c = TestClient(create_app(s, http=http, verifier=verify, roster=Roster("http://gear", "k", fetch=lambda: {f"ana@{CLUB}": "Ana R"})))
    assert c.post("/api/check", headers=as_(f"ana@{CLUB}")).json()["name"] == "Ana R"


def test_the_portal_fetches_the_backup_with_the_backup_key(tmp_path, http):
    """Download everything (the portal): the whole backup plus the code, with BACKUP_KEY over the private network only."""
    import io
    import zipfile
    key = "s" * 32
    s = Settings(data_dir=tmp_path / "d", team=1012, event=EVENT, cf_team_domain="team", cf_aud="aud", admin_emails="lead@example.com",
                 backup_key=key)
    c = TestClient(create_app(s, http=http, verifier=verify))
    r = c.get("/api/backup.zip?source=1", headers={"X-Backup-Key": key})
    assert r.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert {"README.txt", "scout.db", "scout2429.json", "source/scout_web/app.py"} <= set(names)
    assert not any(n.endswith(".env") for n in names)
    assert "source/" in zipfile.ZipFile(io.BytesIO(r.content)).read("README.txt").decode()
    assert not any(n.startswith("source/") for n in zipfile.ZipFile(io.BytesIO(
        c.get("/api/backup.zip", headers=as_("lead@example.com")).content)).namelist()), "the admin's own button: data only"
    assert c.get("/api/backup.zip", headers={"X-Backup-Key": key, "Cf-Connecting-IP": "203.0.113.9"}).status_code == 403
    assert c.get("/api/backup.zip", headers={"X-Backup-Key": "x" * 32}).status_code == 403

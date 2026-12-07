"""Signing in through Cloudflare Access (the team portal's e-mailed code) instead of the shared codes."""
import pytest
from fastapi.testclient import TestClient

from gear_web.app import create_app
from gear_web.config import ConfigError, Settings

CLUB = "lacanadaengineeringclub.org"


def verify(token):                     # a stand-in for Cloudflare's signature check: the "token" is the e-mail, "forged" fails
    if token == "forged":
        raise ValueError("bad signature")
    return token


@pytest.fixture
def sso(tmp_path):
    s = Settings(data_dir=tmp_path / "d", seed_catalog=False, cf_team_domain="team", cf_aud="aud",
                 admin_emails="Coach@Example.com", extra_emails="parent@gmail.com", team_code="old", admin_code="oldadmin")
    return TestClient(create_app(s, verifier=verify))


def as_(email, **extra):
    return {"Cf-Access-Jwt-Assertion": email, **extra} if email else extra


def test_config_says_sso_and_asks_for_no_code(sso):
    c = sso.get("/api/config").json()
    assert c["sso"] is True and c["team_code"] is False


def test_club_member_is_team_and_admin_is_named_by_email(sso):
    r = sso.post("/api/check", headers=as_(f"Student@{CLUB}")).json()
    assert r == {"ok": True, "level": "team", "email": f"student@{CLUB}", "name": "student"}
    assert sso.post("/api/check", headers=as_("coach@example.com")).json()["level"] == "admin"
    assert sso.post("/api/check", headers=as_("parent@gmail.com")).json()["level"] == "team"


@pytest.mark.parametrize("email", [None, "forged", "someone@gmail.com", f"x@{CLUB}.evil.com"])
def test_outsiders_get_nothing(sso, email):
    assert sso.get("/api/summary", headers=as_(email)).status_code == 403


def test_old_codes_mean_nothing_once_sso_is_on(sso):
    assert sso.get("/api/summary", headers={"X-Gear-Code": "oldadmin"}).status_code == 403
    r = sso.put("/api/budget", json={"amount": 9}, headers=as_(f"s@{CLUB}", **{"X-Gear-Code": "oldadmin"}))
    assert r.status_code == 403, "a student who knows the old admin code is still a student"


def test_admin_only_actions_follow_the_email(sso):
    assert sso.put("/api/budget", json={"amount": 5000}, headers=as_(f"s@{CLUB}")).status_code == 403
    assert sso.put("/api/budget", json={"amount": 5000}, headers=as_("coach@example.com")).json()["amount"] == 5000


def test_name_comes_from_the_team_list_not_the_phone(sso):
    h = as_(f"alex.s@{CLUB}")
    assert sso.post("/api/wishes", json={"description": "M5 bolts", "qty": 2}, headers=h).status_code == 200
    assert sso.post("/api/wishes", json={"description": "M6 bolts", "qty": 1}, headers={**h, "X-Gear-Who": "Alex"}).status_code == 200
    who = {w["needed_by"] for w in sso.get("/api/wishes", headers=h).json()}
    assert who == {"alex.s"}, "signed in by e-mail, a typed name does not count"


def test_the_cookie_works_like_the_header(sso):
    sso.cookies.set("CF_Authorization", f"a@{CLUB}")
    assert sso.get("/api/summary").status_code == 200


def test_open_paths(sso):
    assert sso.get("/healthz").status_code == 200
    assert sso.get("/apple-touch-icon.png").headers["content-type"] == "image/png"


def test_sso_needs_admin_emails(tmp_path):
    with pytest.raises(ConfigError):
        Settings(data_dir=tmp_path, cf_team_domain="team", cf_aud="aud").check()
    Settings(data_dir=tmp_path, cf_team_domain="team", cf_aud="aud", admin_emails="a@b.org").check()   # no ADMIN_CODE needed


def test_without_cloudflare_the_codes_still_work(client):
    assert client.post("/api/check").json()["level"] == "team"

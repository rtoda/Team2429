"""One name per sign-in e-mail, on every team site: Skill2429's people list decides, Gear records it, and shares it (/roster.json)."""
import pytest
from fastapi.testclient import TestClient

from gear_web.app import create_app
from gear_web.config import Settings

CLUB = "example.org"
ANA, BEN, COACH = f"ana.r@{CLUB}", f"ben.k@{CLUB}", "coach@example.com"


def as_(email, typed=""):
    return {"Cf-Access-Jwt-Assertion": email, "X-Gear-Who": typed}


@pytest.fixture
def c(tmp_path):
    s = Settings(data_dir=tmp_path / "d", seed_catalog=False, cf_team_domain="t", cf_aud="a", admin_emails=COACH, roster_key="k" * 24)
    return TestClient(create_app(s, verifier=lambda token: token))


def wish_by(c, email, typed=""):
    c.post("/api/wishes", json={"description": "M5 bolts", "qty": 1}, headers=as_(email, typed))
    return c.get("/api/wishes", headers=as_(email)).json()[-1]["needed_by"]


def test_gear_records_the_lists_name_never_a_typed_one(c):
    assert wish_by(c, ANA, "Coach R") == "Ana R", "a name typed on a phone does not count once signed in: the stand-in from the e-mail does"
    c.put("/api/skills/me", json={"name": "Ana R"}, headers=as_(ANA))
    assert wish_by(c, ANA) == "Ana R"
    assert c.post("/api/check", headers=as_(ANA)).json()["name"] == "Ana R"


def test_a_student_names_themselves_once_then_only_a_mentor(c):
    assert c.put("/api/skills/me", json={"name": "Ana R"}, headers=as_(ANA)).status_code == 200
    assert c.put("/api/skills/me", json={"name": "Coach R"}, headers=as_(ANA)).status_code == 403
    assert c.patch("/api/skills/people", json={"id": ANA, "name": "Ana Rod"}, headers=as_(COACH)).status_code == 200
    assert wish_by(c, ANA) == "Ana Rod", "a mentor's change shows at once"


def test_two_people_cannot_have_the_same_name(c):
    c.put("/api/skills/me", json={"name": "Ana R"}, headers=as_(ANA))
    c.get("/api/skills/state", headers=as_(BEN))
    assert c.put("/api/skills/me", json={"name": "ana r"}, headers=as_(BEN)).status_code == 409
    assert c.post("/api/skills/people", json={"email": f"new@{CLUB}", "name": "Ana R"}, headers=as_(COACH)).status_code == 409


def test_the_list_is_shared_only_with_the_key(c):
    c.put("/api/skills/me", json={"name": "Ana R"}, headers=as_(ANA))
    assert c.get("/roster.json").status_code == 404
    assert c.get("/roster.json", headers={"X-Roster-Key": "wrong"}).status_code == 404
    assert c.get("/roster.json", headers={"X-Roster-Key": "k" * 24}).json()["names"][ANA] == "Ana R"


def test_no_key_no_list(tmp_path):
    c = TestClient(create_app(Settings(data_dir=tmp_path / "d", seed_catalog=False, cf_team_domain="t", cf_aud="a", admin_emails=COACH),
                              verifier=lambda t: t))
    assert c.get("/roster.json", headers={"X-Roster-Key": ""}).status_code == 404

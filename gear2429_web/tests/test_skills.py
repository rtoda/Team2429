"""Skill2429 (gear_web/skills.py): the trees, who may sign off, what a save keeps and deletes."""
import copy

import pytest
from fastapi.testclient import TestClient

from gear_web.app import create_app
from gear_web.config import Settings
from gear_web.skills import parse_set

CLUB = "example.org"
ANA, BEN, COACH, HELPER = f"ana@{CLUB}", f"ben@{CLUB}", "coach@example.com", f"helper@{CLUB}"


def as_(email, name=""):
    return {"Cf-Access-Jwt-Assertion": email, "X-Gear-Who": name}


@pytest.fixture
def c(tmp_path):
    s = Settings(data_dir=tmp_path / "d", seed_catalog=False, cf_team_domain="t", cf_aud="a", admin_emails=COACH, skill_mentor_emails=HELPER)
    return TestClient(create_app(s, verifier=lambda token: token))


def state(c, who=ANA, name="Ana R"):
    r = c.get("/api/skills/state", headers=as_(who, name))
    assert r.status_code == 200, r.text
    return r.json()


def test_the_address_without_the_s_leads_to_the_page(c):
    r = c.get("/skill?x=1", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/skills?x=1"
    assert "Skill2429" in c.get("/skill").text


def test_page_and_starter_trees(c):
    assert "Skill2429" in c.get("/skills").text
    st = state(c)
    me = st["me"]
    assert {k: me[k] for k in ("name", "mentor", "signs")} == {"name": "Ana", "mentor": False, "signs": []}, "a stand-in made from the e-mail"
    assert "@" not in me["id"] and "@" not in str(st["people"]) and "@" not in str(st["progress"]), "a student's page has no e-mails"
    c.put("/api/skills/me", json={"name": "Ana R"}, headers=as_(ANA))
    st = state(c)
    assert st["me"]["name"] == "Ana R"
    assert [t["key"] for t in st["set"]["trees"]][:2] == ["safety", "build"] and st["set"]["trees"][1]["requires"] == "safety"
    assert [p["id"] for p in st["people"]] == [me["id"]], "opening the page puts you on the list (under your alias)"
    assert [p["id"] for p in state(c, COACH, "Coach")["people"]] == [ANA, COACH], "a mentor's page names people by e-mail"


def test_needs_a_sign_in(c):
    assert c.get("/api/skills/state").status_code == 403


def test_only_mentors_sign_off_and_only_students_are_signed_off(c):
    for who, name in ((ANA, "Ana R"), (BEN, "Ben K"), (COACH, "Coach")):
        c.put("/api/skills/me", json={"name": name}, headers=as_(who))
    body = {"people": [ANA, BEN], "skills": ["saf-rules", "saf-ppe"], "status": "complete"}
    assert c.post("/api/skills/progress", json=body, headers=as_(ANA)).status_code == 403, "a student cannot sign off"
    assert c.post("/api/skills/progress", json=body, headers=as_(COACH, "Coach")).json() == {"changed": 4}
    assert c.post("/api/skills/progress", json=body, headers=as_(COACH, "Coach")).json() == {"changed": 0}, "the same again changes nothing"
    assert c.post("/api/skills/progress", json={**body, "people": [COACH]}, headers=as_(COACH)).status_code == 400, "not for a mentor"
    assert c.post("/api/skills/progress", json={**body, "skills": ["nope"]}, headers=as_(COACH)).status_code == 400
    st = state(c, COACH, "Coach")
    assert st["progress"][ANA]["saf-ppe"][:2] == ["complete", "Coach"]
    assert {p["id"]: p["mentor"] for p in st["people"]} == {ANA: False, BEN: False, COACH: True}
    # the extra mentor list signs off without being a Gear admin
    assert c.post("/api/skills/progress", json={"people": [BEN], "skills": ["saf-rules"], "status": ""}, headers=as_(HELPER, "Helper")).json() == {"changed": 1}
    assert "saf-rules" not in state(c, COACH, "Coach")["progress"][BEN]
    assert c.put("/api/budget", json={"amount": 1}, headers=as_(HELPER)).status_code == 403, "...and is still not a Gear admin"


def test_saving_trees_keeps_progress_by_key_and_deletes_it_with_the_skill(c):
    c.put("/api/skills/me", json={"name": "Ana R"}, headers=as_(ANA)); c.put("/api/skills/me", json={"name": "Coach"}, headers=as_(COACH))
    st = state(c)
    c.post("/api/skills/progress", json={"people": [ANA], "skills": ["saf-rules", "saf-ppe"], "status": "complete"}, headers=as_(COACH, "Coach"))
    new = copy.deepcopy(st["set"])
    shop = new["trees"][0]["categories"][0]
    shop["skills"][0]["name"] = "The shop rules"                              # renamed: kept
    shop["skills"] = [k for k in shop["skills"] if k["key"] != "saf-ppe"]     # deleted: its sign-offs go
    for k in shop["skills"]:
        k["requires"] = [r for r in k["requires"] if r != "saf-ppe"]
    assert c.put("/api/skills/set", json={"set": new, "rev": st["rev"]}, headers=as_(ANA)).status_code == 403
    pv = c.post("/api/skills/set/preview", json={"set": new}, headers=as_(COACH)).json()
    assert pv["removed"] == ["Eye, ear and hand protection"] and pv["renamed"] == ["Shop rules → The shop rules"]
    assert pv["lost"] == [{"skill": "Eye, ear and hand protection", "people": ["Ana R"]}]
    assert c.put("/api/skills/set", json={"set": new, "rev": st["rev"]}, headers=as_(COACH)).json() == {"rev": st["rev"] + 1}
    after = state(c, COACH, "Coach")
    assert list(after["progress"][ANA]) == ["saf-rules"]
    assert c.put("/api/skills/set", json={"set": new, "rev": st["rev"]}, headers=as_(COACH)).status_code == 409, "an old copy cannot overwrite a newer save"


def test_a_bad_file_is_refused_with_reasons(c):
    st = state(c, COACH, "Coach")
    bad = copy.deepcopy(st["set"])
    bad["trees"][0]["categories"][0]["skills"][0]["requires"] = ["saf-hazard"]        # a loop: rules -> hazard -> ppe -> rules
    bad["trees"][1]["requires"] = "nowhere"
    bad["trees"][2]["categories"][0]["skills"][0]["key"] = "saf-rules"                # the same key twice
    r = c.post("/api/skills/set/preview", json={"set": bad}, headers=as_(COACH))
    assert r.status_code == 400
    text = " ".join(r.json()["detail"]["problems"])
    assert "requiring itself" in text and "nowhere" in text and "two skills" in text
    assert parse_set({"nope": 1})[1] and parse_set([])[1]


def test_people_add_rename_hide(c):
    state(c, COACH, "Coach"); c.put("/api/skills/me", json={"name": "Ana R"}, headers=as_(ANA))
    assert c.post("/api/skills/people", json={"email": BEN, "name": "Ben K"}, headers=as_(ANA)).status_code == 403
    assert c.post("/api/skills/people", json={"email": "not an email"}, headers=as_(COACH)).status_code == 400
    c.post("/api/skills/people", json={"email": BEN.upper(), "name": "Ben K"}, headers=as_(COACH))
    assert state(c, BEN, "Benjamin")["me"]["name"] == "Ben K", "a name a mentor gave is kept when the student first signs in"
    assert c.put("/api/skills/me", json={"name": "Ben Kim"}, headers=as_(BEN)).status_code == 403, "a name a mentor set is theirs to change"
    c.patch("/api/skills/people", json={"id": BEN, "name": "Ben Kim"}, headers=as_(COACH))
    c.patch("/api/skills/people", json={"id": BEN, "hidden": True}, headers=as_(COACH))
    assert BEN not in [p["id"] for p in state(c)["people"]], "students do not see hidden people"
    assert {p["id"]: p["hidden"] for p in state(c, COACH)["people"]}[BEN] is True
    rows = c.get("/api/skills/export.csv", headers=as_(COACH)).text.splitlines()
    assert rows[0].startswith("tree,category,skill,key") and "Ben Kim" not in rows[0] and "Ana R" in rows[0]


def test_the_inventory_database_is_not_touched(c, tmp_path):
    state(c)
    assert (tmp_path / "d" / "skills.db").exists() and (tmp_path / "d" / "gear.db").exists()

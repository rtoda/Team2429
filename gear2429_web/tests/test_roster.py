"""The team roster on Skill2429's people list: names, Slack, student leaders, no phone numbers, e-mails only for mentors; who may change what (the portal asks with the key)."""
import pytest
from fastapi.testclient import TestClient

from gear_web.app import create_app
from gear_web.config import Settings

CLUB = "example.org"
ANA, BEN, COACH = f"ana@{CLUB}", f"ben@{CLUB}", f"coach@{CLUB}"
KEY = "k" * 24


@pytest.fixture
def c(tmp_path):
    s = Settings(data_dir=tmp_path / "d", seed_catalog=False, cf_team_domain="t", cf_aud="a", admin_emails=COACH, roster_key=KEY)
    return TestClient(create_app(s, verifier=lambda t: t))


def portal(c, method, path, as_email, body=None, key=KEY):
    return c.request(method, path, headers={"X-Roster-Key": key, "X-Roster-As": as_email}, json=body)


def people(c, as_email=COACH):
    return {p["id"]: p for p in portal(c, "GET", "/roster/people", as_email).json()["people"]}


def test_only_the_portal_with_the_key_reads_it(c):
    assert portal(c, "GET", "/roster/people", ANA, key="wrong").status_code == 404
    assert c.get("/roster/people", headers={"Cf-Access-Jwt-Assertion": ANA}).status_code == 404, "signed in is not enough"
    r = portal(c, "GET", "/roster/people", ANA).json()
    assert r["me"] == {"id": ANA, "mentor": False, "auto": True} and r["people"][0]["category"] == "student"


def test_a_student_fills_in_their_own_details(c):
    r = portal(c, "POST", "/roster/edit", ANA, {"first": "Ana", "last": "Rodriguez", "slack": "@Ana  Rodriguez", "phone": "(818) 555-0123"})
    assert r.status_code == 200, r.text
    p = people(c)[ANA]
    assert (p["first"], p["last"], p["name"], p["slack"]) == ("Ana", "Rodriguez", "Ana R", "Ana Rodriguez")
    assert "phone" not in p and "555" not in r.text, "a phone number sent along is not kept"
    assert c.get("/roster.json", headers={"X-Roster-Key": KEY}).json()["names"][ANA] == "Ana R", "every site shows first name + last initial"
    assert portal(c, "POST", "/roster/edit", ANA, {"last": "R"}).status_code == 200, "back to the initial: fine"
    assert portal(c, "POST", "/roster/edit", ANA, {"last": "Smith"}).status_code == 403, "a different last name is a mentor's change"
    assert portal(c, "POST", "/roster/edit", ANA, {"first": "Coach"}).status_code == 403, "the first name is set once"
    assert portal(c, "POST", "/roster/edit", ANA, {"slack": "bad name!"}).status_code == 400


def test_students_cannot_change_others_or_lead(c):
    people(c, BEN)
    assert portal(c, "POST", "/roster/edit", ANA, {"id": BEN, "slack": "x"}).status_code == 403
    assert portal(c, "POST", "/roster/edit", ANA, {"leader": True, "role": "Captain"}).status_code == 403
    assert portal(c, "POST", "/roster/add", ANA, {"email": f"x@{CLUB}", "first": "X"}).status_code == 403


def test_mentor_sets_leaders_adds_people_and_names_are_unique(c):
    people(c, COACH); people(c, BEN)
    assert portal(c, "POST", "/roster/edit", COACH, {"id": BEN, "first": "Ben", "last": "K", "category": "leader", "role": "Build lead"}).status_code == 200
    r = portal(c, "POST", "/roster/add", COACH, {"email": f"Dana@{CLUB}", "first": "Dana", "last": "Park", "slack": "dana"})
    assert r.status_code == 200 and r.json()["person"]["last"] == "Park"
    assert portal(c, "POST", "/roster/add", COACH, {"email": f"bk@{CLUB}", "first": "Ben", "last": "Kim"}).status_code == 409, "a second Ben K"
    cats = {p["id"]: (p["category"], p["role"]) for p in people(c).values()}
    assert cats[BEN] == ("leader", "Build lead") and cats[COACH] == ("mentor", "") and cats[f"dana@{CLUB}"] == ("student", "")
    portal(c, "POST", "/roster/edit", COACH, {"id": BEN, "category": "student"})
    assert people(c)[BEN]["category"] == "student" and people(c)[BEN]["role"] == "", "the role shows only for a leader"


def test_an_adult_listed_with_the_mentors_does_not_sign_off(c):
    people(c, COACH), people(c, ANA)
    grace = f"grace@{CLUB}"
    assert portal(c, "POST", "/roster/add", COACH, {"email": grace, "first": "Grace", "last": "Kim", "category": "mentor"}).status_code == 200
    p = people(c)[grace]
    assert p["category"] == "mentor" and p["signs_off"] is False
    assert portal(c, "POST", "/roster/edit", grace, {"id": ANA, "slack": "x"}).status_code == 403, "listed as a mentor is not a mentor's rights"
    s = c.get("/api/skills/state", headers={"Cf-Access-Jwt-Assertion": grace}).json()
    assert s["me"]["mentor"] is False and "Grace K" in [x["name"] for x in s["people"] if x["mentor"]], "not a student in Skill2429 either"
    assert portal(c, "POST", "/roster/edit", COACH, {"id": COACH, "category": "student"}).status_code == 400, "an admin stays a mentor"
    assert portal(c, "POST", "/roster/edit", ANA, {"category": "mentor"}).status_code == 403


def test_names_chosen_before_the_roster_are_kept(c):
    c.put("/api/skills/me", json={"name": "Ana R"}, headers={"Cf-Access-Jwt-Assertion": ANA})
    p = people(c)[ANA]
    assert (p["first"], p["last"]) == ("Ana", "R")


def test_an_interest_is_one_short_line_of_30_characters(c):
    assert portal(c, "POST", "/roster/edit", ANA, {"interest": "  CAD   and  CNC "}).status_code == 200
    assert people(c)[ANA]["interest"] == "CAD and CNC", "spaces tidied"
    assert portal(c, "POST", "/roster/edit", ANA, {"interest": "x" * 30}).status_code == 200
    assert portal(c, "POST", "/roster/edit", ANA, {"interest": "x" * 31}).status_code == 400
    assert people(c)[ANA]["interest"] == "x" * 30, "a refused one changes nothing"
    people(c, BEN)                                                       # Ben's first visit puts him on the list
    assert portal(c, "POST", "/roster/edit", ANA, {"id": BEN, "interest": "mine now"}).status_code == 403, "yours to set; a mentor may too"
    assert portal(c, "POST", "/roster/edit", COACH, {"id": ANA, "interest": "Programming"}).status_code == 200
    assert portal(c, "POST", "/roster/edit", ANA, {"interest": ""}).status_code == 200 and people(c)[ANA]["interest"] == ""
    r = portal(c, "POST", "/roster/add", COACH, {"email": f"Dana@{CLUB}", "first": "Dana", "interest": "Outreach"})
    assert r.status_code == 200 and r.json()["person"]["interest"] == "Outreach"


def test_a_leader_signs_off_only_the_trees_a_mentor_gave_them(c):
    def go(who, people, skills, status="complete"):
        return c.post("/api/skills/progress", json={"people": people, "skills": skills, "status": status},
                      headers={"Cf-Access-Jwt-Assertion": who, "X-Gear-Who": ""})
    trees = {t["key"]: [k["key"] for cat in t["categories"] for k in cat["skills"]]
             for t in c.get("/api/skills/state", headers={"Cf-Access-Jwt-Assertion": ANA}).json()["set"]["trees"]}
    build, prog = trees["build"][0], trees["programming"][0]
    people(c, ANA), people(c, BEN)
    assert go(BEN, [ANA], [build]).status_code == 403, "a student, and not yet a leader"
    assert portal(c, "POST", "/roster/edit", COACH, {"id": BEN, "category": "leader", "role": "Build lead", "signs": ["build"]}).status_code == 200
    assert portal(c, "GET", "/roster/people", COACH).json()["trees"][1] == {"key": "build", "name": "Build"}
    assert people(c, COACH)[BEN]["signs"] == ["build"]
    me = c.get("/api/skills/state", headers={"Cf-Access-Jwt-Assertion": BEN}).json()["me"]
    assert me["mentor"] is False and me["signs"] == ["build"]
    assert go(BEN, [ANA], [build]).json() == {"changed": 1}, "their own tree"
    assert go(BEN, [ANA], [prog]).status_code == 403, "not a tree they were given"
    assert go(BEN, [ANA], [build, prog]).status_code == 403, "all or nothing"
    assert go(BEN, [BEN], [build]).status_code == 403, "never their own skills"
    assert c.put("/api/skills/set", json={"rev": 1, "set": {}}, headers={"Cf-Access-Jwt-Assertion": BEN}).status_code == 403, "trees are a mentor's"
    # only a mentor hands out trees, and only real ones
    assert portal(c, "POST", "/roster/edit", BEN, {"signs": ["programming"]}).status_code == 403
    assert portal(c, "POST", "/roster/edit", COACH, {"id": BEN, "signs": ["nope"]}).status_code == 400
    # no longer a leader: no longer signs
    assert portal(c, "POST", "/roster/edit", COACH, {"id": BEN, "category": "student"}).status_code == 200
    assert go(BEN, [ANA], [build], "").status_code == 403


def test_students_ask_for_a_sign_off_and_signers_answer(c):
    def H(who):
        return {"Cf-Access-Jwt-Assertion": who, "X-Gear-Who": ""}

    def ask(who, skill, on=True, **more):
        return c.post("/api/skills/request", json={"skill": skill, "on": on, **more}, headers=H(who))

    def state(who):
        return c.get("/api/skills/state", headers=H(who)).json()
    trees = {t["key"]: [k["key"] for cat in t["categories"] for k in cat["skills"]] for t in state(ANA)["set"]["trees"]}
    build, prog = trees["build"][0], trees["programming"][0]
    people(c, ANA), people(c, BEN), people(c, "dana@" + CLUB)
    portal(c, "POST", "/roster/edit", COACH, {"id": BEN, "category": "leader", "signs": ["build"]})
    assert ask(ANA, build).json() == {"changed": True} and ask(ANA, build).json() == {"changed": False}, "asking twice is one request"
    assert ask(ANA, "nope").status_code == 400
    assert [r["skill"] for r in state(ANA)["requests"]] == [build]
    seen_by_ben = {p["name"]: p["id"] for p in state(BEN)["people"]}             # a leader's page: aliases, never e-mails
    ana, dn = seen_by_ben["Ana"], seen_by_ben["Dana"]
    assert [r["person"] for r in state(BEN)["requests"]] == [ana], "the build leader sees it"
    assert [r["person"] for r in state(COACH)["requests"]] == [ANA], "a mentor sees everything, by e-mail"
    dana = "dana@" + CLUB
    ask(dana, build), ask(ANA, prog)
    assert {(r["person"], r["skill"]) for r in state(BEN)["requests"]} == {(ana, build), (dn, build)}, "not Ana's programming one"
    assert CLUB not in str(state(BEN)) and CLUB not in str(state(dana)), "no e-mail on a student's page"
    assert [r["skill"] for r in state(dana)["requests"]] == [build], "a student sees only their own"
    assert ask(dana, build, True, person=ANA).status_code == 403, "nobody asks for someone else"
    assert ask(dana, build, False, person=ANA).status_code == 403 and ask(BEN, prog, False, person=ANA).status_code == 403, "dismissing is a signer's, for their tree"
    assert ask(COACH, build).status_code == 400, "mentors do not ask"
    assert c.post("/api/skills/progress", json={"people": [ana], "skills": [build], "status": "complete"}, headers=H(BEN)).json() == {"changed": 1}
    assert all(r["skill"] != build or r["person"] != ANA for r in state(COACH)["requests"]), "signing it off answers the request"
    assert ask(ANA, build).status_code == 400, "already signed off"
    assert ask(BEN, build, False, person=dn).json() == {"changed": True}, "'not yet' clears it (the leader names Dana by alias)"
    assert ask(ANA, prog, False).json() == {"changed": True}, "a student takes theirs back"
    assert state(COACH)["requests"] == []


def test_a_student_sees_only_their_own_e_mail(c):
    portal(c, "POST", "/roster/edit", ANA, {"first": "Ana", "last": "Rodriguez", "slack": "ana"})
    people(c, BEN)
    r = portal(c, "GET", "/roster/people", BEN).json()
    ids = {p["name"]: p["id"] for p in r["people"]}
    assert ids["Ben"] == BEN and ids["Ana R"] != ANA and "@" not in ids["Ana R"], "others by alias"
    assert next(p for p in r["people"] if p["name"] == "Ana R")["slack"] == "ana", "Slack names stay: that is how students reach each other"
    assert ANA in {p["id"] for p in portal(c, "GET", "/roster/people", COACH).json()["people"]}, "a mentor sees e-mails"


def test_old_phone_numbers_and_e_mail_names_are_cleared_on_start(tmp_path):
    import sqlite3
    s = Settings(data_dir=tmp_path / "d", seed_catalog=False, cf_team_domain="t", cf_aud="a", admin_emails=COACH, roster_key=KEY)
    create_app(s, verifier=lambda t: t)
    db = sqlite3.connect(tmp_path / "d" / "skills.db")
    db.execute("INSERT INTO people (id, name, phone, added) VALUES (?, 'maria.lopez', '(818) 555-0199', 0)", (f"maria.lopez@{CLUB}",))
    db.commit(); db.close()
    c = TestClient(create_app(s, verifier=lambda t: t))
    db = sqlite3.connect(tmp_path / "d" / "skills.db")
    assert db.execute("SELECT name, phone FROM people WHERE id=?", (f"maria.lopez@{CLUB}",)).fetchone() == ("Maria L", "")
    assert people(c)[f"maria.lopez@{CLUB}"]["first"] == "Maria L", "a stand-in, not the e-mail"

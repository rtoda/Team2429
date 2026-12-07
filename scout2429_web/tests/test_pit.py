"""Pit scouting: the visit list, the data-driven questions, pit vs field, photos, and what flows into the strategy."""
import base64

from conftest import ADMIN, EVENT
from scout_web import pitplan, strategy
from scout_web.app import clean, clean_checks
from scout_web import scoring


def prof(team=1, pit=None, official=None, scout=None, trend=None):
    return {"team": team, "name": "", "pit": pit, "official": official, "scout": scout or {"n": 0}, "trend_rel": trend}


def test_page_assets_are_versioned_and_not_cached(client):
    r = client.get("/")
    assert r.headers["cache-control"] == "no-cache" and '/static/app.js?v=' in r.text and '/static/app.css?v=' in r.text
    assert client.get("/static/app.js?v=x").headers["cache-control"] == "no-cache"


def test_multi_answers_are_cleaned():
    assert clean(scoring.PIT_FIELDS, {"roles": [2, 0, 0, 7, True], "autos": [], "status": 1}) == {"roles": [0, 2], "status": 1}
    assert clean_checks({"broke": 0, "broke_note": " motor ", "x;drop": 1, "autos_now": [2, 0], "bad": 99}) == \
        {"broke": 0, "broke_note": "motor", "autos_now": [0, 2]}


def test_questions_come_from_the_teams_own_data():
    off = {"fields": {"endGameTower": ["Level1"] * 5, "autoTower": ["None"] * 5}}
    p = prof(pit={"climb_max": 3, "auto_climb": True}, official=off,
             scout={"n": 4, "breakdown_rate": 0.25, "broken_in": [{"match": "2026x_qm7", "scouter": "a"}]}, trend=14)
    qs = {q["id"]: q for q in pitplan.questions(p, partner_soon=True, candidate=True, auto_works=(1, 6))}
    assert set(qs) == {"climb_claim", "auto_climb_claim", "broke", "auto_best", "rising", "playoff_defend", "playoff_feed", "autos_now"}
    assert "L3" in qs["climb_claim"]["q"] and "best L1 in 5" in qs["climb_claim"]["why"]
    assert "qm7" in qs["broke"]["q"]
    calm = pitplan.questions(prof(pit={"climb_max": 1, "autos": [0]}, official=off), False, False, (5, 6))
    assert calm == []                                                      # nothing to ask beyond the standard form


def test_pit_vs_field_flags():
    off = {"fields": {"endGameTower": ["Level1", "None", "Level1", "Level1"]}}
    v = pitplan.validate(prof(pit={"climb_max": 3, "roles": [0, 1], "status": 2, "checks": {"broke": 1}}, official=off))
    flags = [x["flag"] for x in v if x["flag"]]
    assert "claims L3, not seen" in flags and "won't defend" in flags and flags.count("still broken") == 1
    ok = pitplan.validate(prof(pit={"climb_max": 1, "checks": {"broke": 0}}, official=off))
    assert [x["level"] for x in ok] == ["good", "good"]


def test_lanes_from_pit_put_the_best_first():
    assert pitplan.lanes_from_pit({"autos": [0, 1, 2], "auto_best": 2}) == ["right", "left", "centre"]
    assert pitplan.lanes_from_pit({"autos": [1], "checks": {"auto_best": 0}}) == ["left", "centre"]   # the newer answer wins
    assert pitplan.lanes_from_pit({"autos": [1], "checks": {"auto_best": 3}}) == ["centre"]            # "not sure"


def test_strategy_respects_what_partners_said():
    def bot(team, tele, pit, defense=None):
        return {"team": team, "name": "", "epa": tele, "tele": tele, "auto": 5.0, "auto_fuel": 5.0, "tower": 0.0, "endgame_fuel": 0.0,
                "roles": {"feed": None, "defense": defense, "offense": None}, "impact": None, "flags": [], "notes": [], "pit": pit,
                "pit_check": [], "photo": False}
    ours = [bot(1, 80, {}), bot(2, 70, {}), bot(3, 10, {"roles": [0, 1]}, defense=95)]   # 3 would be the best defender, but said no
    assert strategy.unwilling(ours, "SSD") == ["3 told our pit scouts it doesn't defend"]
    assert strategy.unwilling(ours, "SSS") == []


def test_visit_list_orders_partners_and_marks_busy(client):
    d = client.get(f"/api/event/{EVENT}/pitplan").json()
    teams = d["teams"]
    assert len(teams) == 23 and d["visited"] == 0 and all(not t["done"] for t in teams)
    first = teams[0]
    assert any(r.startswith("our partner") for r in first["reasons"]) or first["busy"]
    assert all(any("pick list" in r for r in t["reasons"]) for t in teams if t["team"] in (1023, 1022))
    assert [f["key"] for f in d["fields"]][:2] == ["roles", "autos"]


def test_pit_save_merges_question_answers_and_flows_to_flags(client):
    body = {"event": EVENT, "team": 1023, "scouter": "kid", "data": {"climb_max": 3, "roles": [0], "checks": {"playoff_defend": 2}}}
    assert client.post("/api/pit", json=body).json() == {"ok": True}
    client.post("/api/pit", json={**body, "data": {"climb_max": 3, "roles": [0], "checks": {"playoff_feed": 0}}})
    p = client.get(f"/api/event/{EVENT}/team/1023").json()["profile"]
    assert p["pit"]["checks"] == {"playoff_defend": 2, "playoff_feed": 0}
    assert "won't defend" in p["flags"]
    plan = {t["team"]: t for t in client.get(f"/api/event/{EVENT}/pitplan").json()["teams"]}
    assert plan[1023]["visited"] and "playoff_defend" in [q["id"] for q in plan[1023]["questions"]]


def test_claims_and_photos(client):
    client.post("/api/pit/claim", json={"event": EVENT, "team": 1005, "scouter": "Kai"})
    t = {x["team"]: x for x in client.get(f"/api/event/{EVENT}/pitplan").json()["teams"]}
    assert t[1005]["claimed_by"] == "Kai"
    client.post("/api/pit/claim", json={"event": EVENT, "team": 1005, "scouter": ""})
    t = {x["team"]: x for x in client.get(f"/api/event/{EVENT}/pitplan").json()["teams"]}
    assert t[1005]["claimed_by"] is None
    jpeg = b"\xff\xd8\xff\xe0" + b"0" * 100
    assert client.post("/api/photo", json={"event": EVENT, "team": 1005, "jpeg": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}).json()["ok"]
    assert client.post("/api/photo", json={"event": EVENT, "team": 1005, "jpeg": base64.b64encode(b"GIF89a").decode()}).status_code == 400
    r = client.get(f"/api/event/{EVENT}/photo/1005")
    assert r.status_code == 200 and r.content == jpeg
    assert client.get(f"/api/event/{EVENT}/photo/1005", headers={"X-Scout-Code": ""}).status_code == 403    # photos need the code too
    assert client.get(f"/api/event/{EVENT}/team/1005").json()["profile"]["photo"] is True
    assert client.get(f"/api/event/{EVENT}/photo/1006").status_code == 404
    assert ADMIN  # (admin not needed for any of this: pit scouts only have the scout code)

"""The match plan: role optimizer, auto history, lanes, endgame advice."""
from conftest import EVENT, make_event
from scout_web import scoring, strategy
import zones


def bot(team, tele, feed=None, defense=None, offense=None, auto=10.0, tower=0.0, endgame_fuel=0.0, impact=None):
    return {"team": team, "name": "", "epa": tele + auto + tower, "tele": tele, "auto": auto, "auto_fuel": auto, "tower": tower,
            "endgame_fuel": endgame_fuel, "roles": {"feed": feed, "defense": defense, "offense": offense}, "impact": impact,
            "flags": [], "notes": []}


def test_everyone_shooting_is_the_sum_of_epas():
    ours = [bot(1, 50), bot(2, 40), bot(3, 30)]
    theirs = [bot(4, 60), bot(5, 30), bot(6, 20)]
    p = strategy.score_plan(ours, theirs, "SSS")
    assert p["us"] == 120 + 30 and p["them"] == 110 + 30 and p["margin"] == 10 and p["why"] == []


def test_a_weak_scorer_who_defends_well_should_defend_the_star():
    ours = [bot(1, 80), bot(2, 70), bot(3, 10, defense=95, impact=30)]
    theirs = [bot(4, 120), bot(5, 30), bot(6, 20)]
    sss, ssd = strategy.score_plan(ours, theirs, "SSS"), strategy.score_plan(ours, theirs, "SSD")
    assert ssd["margin"] > sss["margin"]
    assert any("defending 4" in w for w in ssd["why"])                    # the star, not the weakest


def test_a_strong_scorer_should_not_defend():
    ours = [bot(1, 100, defense=60), bot(2, 40), bot(3, 30)]
    theirs = [bot(4, 50), bot(5, 30), bot(6, 20)]
    assert strategy.score_plan(ours, theirs, "DSS")["margin"] < strategy.score_plan(ours, theirs, "SSS")["margin"]


def test_feeding_pays_only_with_good_feeders_and_strong_shooters():
    theirs = [bot(4, 50), bot(5, 30), bot(6, 20)]
    good = [bot(1, 100), bot(2, 90), bot(3, 15, feed=95)]
    assert strategy.score_plan(good, theirs, "SSF")["margin"] > strategy.score_plan(good, theirs, "SSS")["margin"]
    bad = [bot(1, 30), bot(2, 30), bot(3, 40, feed=20)]
    assert strategy.score_plan(bad, theirs, "SSF")["margin"] < strategy.score_plan(bad, theirs, "SSS")["margin"]


def test_an_opposing_defender_is_expected_on_our_top_shooter():
    ours = [bot(1, 80), bot(2, 40), bot(3, 30)]
    theirs = [bot(4, 60), bot(5, 30), bot(6, 10, defense=90, offense=10)]
    p = strategy.score_plan(ours, theirs, "SSS")
    assert any("defend 1" in w for w in p["why"]) and p["us"] < 150 + 30


def test_auto_history_subtracts_partners_expected_auto():
    m = {"key": "x_qm1", "status": "Completed", "match_number": 1,
         "alliances": {"red": {"team_keys": [1, 2, 3]}, "blue": {"team_keys": [4, 5, 6]}},
         "pre_epas": {str(t): {"auto_epa": 5.0} for t in range(1, 7)}, "result": {"red_auto_points": 30, "blue_auto_points": 9}}
    assert strategy.auto_history(1, [m]) == [{"match": "x_qm1", "pts": 20.0, "number": 1}]
    assert strategy.auto_history(4, [m])[0]["pts"] == -1.0


def test_lane_conflicts_are_resolved_by_auto_points():
    ms = []
    for n in range(1, 5):
        ms.append({"key": f"e_qm{n}", "status": "Completed", "match_number": n,
                   "alliances": {"red": {"team_keys": [1, 7, 8]}, "blue": {"team_keys": [2, 9, 10]}},
                   "pre_epas": {str(t): {"auto_epa": 4.0} for t in (1, 2, 7, 8, 9, 10)},
                   "result": {"red_auto_points": 28, "blue_auto_points": 14}})
    # both robots usually start left; robot 2 has also run a right-side auto
    video = [{"team": 1, "match_key": f"e_qm{n}", "data": {"auto_lane": 0}} for n in range(1, 5)]
    video += [{"team": 2, "match_key": "e_qm1", "data": {"auto_lane": 0}}, {"team": 2, "match_key": "e_qm2", "data": {"auto_lane": 0}},
              {"team": 2, "match_key": "e_qm3", "data": {"auto_lane": 2}}]
    plan = strategy.auto_plan([bot(1, 50, auto=20), bot(2, 50, auto=6)], ms, video, {})
    r = {x["team"]: x for x in plan["robots"]}
    assert r[1]["plan_lane"] == "left" and r[2]["plan_lane"] == "right"
    assert plan["video"] and any("both start left" in n for n in plan["notes"])


def test_endgame_advice_from_the_official_record():
    truth = {(f"m{i}", 1): {"climb": 3 if i < 7 else 0} for i in range(9)}
    truth.update({(f"m{i}", 2): {"climb": 2 if i < 3 else 0} for i in range(9)})
    eg = {e["team"]: e for e in strategy.endgame_plan([bot(1, 50, tower=25), bot(2, 50, tower=4, endgame_fuel=20)], truth)}
    assert eg[1]["best"] == 3 and "L3" in eg[1]["advice"] and "7 of 9" in eg[1]["advice"]
    assert eg[2]["best"] is None and "gamble" in eg[2]["advice"] and "keep scoring" in eg[2]["advice"]
    none = strategy.endgame_plan([bot(3, 50, tower=0.1, endgame_fuel=17)], {})[0]
    assert none["advice"] == "doesn't climb: keep scoring to the end (endgame fuel 17)"


def test_auto_lane_from_tracks():
    assert zones.lane(7.5, "blue") == 0 and zones.lane(0.5, "blue") == 2          # blue drivers look toward +x: high y is their left
    assert zones.lane(0.5, "red") == 0 and zones.lane(4.0, "red") == 1
    m = zones.auto_metrics([(0.2, 1.0, 7.5), (5.0, 8.0, 7.0), (10.0, 8.5, 6.5), (19.0, 2.0, 7.5)], "blue")
    assert m["auto_lane"] == 0 and m["auto_neutral"] == 0.5


def test_strategy_endpoint_on_the_synthetic_event(client):
    d = client.get(f"/api/event/{EVENT}/strategy").json()
    assert d["status"] != "Completed" and d["ours"] in ("red", "blue")             # our next match by default
    assert len(d["plans"]) == 19 and d["best"]["roles"] == d["ranked"][0]          # 27 splits minus the 8 where nobody shoots
    assert all(d["plans"][k]["margin"] <= d["best"]["margin"] for k in d["plans"])
    assert len(d["talk"]) == 3 and len(d["auto"]["robots"]) == 3 and len(d["endgame"]) == 3
    played = next(c for c in d["choices"] if c["played"])
    assert client.get(f"/api/event/{EVENT}/strategy?match={played['key']}").json()["result"]
    assert client.get(f"/api/event/{EVENT}/strategy?team=999").status_code == 404


def test_scoring_profiles_still_build_for_the_plan():
    te, ms = make_event()
    prof = scoring.build_profiles(te, ms, {}, [], [], [])
    assert all("roles" in strategy.robot(p) for p in prof.values())

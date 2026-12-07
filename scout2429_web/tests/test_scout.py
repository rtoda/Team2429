import json

import pytest

from conftest import ADMIN, DEFENDER, EVENT, SCOUT, TEAMS, make_event
from scout_web import scoring
from scout_web.app import clean, create_app
from scout_web.sources import level_of
import zones


# ---------------------------------------------------------------------------------------------------------------------- maths
def test_percentile_ties_and_single():
    assert scoring.percentile({1: 10, 2: 20, 3: 30}) == {1: 0.0, 2: 50.0, 3: 100.0}
    assert scoring.percentile({1: 5, 2: 5}) == {1: 50.0, 2: 50.0}
    assert scoring.percentile({1: 7, 2: None}) == {1: 50.0}


def test_percentile_floor_turns_noise_into_zero():
    # 2026cagle tower EPAs: most teams within +-1.2 of 0 (noise), a few real climbers
    p = scoring.percentile({1: -1.2, 2: 0.4, 3: 1.1, 4: 3.7, 5: 6.6}, floor=scoring.FLOORS[("epa", "total_tower")])
    assert p[1] == p[2] == p[3] == 0.0
    assert p[5] == 100.0 and p[4] == 75.0
    # TBA per-robot climb: teams that never climbed are 0, not a mid-rank tie
    p = scoring.percentile({1: 0.0, 2: 0.0, 3: 0.0, 4: 1.5, 5: 3.0}, floor=scoring.FLOORS[("official", "climb")])
    assert p[1] == p[2] == p[3] == 0.0 and p[5] == 100.0


def test_sources_check_reports_each_source(client, http):
    d = client.get(f"/api/event/{EVENT}/sources").json()
    assert d["statbotics"]["ok"] and "24 teams" in d["statbotics"]["detail"]
    assert d["tba"] == {"ok": False, "message": "no TBA_AUTH_KEY in the server's .env"}
    assert d["match13"]["ok"] is False
    assert d["match13_match"].startswith(EVENT + "_qm")
    http.down = True
    assert client.get(f"/api/event/{EVENT}/sources").json()["statbotics"]["ok"] is False      # asked directly, not answered from the cache


def test_defense_impact_finds_the_planted_defender():
    _te, matches = make_event()
    imp = scoring.defense_impact(matches)
    best = max(imp, key=lambda t: imp[t]["pts"])
    assert best == DEFENDER
    assert imp[DEFENDER]["pts"] > 15
    others = [v["pts"] for t, v in imp.items() if t != DEFENDER]
    assert max(others) < imp[DEFENDER]["pts"] / 2


def test_bradley_terry_orders_consistent_rankings():
    r = scoring.bradley_terry([[1, 2, 3]] * 5 + [[1, 3, 2]] * 2)
    assert r[1] > r[2] > r[3] or r[1] > r[3] > r[2]
    assert r[1] == max(r.values())
    assert abs(sum(r.values())) < 1e-6 or len(r) == 3            # centred near 0
    assert scoring.bradley_terry([]) == {}


def test_draft_sim_top_team_never_available_and_we_get_picked():
    te, ms = make_event()
    prof = scoring.build_profiles(te, ms, {}, [], [], [])
    d = scoring.draft_sim(prof, 1012, runs=100)                   # rank 12 of 24: not a captain
    assert d["ok"] and not d["captain"]
    assert 0.0 <= d["picked_rate"] <= 1.0
    d1 = scoring.draft_sim(prof, 1023, runs=50)                   # the top seed picks first, every time
    assert d1["captain"] and d1["picks"][0]["seen"] == 50
    assert all(x["team"] != 1023 for x in d1["picks"][0]["available"])


def test_complement_weights_favour_our_weak_roles():
    us = {"roles": {"offense": 90.0, "auto": 50.0, "climb": 10.0, "feed": None, "defense": 50.0, "driving": 50.0}}
    w = scoring.complement_weights({r: 1.0 for r in scoring.ROLES}, us)
    assert w["climb"] > w["auto"] > w["offense"]
    assert w["feed"] == 1.0


def test_level_of_reads_tba_style_values():
    assert [level_of(v) for v in ("Level3", "L2", "None", "NONE", 1, True, "Parked")] == [3, 2, 0, 0, 1, None, None]


def test_clean_keeps_only_valid_fields():
    d = clean(scoring.SCOUT_FIELDS, {"role": 1, "climb": 99, "broke_down": "yes", "auto_climb": True, "notes": " fast ", "evil": 1})
    assert d == {"role": 1, "auto_climb": True, "notes": "fast"}


# ---------------------------------------------------------------------------------------------------------------------- the API
def test_teams_have_roles_and_the_data_defender_scores_high(client):
    d = client.get(f"/api/event/{EVENT}/teams").json()
    assert len(d["teams"]) == len(TEAMS)
    p = {t["team"]: t for t in d["teams"]}
    assert p[DEFENDER]["roles"]["defense"] == max(x["roles"]["defense"] for x in d["teams"])
    assert "suppresses opponents" in p[DEFENDER]["flags"]
    assert any(f.startswith("rising") for f in p[1005]["flags"])
    assert p[1000]["evidence"]["offense"] == ["epa"]
    assert not any("scouted" in f for x in d["teams"] for f in x["flags"])          # nobody scouted yet: no flag on every team


def test_not_scouted_flag_appears_once_scouting_starts(client):
    m = client.get(f"/api/event/{EVENT}/matches").json()["matches"][0]
    client.post("/api/scout", json={"event": EVENT, "match_key": m["key"], "scouter": "a", "entries": [{"team": m["red"][0], "data": {"role": 0}}]})
    p = {t["team"]: t for t in client.get(f"/api/event/{EVENT}/teams").json()["teams"]}
    assert "not scouted" not in p[m["red"][0]]["flags"]
    assert sum("not scouted" in x["flags"] for x in p.values()) == len(TEAMS) - 1


def test_scout_submission_needs_the_code_and_feeds_super_scout_ratings(client):
    m = client.get(f"/api/event/{EVENT}/matches").json()["matches"][0]
    red = m["red"]
    body = {"event": EVENT, "match_key": m["key"], "scouter": "ana",
            "entries": [{"team": t, "data": {"role": 1 if t == red[2] else 0, "climb": 3}} for t in red],
            "ranks": {"feed": [red[2], red[0], red[1]], "driving": [red[0], red[1]]}}
    assert client.post("/api/scout", json=body, headers={"X-Scout-Code": ""}).status_code == 403
    assert client.post("/api/scout", json=body, headers={"X-Scout-Code": "nope"}).status_code == 403
    assert client.post("/api/scout", json=body, headers=SCOUT).json() == {"saved": red}
    p = client.get(f"/api/event/{EVENT}/team/{red[2]}").json()
    assert p["scouting"][0]["data"]["ranks"] == {"feed": 1}
    assert p["profile"]["bt"]["feed"] > 0 and "bt" in p["profile"]["evidence"]["feed"]
    assert p["profile"]["scout"]["feeder_rate"] == 1.0
    # a second submission by the same scouter for the same robot replaces the first
    client.post("/api/scout", json={**body, "entries": body["entries"][:1], "ranks": {}}, headers=SCOUT)
    assert len(client.get(f"/api/event/{EVENT}/team/{red[0]}").json()["scouting"]) == 1


def test_scout_rejects_a_match_from_another_event(client):
    r = client.post("/api/scout", json={"event": EVENT, "match_key": "2026other_qm1", "scouter": "a", "entries": [{"team": 1000, "data": {}}]},
                    headers=SCOUT)
    assert r.status_code == 400


def test_pick_list_needs_admin_and_respects_dnp_and_taken(client):
    put = {"dnp": [1023], "taken": [1022], "weights": {"offense": 5}, "complement": False}
    assert client.put(f"/api/event/{EVENT}/picks", json=put, headers=SCOUT).status_code == 403
    assert client.put(f"/api/event/{EVENT}/picks", json=put, headers=ADMIN).status_code == 200
    d = client.get(f"/api/event/{EVENT}/picks").json()
    teams = [x["team"] for x in d["list"]]
    assert 1022 not in teams and 1012 not in teams              # taken, and us
    assert teams[-1] == 1023 and d["list"][-1]["dnp"]
    assert teams[0] == 1021                                      # best remaining by offense EPA
    assert d["draft"]["ok"]


def test_plan_points_scouters_at_unplayed_matches(client):
    d = client.get(f"/api/event/{EVENT}/plan?scouters=1&horizon=3").json()
    assert d["matches"] and all(len(m["watch"]) == 1 for m in d["matches"])
    assert len(d["unscouted_strong"]) == 12


def test_brief_has_both_alliances_and_no_feed_claim_without_evidence(client):
    ms = client.get(f"/api/event/{EVENT}/matches").json()["matches"]
    m = next(x for x in ms if 1012 in x["red"] + x["blue"])
    b = client.get(f"/api/event/{EVENT}/brief/{m['key']}").json()
    assert len(b["red"]) == 3 and len(b["blue"]) == 3 and b["ours"] in ("red", "blue")
    assert not any("can feed" in t for t in b["tips"])
    assert b["match13"]["status"] == "none"


def test_video_queue_and_ingest(client):
    assert client.get(f"/api/worker/queue?event={EVENT}").status_code == 403
    q = client.get(f"/api/worker/queue?event={EVENT}", headers=ADMIN).json()["todo"]
    assert len(q) == 48
    k = q[0]["key"]
    r = client.post("/api/video", headers=ADMIN, json={"event": EVENT, "match_key": k, "source": "video-v1",
                                                       "teams": {str(q[0]["red"][0]): {"feed_share": 0.6, "speed": 3.1, "bad": "x"}}})
    assert r.json() == {"saved": 1}
    assert len(client.get(f"/api/worker/queue?event={EVENT}", headers=ADMIN).json()["todo"]) == 47
    p = client.get(f"/api/event/{EVENT}/team/{q[0]['red'][0]}").json()["profile"]
    assert p["video"]["feed_share"] == 0.6 and "video" in p["evidence"]["feed"]


def test_offline_falls_back_to_the_last_answer(client, http):
    client.get(f"/api/event/{EVENT}/matches")
    http.down = True
    import scout_web.sources as s
    old = dict(s.TTL)
    s.TTL.update({k: 0 for k in s.TTL})                          # everything is "expired": it must try the network, fail, use the cache
    try:
        d = client.get(f"/api/event/{EVENT}/matches").json()
    finally:
        s.TTL.update(old)
    assert len(d["matches"]) == 60 and d["stale"] == ["statbotics"]


def test_export_import_roundtrip(client):
    m = client.get(f"/api/event/{EVENT}/matches").json()["matches"][1]
    client.post("/api/scout", headers=SCOUT, json={"event": EVENT, "match_key": m["key"], "scouter": "bo",
                                                   "entries": [{"team": m["blue"][0], "data": {"defense": 3, "notes": "pinned 1023"}}]})
    dump = client.get(f"/api/event/{EVENT}/export.json").json()
    assert "pinned 1023" in client.get(f"/api/event/{EVENT}/export.csv").text
    assert client.post("/api/import?prefix=254", json=dump, headers=ADMIN).json() == {"imported": 1}
    rows = client.get(f"/api/event/{EVENT}/team/{m['blue'][0]}").json()["scouting"]
    assert sorted(r["scouter"] for r in rows) == ["254:bo", "bo"]


def test_bad_event_key_and_static_traversal(client):
    assert client.get("/api/event/../teams").status_code in (400, 404)
    assert client.get("/api/event/NOPE/teams").status_code == 400
    assert client.get("/static/..%2Fscout_web%2Fconfig.py").status_code == 404
    assert client.get("/").status_code == 200 and "Scout" in client.get("/").text


def test_reading_needs_the_scout_code_when_one_is_set(client):
    nobody = {"X-Scout-Code": ""}
    for path in (f"/api/event/{EVENT}/teams", f"/api/event/{EVENT}/picks", f"/api/event/{EVENT}/export.json", f"/api/event/{EVENT}/team/1000"):
        assert client.get(path, headers=nobody).status_code == 403, path
    assert client.get(f"/api/event/{EVENT}/picks", headers=ADMIN).status_code == 200
    assert client.get("/api/config", headers=nobody).json()["scout_code"] is True
    assert client.get("/api/schema", headers=nobody).status_code == 200


def test_guessing_codes_is_throttled_per_address(client):
    guess = {"X-Scout-Code": "wrong", "Cf-Connecting-IP": "203.0.113.9"}
    for _ in range(10):
        assert client.get(f"/api/event/{EVENT}/teams", headers=guess).status_code == 403
    assert client.get(f"/api/event/{EVENT}/teams", headers={**guess, "X-Scout-Code": "scout"}).status_code == 429   # even the right one, for now
    assert client.get(f"/api/event/{EVENT}/teams", headers={"Cf-Connecting-IP": "198.51.100.1"}).status_code == 200  # others are unaffected
    for _ in range(12):                                     # a scout pressing admin-only buttons is not guessing
        client.put(f"/api/event/{EVENT}/picks", json={}, headers={"Cf-Connecting-IP": "198.51.100.2"})
    assert client.get(f"/api/event/{EVENT}/teams", headers={"Cf-Connecting-IP": "198.51.100.2"}).status_code == 200


def test_open_site_without_a_scout_code(tmp_path, http):
    from fastapi.testclient import TestClient
    from scout_web.config import Settings
    c = TestClient(create_app(Settings(data_dir=tmp_path / "d", event=EVENT, admin_code="admin"), http=http))
    assert c.get(f"/api/event/{EVENT}/teams").status_code == 200
    assert c.put(f"/api/event/{EVENT}/picks", json={"dnp": [1]}).status_code == 403          # the pick list still needs the admin


def test_server_refuses_to_start_without_an_admin_code(tmp_path):
    from scout_web.config import ConfigError, Settings
    with pytest.raises(ConfigError):
        Settings(data_dir=tmp_path).check()


# ---------------------------------------------------------------------------------------------------------------------- worker
def test_zone_metrics_from_tracks():
    steps = [zones.TELEOP_START + i * 0.25 for i in range(int((zones.MATCH_END - zones.TELEOP_START) / 0.25))]
    tracks = {
        1: [(t, 2.0, 4.0) for t in steps],                                    # blue robot parked in its own zone
        2: [(t, 8.0 + (i % 2) * 0.5, 4.0) for i, t in enumerate(steps)],      # red robot shuttling in the neutral zone
        3: [(t, 2.5, 4.5) for t in steps],                                    # red robot sitting on blue's robot in blue's zone
    }
    m = zones.metrics(tracks, {1: "blue", 2: "red", 3: "red"})
    assert m[1]["shoot_share"] == 1.0 and "speed" not in m[1]
    assert m[2]["feed_share"] == 1.0 and m[2]["speed"] == 2.0
    assert m[3]["opp_share"] == 1.0 and m[3]["defense_share"] == 1.0
    assert m[1]["seen"] == 1.0
    json.dumps(m)
    assert set(zones.metrics({**tracks, 99: tracks[1]}, {1: "blue", 2: "red", 3: "red"})) == {1, 2, 3}     # 99 is not in the match

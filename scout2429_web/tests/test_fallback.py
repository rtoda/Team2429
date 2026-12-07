"""Statbotics unreachable: The Blue Alliance (schedule, results, rankings, videos) and match13 (each robot's expected points) stand in."""
import json

from fastapi.testclient import TestClient

from scout_web.app import create_app
from scout_web.config import Settings

EV = "2027cacha"
TEAMS = [100 + i for i in range(12)]


def tba_match(n, red, blue, rs=-1, bs=-1):
    played = rs >= 0
    return {"key": f"{EV}_qm{n}", "comp_level": "qm", "set_number": 1, "match_number": n,
            "alliances": {"red": {"team_keys": [f"frc{t}" for t in red], "score": rs}, "blue": {"team_keys": [f"frc{t}" for t in blue], "score": bs}},
            "winning_alliance": ("red" if rs > bs else "blue") if played else "", "time": 1_800_000_000 + n * 480,
            "actual_time": 1_800_000_000 + n * 480 if played else None, "predicted_time": None,
            "score_breakdown": {"red": {"foulPoints": 5}, "blue": {"foulPoints": 0}} if played else None,
            "videos": [{"type": "youtube", "key": f"yt{n}"}] if played else []}


MATCHES = [tba_match(1, TEAMS[0:3], TEAMS[3:6], 80, 60), tba_match(2, TEAMS[6:9], TEAMS[9:12], 50, 70),
           tba_match(3, TEAMS[0:3], TEAMS[6:9]), tba_match(4, TEAMS[3:6], TEAMS[9:12])]


class Fake:
    def __init__(self, statbotics_up=False, m13=True):
        self.statbotics_up, self.m13, self.m13_calls = statbotics_up, m13, []

    def __call__(self, url, headers=None):
        if "statbotics" in url:
            if not self.statbotics_up:
                raise OSError("statbotics unreachable")
            return json.dumps([] if "team_events" in url else []).encode()
        if "thebluealliance.com" in url:
            if url.endswith("/matches"):
                return json.dumps(MATCHES).encode()
            if url.endswith("/teams/simple"):
                return json.dumps([{"team_number": t, "nickname": f"Bots {t}"} for t in TEAMS]).encode()
            if url.endswith("/rankings"):
                return json.dumps({"rankings": [{"team_key": f"frc{t}", "rank": i + 1, "matches_played": 1, "sort_orders": [2.0],
                                                 "record": {"wins": 1, "losses": 0, "ties": 0}} for i, t in enumerate(TEAMS)]}).encode()
            if url.endswith("/oprs"):
                return json.dumps({"oprs": {}, "dprs": {}}).encode()
            raise OSError("404")
        if "match13" in url:
            key = url.rsplit("/", 1)[1]
            self.m13_calls.append(key)
            if not self.m13:
                raise OSError("match13 down")
            m = next(x for x in MATCHES if x["key"] == key)
            ts = [int(t[3:]) for c in ("red", "blue") for t in m["alliances"][c]["team_keys"]]
            return json.dumps({"pred": {"redScore": 90, "blueScore": 70, "winProb": 0.7},
                               "teams": {str(t): {"xpPre": float(t - 90), "xAutoPre": 5.0, "xTelePre": 10.0, "xEndPre": 2.0} for t in ts}}).encode()
        raise OSError("404")


def app_with(tmp_path, fake, **kw):
    s = Settings(data_dir=tmp_path / "d", team=100, event=EV, scout_code="scout", admin_code="admin", tba_auth_key="k", **kw)
    return TestClient(create_app(s, http=fake), headers={"X-Scout-Code": "scout"})


def test_tba_and_match13_stand_in_when_statbotics_is_unreachable(tmp_path):
    fake = Fake()
    c = app_with(tmp_path, fake, match13_api_key="m13")
    r = c.get(f"/api/event/{EV}/teams")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["substitute"] is True, "the page is told it is not Statbotics"
    teams = {p["team"]: p for p in d["teams"]}
    assert set(teams) == set(TEAMS) and teams[100]["name"] == "Bots 100"
    assert teams[105]["epa"] == 15.0, "each team's strength is match13's expected points"
    assert teams[100]["rank"] == 1 and teams[100]["record"] == "1-0-0" and teams[100]["rps"] == 2
    assert set(fake.m13_calls) == {f"{EV}_qm3", f"{EV}_qm4"}, "each team's next match, and only as many questions as cover everyone"

    ms = c.get(f"/api/event/{EV}/matches").json()
    assert ms["substitute"] is True
    q1 = next(m for m in ms["matches"] if m["key"] == f"{EV}_qm1")
    assert (q1["status"], q1["red_score"], q1["blue_score"], q1["video"], q1["name"]) == ("Completed", 80, 60, "yt1", "Qual 1")
    q3 = next(m for m in ms["matches"] if m["key"] == f"{EV}_qm3")
    assert q3["status"] == "Upcoming" and q3["red_win"] == 0.7 and q3["red_pred"] == 90


def test_without_match13_the_schedule_still_comes(tmp_path):
    c = app_with(tmp_path, Fake())
    d = c.get(f"/api/event/{EV}/teams").json()
    assert d["substitute"] is True and len(d["teams"]) == len(TEAMS)
    assert all(p["epa"] is None for p in d["teams"]), "no strengths without match13, but the teams and rankings are there"


def test_match13_down_is_asked_once_not_for_every_team(tmp_path):
    fake = Fake(m13=False)
    c = app_with(tmp_path, fake, match13_api_key="m13")
    assert c.get(f"/api/event/{EV}/teams").status_code == 200
    assert len(fake.m13_calls) == 1


def test_statbotics_up_is_used_as_before(tmp_path, http):
    s = Settings(data_dir=tmp_path / "d", team=1012, event="2026test", scout_code="scout", admin_code="admin", tba_auth_key="k")
    c = TestClient(create_app(s, http=http), headers={"X-Scout-Code": "scout"})
    assert c.get("/api/event/2026test/teams").json()["substitute"] is False


def test_nothing_anywhere_says_so(tmp_path):
    s = Settings(data_dir=tmp_path / "d", team=100, event=EV, scout_code="scout", admin_code="admin")       # no TBA key
    c = TestClient(create_app(s, http=Fake()), headers={"X-Scout-Code": "scout"})
    r = c.get(f"/api/event/{EV}/teams")
    assert r.status_code == 502 and "TBA_AUTH_KEY" in r.json()["detail"]

"""Before an event: last season's EPA stands in until MORE than half the teams have one this season."""
import json
import urllib.error

from fastapi.testclient import TestClient

from scout_web.app import create_app
from scout_web.config import Settings

EV = "2027cacha"
TEAMS = [200 + i for i in range(10)]


class Fake:
    def __init__(self, have=0, rookie=209):
        self.have, self.rookie, self.year_calls = have, rookie, 0      # how many teams already have a 2027 EPA

    def __call__(self, url, headers=None):
        if "/team_events?" in url:
            return json.dumps([{"team": t, "team_name": f"T{t}",
                                "epa": {"total_points": 30.0 + i if i < self.have else None,
                                        "breakdown": {"auto_points": 10.0, "teleop_points": 20.0 + i} if i < self.have else {}},
                                "record": {"qual": {}}} for i, t in enumerate(TEAMS)]).encode()
        if "/matches?" in url:
            return b"[]"
        if "/team_year/" in url:
            self.year_calls += 1
            team, year = url.rsplit("/", 2)[1:]
            assert year == "2026", "the season before the event's"
            if int(team) == self.rookie:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            t = int(team)
            return json.dumps({"team": t, "year": 2026, "epa": {"total_points": {"mean": t - 150.0, "sd": 5},
                               "breakdown": {"total_points": t - 150.0, "auto_points": (t - 150) / 4, "teleop_points": (t - 150) / 2,
                                             "endgame_points": 3.0, "total_fuel": 99.0}}}).encode()
        if "/event/" in url:
            return json.dumps({"name": "Chezy Champs", "status_str": "Upcoming"}).encode()
        raise OSError("404")


def client(tmp_path, fake):
    s = Settings(data_dir=tmp_path / "d", team=200, event=EV, scout_code="scout", admin_code="admin")
    return TestClient(create_app(s, http=fake), headers={"X-Scout-Code": "scout"})


def test_no_epa_yet_shows_last_seasons(tmp_path):
    fake = Fake(have=0)
    d = client(tmp_path, fake).get(f"/api/event/{EV}/teams").json()
    assert d["strength"]["source"] == "prior" and d["strength"]["year"] == 2026 and (d["strength"]["have"], d["strength"]["of"]) == (0, 10)
    teams = {p["team"]: p for p in d["teams"]}
    assert teams[201]["epa"] == 51.0 and teams[201]["breakdown"]["teleop_points"] == 25.5
    assert "total_fuel" not in teams[201]["breakdown"], "last season's game pieces mean nothing this season"
    assert teams[209]["epa"] is None, "a rookie has no last season"
    assert fake.year_calls == 10
    client(tmp_path, fake).get(f"/api/event/{EV}/teams")
    assert fake.year_calls == 10, "a finished season is asked once and kept"


def test_half_is_not_enough_more_than_half_is(tmp_path):
    assert client(tmp_path / "a", Fake(have=5)).get(f"/api/event/{EV}/teams").json()["strength"]["source"] == "prior", "5 of 10 is not more than half"
    d = client(tmp_path / "b", Fake(have=6)).get(f"/api/event/{EV}/teams").json()
    assert d["strength"]["source"] == "current"
    teams = {p["team"]: p for p in d["teams"]}
    assert teams[200]["epa"] == 30.0 and teams[208]["epa"] is None, "this season's numbers, as they are"


def test_statbotics_has_no_last_season_either(tmp_path):
    class Down(Fake):
        def __call__(self, url, headers=None):
            if "/team_year/" in url:
                raise OSError("down")
            return super().__call__(url, headers)
    d = client(tmp_path, Down()).get(f"/api/event/{EV}/teams").json()
    assert d["strength"]["source"] == "current" and all(p["epa"] is None for p in d["teams"])


class StatboticsDown(Fake):
    """Statbotics answers 503 to everything; The Blue Alliance has the 2026 season (two events, one shared)."""
    def __init__(self):
        super().__init__()
        self.statbotics_calls = 0

    def __call__(self, url, headers=None):
        if "statbotics" in url:
            self.statbotics_calls += 1
            raise urllib.error.HTTPError(url, 503, "Service Unavailable", {}, None)
        if "thebluealliance.com" in url:
            if "/events/2026/keys" in url:
                t = int(url.split("/team/frc")[1].split("/")[0])
                return json.dumps([] if t == 209 else ["2026caoc", "2026casd"] if t % 2 else ["2026caoc"]).encode()
            if url.endswith("/2026caoc/oprs"):
                return json.dumps({"oprs": {f"frc{t}": t - 170.0 for t in TEAMS}}).encode()
            if url.endswith("/2026casd/oprs"):
                return json.dumps({"oprs": {f"frc{t}": t - 160.0 for t in TEAMS}}).encode()
            if url.endswith("/coprs"):
                return json.dumps({"autoFuelPoints": {f"frc{t}": 1.0 for t in TEAMS}, "totalAutoPoints": {f"frc{t}": 7.5 for t in TEAMS},
                                   "totalTeleopPoints": {f"frc{t}": 20.0 for t in TEAMS}}).encode()
            if url.endswith(f"/event/{EV}/matches") or url.endswith("/rankings"):
                return b"[]" if url.endswith("/matches") else b"{}"
            if url.endswith(f"/event/{EV}/teams/simple"):
                return json.dumps([{"team_number": t, "nickname": f"T{t}"} for t in TEAMS]).encode()
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        raise OSError("404")


def test_statbotics_down_last_season_comes_from_tba_oprs(tmp_path):
    fake = StatboticsDown()
    s = Settings(data_dir=tmp_path / "d", team=200, event=EV, scout_code="scout", admin_code="admin", tba_auth_key="k")
    c = TestClient(create_app(s, http=fake), headers={"X-Scout-Code": "scout"})
    d = c.get(f"/api/event/{EV}/teams").json()
    assert d["substitute"] is True
    st = d["strength"]
    assert (st["source"], st["year"], st["measure"]) == ("prior", 2026, "OPR")
    teams = {p["team"]: p for p in d["teams"]}
    assert teams[201]["epa"] == 41.0, "the best of its events (2026casd: 201 - 160)"
    assert teams[200]["epa"] == 30.0, "one event only"
    assert teams[209]["epa"] is None, "no events that season"
    assert teams[201]["breakdown"]["auto_points"] == 7.5, "the whole-auto field, not a part of it"
    assert teams[201]["breakdown"]["teleop_points"] == 20.0
    n = fake.statbotics_calls
    c.get(f"/api/event/{EV}/teams")
    assert fake.statbotics_calls == n, "Statbotics was down a moment ago: it is not waited on again"

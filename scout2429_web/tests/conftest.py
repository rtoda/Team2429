"""A synthetic 24-team event served by a fake HTTP function, so the tests never touch the network."""
import json
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "worker"))

from scout_web.app import create_app  # noqa: E402
from scout_web.config import Settings  # noqa: E402

EVENT = "2026test"
DEFENDER = 1009                       # opponents score 30 below their EPA against this team
TEAMS = [1000 + i for i in range(24)]


def make_event(seed: int = 1):
    rng = random.Random(seed)
    strength = {t: 20 + 4 * i for i, t in enumerate(TEAMS)}       # 1023 strongest
    matches = []
    for n in range(1, 61):
        six = rng.sample(TEAMS, 6)
        red, blue = six[:3], six[3:]
        done = n <= 48
        pre = {str(t): {"epa": strength[t]} for t in six}

        def score(own, opp):
            return sum(strength[t] for t in own) + rng.gauss(0, 6) - (30 if DEFENDER in opp else 0)
        res = None
        if done:
            r, b = score(red, blue), score(blue, red)
            res = {"red_score": round(r), "blue_score": round(b), "red_no_foul": round(r), "blue_no_foul": round(b),
                   "winner": "red" if r > b else "blue"}
        matches.append({"key": f"{EVENT}_qm{n}", "event": EVENT, "comp_level": "qm", "match_number": n, "match_name": f"Qual {n}",
                        "status": "Completed" if done else "Upcoming", "time": 1_700_000_000 + n * 480, "predicted_time": None,
                        "video": f"vid{n}" if done else None,
                        "alliances": {"red": {"team_keys": red}, "blue": {"team_keys": blue}},
                        "pre_epas": pre, "result": res, "pred": {"red_win_prob": 0.5, "red_score": 100, "blue_score": 100}})
    ranked = sorted(TEAMS, key=lambda t: -strength[t])
    team_events = [{"team": t, "team_name": f"Team {t}",
                    "epa": {"total_points": strength[t], "stats": {"start": strength[t] - (15 if t == 1005 else 0)},
                            "breakdown": {"total_fuel": strength[t] * 0.7, "auto_points": strength[t] * 0.2, "total_tower": (t % 4) * 5.0}},
                    "record": {"qual": {"rank": ranked.index(t) + 1, "wins": 5, "losses": 5, "ties": 0, "rps": 20}}} for t in TEAMS]
    return team_events, matches


class FakeHTTP:
    def __init__(self):
        self.team_events, self.matches = make_event()
        self.down = False
        self.calls = 0

    def tba_matches(self):
        """TBA's answer, shaped like the real 2026 one: per-robot endGameTowerRobotN / autoTowerRobotN.  Team t climbs level t % 4,
        and climbs in auto when t % 5 == 0."""
        out = []
        for m in self.matches:
            if m["status"] != "Completed":
                continue
            bd = {}
            for c in ("red", "blue"):
                ts = m["alliances"][c]["team_keys"]
                bd[c] = {"totalPoints": 100}
                for i, t in enumerate(ts, 1):
                    bd[c][f"endGameTowerRobot{i}"] = f"Level{t % 4}" if t % 4 else "None"
                    bd[c][f"autoTowerRobot{i}"] = "Level1" if t % 5 == 0 else "None"
            out.append({"key": m["key"], "alliances": {c: {"team_keys": [f"frc{t}" for t in m["alliances"][c]["team_keys"]]} for c in ("red", "blue")},
                        "score_breakdown": bd})
        return out

    def __call__(self, url, headers=None):
        self.calls += 1
        if self.down:
            raise OSError("no network")
        if "thebluealliance.com" in url:
            if url.endswith("/matches"):
                return json.dumps(self.tba_matches()).encode()
            if url.endswith("/oprs"):
                return json.dumps({"oprs": {}, "dprs": {}}).encode()
            if url.endswith("/simple"):
                return json.dumps({"name": "Test Event"}).encode()
        if "/team_events?" in url:
            return json.dumps(self.team_events).encode()
        if "/matches?" in url:
            return json.dumps(self.matches).encode()
        if "/event/" in url:
            return json.dumps({"name": "Test Event", "status_str": "Qualifications"}).encode()
        raise OSError("404")


@pytest.fixture
def http():
    return FakeHTTP()


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", team=1012, event=EVENT, scout_code="scout", admin_code="admin")


@pytest.fixture
def client(settings, http):
    from fastapi.testclient import TestClient
    return TestClient(create_app(settings, http=http), headers={"X-Scout-Code": "scout"})    # a team member's phone


@pytest.fixture
def tba_client(tmp_path, http):
    """An app that also has a TBA key (served by the same fake)."""
    from fastapi.testclient import TestClient
    s = Settings(data_dir=tmp_path / "tba", team=1012, event=EVENT, scout_code="scout", admin_code="admin", tba_auth_key="k")
    return TestClient(create_app(s, http=http), headers={"X-Scout-Code": "scout"})


SCOUT = {"X-Scout-Code": "scout"}
ADMIN = {"X-Scout-Code": "admin"}

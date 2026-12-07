"""Pit2429 (/pit): batteries, checklists with archives, and the match monitor (The Blue Alliance and Nexus are faked)."""
import time

import pytest
from fastapi.testclient import TestClient

from conftest import ADMIN, TEAM
from gear_web import pit
from gear_web.app import create_app
from gear_web.config import Settings


def batteries(c):
    return {b["id"]: b for b in c.get("/api/pit/state").json()["batteries"]}


def test_the_page_and_its_seed_lists(client):
    r = client.get("/pit")
    assert r.status_code == 200 and "Pit<b>2429</b>" in r.text and "/static/pit.js?v=" in r.text
    st = client.get("/api/pit/state").json()
    assert [l["name"] for l in st["lists"]] == ["Before queuing", "After the match"], "a new pit starts with two lists to edit"
    assert st["me"] == {"name": "Alex", "admin": False}


def test_batteries_move_and_bump_the_one_before(client):
    assert client.post("/api/pit/batteries", json={"id": "2026-A"}).status_code == 403, "students do not add batteries"
    for b in ("2026-A", "2026-B", "2026-C"):
        assert client.post("/api/pit/batteries", json={"id": b}, headers=ADMIN).status_code == 200
    assert client.post("/api/pit/batteries", json={"id": "2026-a"}, headers=ADMIN).status_code == 409, "the same name, whatever the case"
    assert client.post("/api/pit/batteries", json={"id": "<b>"}, headers=ADMIN).status_code == 400
    assert batteries(client)["2026-A"]["state"] == "charged"
    assert client.post("/api/pit/batteries/2026-A/state", json={"state": "robot"}).json() == {"moved": ["2026-A"]}
    r = client.post("/api/pit/batteries/2026-b/state", json={"state": "robot"}).json()       # a QR label's id, any case
    assert r == {"moved": ["2026-B", "2026-A"]}, "only one battery is in the robot: the one before is used"
    bs = batteries(client)
    assert (bs["2026-A"]["state"], bs["2026-B"]["state"]) == ("used", "robot")
    client.post("/api/pit/batteries/2026-C/state", json={"state": "next"})
    client.post("/api/pit/batteries/2026-A/state", json={"state": "next"})
    assert batteries(client)["2026-C"]["state"] == "charged", "one battery next up: the one before goes back to charged"
    one = client.get("/api/pit/batteries/2026-B").json()
    assert one["cycles"] == 1 and one["log"][0]["state"] == "robot" and one["log"][0]["by_name"] == "Alex"
    assert client.post("/api/pit/batteries/2026-B/state", json={"state": "flying"}).status_code == 400
    assert client.post("/api/pit/batteries/2026-Z/state", json={"state": "used"}).status_code == 404
    client.put("/api/pit/batteries/2026-B/note", json={"note": "  low   voltage "})
    assert batteries(client)["2026-B"]["note"] == "low voltage"


def test_pause_all_stops_every_timer_and_a_change_starts_at_zero(client):
    client.post("/api/pit/batteries", json={"id": "2026-A"}, headers=ADMIN)
    assert batteries(client)["2026-A"]["running"] is True
    assert client.post("/api/pit/timers", json={"paused": True}).json() == {"paused": True}
    b = batteries(client)["2026-A"]
    assert b["running"] is False
    time.sleep(0.15)
    assert batteries(client)["2026-A"]["seconds"] == b["seconds"], "paused: the time stands still"
    client.post("/api/pit/batteries/2026-A/state", json={"state": "charging"})
    b = batteries(client)["2026-A"]
    assert b["seconds"] == 0 and b["running"] is False, "a change while paused starts at zero, paused"
    client.post("/api/pit/timers", json={"paused": False})
    assert batteries(client)["2026-A"]["running"] is True


def test_checklists_issues_and_archive_and_reset(client):
    lid = client.post("/api/pit/lists", json={"name": "Pre-match"}).json()["id"]
    a = client.post(f"/api/pit/lists/{lid}/items", json={"text": "Battery strapped"}).json()["id"]
    b = client.post(f"/api/pit/lists/{lid}/items", json={"text": "Bumpers red"}).json()["id"]
    assert client.post(f"/api/pit/lists/{lid}/items", json={"text": "  "}).status_code == 400
    client.patch(f"/api/pit/items/{a}", json={"checked": True})
    i1 = client.post(f"/api/pit/items/{b}/issues", json={"text": "bumper clip cracked"}).json()["id"]
    i2 = client.post(f"/api/pit/items/{a}/issues", json={"text": "strap frayed"}).json()["id"]
    client.post(f"/api/pit/issues/{i2}/resolve")
    item = next(it for l in client.get("/api/pit/state").json()["lists"] if l["id"] == lid for it in l["items"] if it["id"] == a)
    assert item["checked_by"] == "Alex" and item["issues"][0]["resolved_by"] == "Alex"

    assert client.post("/api/pit/archives", json={"label": "Qualification 12", "kind": "match"}).status_code == 200
    st = client.get("/api/pit/state").json()
    mine = next(l for l in st["lists"] if l["id"] == lid)
    assert not any(it["checked_by"] for it in mine["items"]), "everything is unchecked after the archive"
    assert [i["id"] for it in mine["items"] for i in it["issues"]] == [i1], "the resolved issue was recorded and let go; the open one stays"
    assert st["last_archive"]["label"] == "Qualification 12" and st["last_archive"]["issues"] == {"new": 1, "open": 0, "resolved": 1}
    arc = client.get(f"/api/pit/archives/{st['last_archive']['id']}").json()["snapshot"]
    got = {it["text"]: it["checked_by"] for l in arc["lists"] for it in l["items"]}
    assert got["Battery strapped"] == "Alex" and got["Bumpers red"] == ""
    assert {i["text"]: i["status"] for i in arc["issues"]} == {"bumper clip cracked": "new", "strap frayed": "resolved"}

    client.post("/api/pit/archives", json={"label": "Qualification 13", "kind": "match"})
    arc2 = client.get("/api/pit/archives").json()["archives"][0]
    assert arc2["label"] == "Qualification 13" and arc2["issues"] == {"new": 0, "open": 1, "resolved": 0}, "still open from the last archive"
    assert client.post("/api/pit/archives", json={"label": "x", "kind": "party"}).status_code == 400

    client.delete(f"/api/pit/items/{b}")
    assert not [i for l in client.get("/api/pit/state").json()["lists"] for it in l["items"] for i in it["issues"]], "an issue goes with its item"
    client.delete(f"/api/pit/lists/{lid}")
    assert lid not in [l["id"] for l in client.get("/api/pit/state").json()["lists"]]
    seeded = sum(len(items) for _, items in pit.SEED_LISTS)
    assert client.get("/api/pit/archives").json()["archives"][0]["items"] == seeded + 2, "archives keep what they saved"


def test_settings_check_the_event_key(client):
    assert client.put("/api/pit/settings", json={"event": "2026CALA"}).json()["event"] == "2026cala"
    assert client.put("/api/pit/settings", json={"event": "not an event"}).status_code == 400


def test_battery_qr_label_and_short_link(client):
    client.post("/api/pit/batteries", json={"id": "2026-C"}, headers=ADMIN)
    assert client.get("/qr/battery/2026-C.svg").headers["content-type"].startswith("image/svg")
    r = client.get("/bat/2026-C", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/pit#battery/2026-C"


def test_pit_api_needs_the_team_sign_in(app):
    stranger = TestClient(app, headers={"X-Gear-Code": "wrong", "X-Gear-Who": "x"})
    assert stranger.get("/api/pit/state").status_code == 403


# ------------------------------------------------------------------------------------------------------------------ the monitor
def m(level, setn, num, red, blue, rs=-1, bs=-1, played=False, t=1_700_000_000):
    return {"key": f"2026cala_{level}{num}", "comp_level": level, "set_number": setn, "match_number": num,
            "alliances": {"red": {"team_keys": [f"frc{x}" for x in red], "score": rs}, "blue": {"team_keys": [f"frc{x}" for x in blue], "score": bs}},
            "actual_time": t if played else None, "predicted_time": t + 600, "time": t}


TBA_MATCHES = [m("qm", 1, 12, [2429, 1, 2], [3, 4, 5], 80, 60, True), m("qm", 1, 20, [6, 7, 8], [2429, 9, 10], 50, 50, True),
               m("qm", 1, 31, [11, 12, 13], [14, 2429, 15]), m("qm", 1, 40, [2429, 16, 17], [18, 19, 20])]
RANKINGS = {"rankings": [{"team_key": "frc254", "rank": 1, "record": {"wins": 3, "losses": 0, "ties": 0}},
                         {"team_key": "frc2429", "rank": 7, "record": {"wins": 1, "losses": 0, "ties": 1}}]}
NEXUS = {"nowQueuing": "Qualification 29",
         "matches": [{"label": f"Qualification {n}", "status": "On field" if n <= 27 else ("On deck" if n == 28 else "Now queuing" if n == 29 else "Queuing soon" if n == 30 else ""),
                      "redTeams": ["11", "12", "13"] if n == 31 else ["1", "2", "3"], "blueTeams": ["14", "2429", "15"] if n == 31 else ["4", "5", "6"],
                      "times": {"estimatedQueueTime": 1_800_000_000_000 if n == 31 else None}} for n in range(25, 41)]}


def test_build_monitor_with_tba_and_nexus():
    out = pit.build_monitor(2429, "2026cala", TBA_MATCHES, RANKINGS, NEXUS, time.time())
    assert [x["label"] for x in out["matches"]] == ["Qualification 12", "Qualification 20", "Qualification 31", "Qualification 40"]
    assert [x["result"]["wlt"] if x["result"] else None for x in out["matches"]] == ["W", "T", None, None]
    assert (out["rank"], out["record"], out["of"]) == (7, "1-0-1", 2)
    nx = out["next"]
    assert nx["label"] == "Qualification 31" and nx["color"] == "blue" and nx["source"] == "nexus"
    assert nx["away"] == 4, "the last match on the field is 27: ours is four after it"
    assert nx["queue_at"] == 1_800_000_000 and out["queue"]["now_queuing"] == "Qualification 29"


def test_build_monitor_without_nexus_takes_the_first_unplayed_match():
    out = pit.build_monitor(2429, "2026cala", TBA_MATCHES, None, None, time.time())
    assert out["next"]["label"] == "Qualification 31" and out["next"]["source"] == "tba" and out["next"]["away"] is None
    assert out["rank"] is None and out["queue"] is None
    assert pit.tba_label({"comp_level": "sf", "set_number": 5, "match_number": 1}) == "Playoff 5"
    assert pit.tba_label({"comp_level": "f", "set_number": 1, "match_number": 2}) == "Final 2"


def test_monitor_endpoint_asks_once_and_keeps_the_answer(tmp_path):
    calls = []

    def fetch(url, headers):
        calls.append((url, dict(headers)))
        if "frc.nexus" in url:
            assert headers == {"Nexus-Api-Key": "nx"}
            return NEXUS
        assert headers == {"X-TBA-Auth-Key": "tba"}, "the key stays on the server"
        return TBA_MATCHES if url.endswith("/matches/simple") else RANKINGS

    app = create_app(Settings(data_dir=tmp_path / "d", team_code="team", admin_code="mentor", seed_catalog=False,
                              tba_auth_key="tba", nexus_api_key="nx"), pit_fetch=fetch)
    c = TestClient(app, headers=TEAM)
    assert c.get("/api/pit/monitor").json()["next"] is None, "no event set: nothing asked"
    assert calls == []
    c.put("/api/pit/settings", json={"event": "2026cala"})
    out = c.get("/api/pit/monitor").json()
    assert out["next"]["label"] == "Qualification 31" and out["errors"] == [] and out["tba"] and out["nexus"]
    assert {u for u, _ in calls} == {f"{pit.TBA}/team/frc2429/event/2026cala/matches/simple", f"{pit.TBA}/event/2026cala/rankings",
                                     f"{pit.NEXUS}/event/2026cala"}
    n = len(calls)
    c.get("/api/pit/monitor")
    assert len(calls) == n, "a second look within the cache time asks nobody"


def test_monitor_says_when_a_feed_fails_and_keeps_the_last_answer(tmp_path):
    state = {"down": False}

    def fetch(url, headers):
        if state["down"]:
            raise OSError("no network")
        return TBA_MATCHES if url.endswith("/matches/simple") else RANKINGS

    app = create_app(Settings(data_dir=tmp_path / "d", team_code="team", admin_code="mentor", seed_catalog=False, tba_auth_key="tba"),
                     pit_fetch=fetch)
    c = TestClient(app, headers=TEAM)
    c.put("/api/pit/settings", json={"event": "2026cala"})
    assert c.get("/api/pit/monitor").json()["next"]["label"] == "Qualification 31"
    state["down"] = True
    pit.CACHE_S["tba"], old = 0.0, pit.CACHE_S["tba"]
    try:
        out = c.get("/api/pit/monitor").json()
    finally:
        pit.CACHE_S["tba"] = old
    assert out["errors"] and "The Blue Alliance" in out["errors"][0]
    assert out["next"]["label"] == "Qualification 31", "the last answer is shown while the feed is down"

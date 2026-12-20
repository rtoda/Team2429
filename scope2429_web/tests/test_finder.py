"""Asking the robot finder (a separate program) for a match's other robots, and what comes back.  The finder is played by the test."""
import json
import time

import pytest
from test_robots import _frame, _positions
from test_web import H_ADMIN, H_MEMBER, _admin_client, _post_log

TEAMS = {"red": ["254", "971", "5940"], "blue": ["2429", "1678", "1323"]}


@pytest.fixture
def match(tmp_path, wpilog_bytes, monkeypatch):
    """(app, client, log id, jobs folder) of a match with a clip, with the finder running."""
    app, c = _admin_client(tmp_path)
    lid = _post_log(c, H_MEMBER, wpilog_bytes)["id"]
    app.state.store.patch_internal(lid, has_match=True, offset=7.5)
    app.state.store.clip_path(lid).write_bytes(b"x")
    monkeypatch.setattr(app.state.renders.replay, "tba_lookup", lambda ml, key="": {"key": "k", "videos": [], "teams": TEAMS})
    jobs = app.state.store.root / "robots_jobs"
    _alive(jobs)
    return app, c, lid, jobs


def _alive(jobs, ago=0):
    (jobs / "worker.json").write_text(json.dumps({"at": time.time() - ago, "device": "gpu"}))


def _find(c, lid, headers=H_MEMBER):
    return c.post(f"/api/logs/{lid}/robots/find", headers=headers)


def _state(c, lid):
    return c.get(f"/api/logs/{lid}/robots/find", headers=H_MEMBER).json()


def _answer(jobs, lid, **status):
    (jobs / f"{lid}.status.json").write_text(json.dumps(status))


def test_from_the_button_to_the_robots_on_the_field(match):
    app, c, lid, jobs = match
    before = _frame(c, lid)
    assert c.get(f"/api/logs/{lid}", headers=H_MEMBER).json()["robot_finder"] == {"running": True, "device": "gpu"}
    assert _state(c, lid) == {"status": "none"}
    assert _find(c, lid).json()["status"] == "queued"
    assert json.loads((jobs / f"{lid}.request.json").read_text()) == {"id": lid, "teams": [254, 971, 5940, 2429, 1678, 1323], "youtube_url": "",
                                                                     "clip": True, "offset": 7.5}
    _answer(jobs, lid, status="running", progress=0.4, message="finding the robots 50%")
    assert _state(c, lid)["progress"] == 0.4
    assert _find(c, lid).json()["status"] == "running", "asking again does not begin it again"
    (jobs / f"{lid}.robots.json").write_bytes(_positions(lid))
    _answer(jobs, lid, status="done", message="done", seconds=300, shown={"254": 0.9})
    got = _state(c, lid)
    assert got["status"] == "done" and got["shown"] == {"254": 0.9}
    meta = c.get(f"/api/logs/{lid}", headers=H_MEMBER).json()
    assert meta["robots_ready"] and meta["robots"]["teams"][0] == 254
    assert (abs(_frame(c, lid) - before).max(2) > 60).sum() > 100
    assert [p.name for p in jobs.iterdir()] == ["worker.json"], "nothing is left lying about"
    assert _state(c, lid)["status"] == "done", "and the page still says so later"


def test_a_failure_says_why_and_it_can_be_asked_again(match):
    _, c, lid, jobs = match
    _find(c, lid)
    _answer(jobs, lid, status="failed", message="the camera's position could not be worked out")
    assert _state(c, lid)["message"].startswith("the camera")
    assert not c.get(f"/api/logs/{lid}", headers=H_MEMBER).json()["robots_ready"]
    assert _find(c, lid).json()["status"] == "queued"


@pytest.mark.parametrize("data", [b"", b"nonsense", None, _positions("cd" * 8)])
def test_an_answer_that_is_not_for_this_match_is_not_used(match, data):
    _, c, lid, jobs = match
    _find(c, lid)
    if data is not None:
        (jobs / f"{lid}.robots.json").write_bytes(data)
    _answer(jobs, lid, status="done", message="done")
    assert _state(c, lid)["status"] == "failed"
    assert not c.get(f"/api/logs/{lid}", headers=H_MEMBER).json()["robots_ready"]


def test_cancelling_takes_the_request_back(match):
    _, c, lid, jobs = match
    _find(c, lid)
    assert c.delete(f"/api/logs/{lid}/robots/find", headers=H_MEMBER).status_code == 200
    assert not (jobs / f"{lid}.request.json").exists() and _state(c, lid)["status"] == "none"


def test_who_may_ask_and_what_it_needs(match, monkeypatch):
    app, c, lid, jobs = match
    app.state.store.patch_internal(lid, tier="important")
    assert _find(c, lid).status_code == 403
    assert _find(c, lid, H_ADMIN).status_code == 200
    c.delete(f"/api/logs/{lid}/robots/find", headers=H_ADMIN)
    monkeypatch.setattr(app.state.renders.replay, "tba_lookup", lambda ml, key="": {"key": "k", "videos": [], "teams": {"red": [], "blue": []}})
    assert _find(c, lid, H_ADMIN).status_code == 502
    app.state.store.clip_path(lid).unlink()
    assert _find(c, lid, H_ADMIN).status_code == 400
    _alive(jobs, ago=300)
    assert _find(c, lid, H_ADMIN).status_code == 503
    assert c.get(f"/api/logs/{lid}", headers=H_MEMBER).json()["robot_finder"]["running"] is False


def test_a_match_deleted_meanwhile_is_forgotten(match):
    app, c, lid, jobs = match
    _find(c, lid)
    (jobs / f"{lid}.robots.json").write_bytes(_positions(lid))
    _answer(jobs, lid, status="done", message="done")
    c.delete(f"/api/logs/{lid}", headers=H_ADMIN)
    app.state.finder.collect(lid)
    assert [p.name for p in jobs.iterdir()] == ["worker.json"]

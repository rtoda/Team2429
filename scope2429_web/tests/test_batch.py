"""A whole event at once (batch.py): the steps of every match, what is skipped, what fails, and who may start it.  The sync, the renderer and
the robot finder are played by the test; they answer at once."""
import json
import time

import pytest
from test_web import H_ADMIN, H_MEMBER, _admin_client, _post_log
from conftest import make_wpilog

EVENT = "SoCal Showdown"
TEAMS = {"red": ["254", "971", "5940"], "blue": ["2429", "1678", "1323"]}


class Syncs:
    def __init__(self, store):
        self.store, self.asked = store, []

    def submit(self, log_id, only_video=False):
        self.asked.append(log_id)
        self.store.update(log_id, {"offset": 5.25})
        self.store.patch_internal(log_id, sync={"status": "done"})

    def status(self, log_id):
        return self.store.get(log_id).get("sync") or {"status": "none"}


class Renders:
    def __init__(self, store):
        self.store, self.asked, self.cancelled = store, [], []

    def submit(self, log_id, with_video=False):
        self.asked.append((log_id, with_video))
        self.store.patch_internal(log_id, mp4={"status": "ready", "with_video": with_video})

    def status(self, log_id):
        return self.store.get(log_id).get("mp4") or {"status": "none"}

    def cancel(self, log_id):
        self.cancelled.append(log_id)


class Finder:
    def __init__(self, store, running=True):
        self.store, self.asked, self.cancelled, self.running, self.answer = store, [], [], running, {"status": "done", "message": "done"}

    def worker(self):
        return {"running": self.running, "device": "gpu"}

    def submit(self, log_id, teams, url, clip, offset):
        self.asked.append((log_id, teams, url, offset))

    def status(self, log_id):
        return self.answer

    def cancel(self, log_id):
        self.cancelled.append(log_id)


@pytest.fixture
def event(tmp_path, monkeypatch):
    """(app, client, [three match ids, oldest first], fakes) of an event; a practice drive and another event's match are there too."""
    app, c = _admin_client(tmp_path)
    store, batch = app.state.store, app.state.batch
    ids = []
    for k, (when, ev, match) in enumerate([("20261010_190000", EVENT, True), ("20261010_170000", EVENT, True), ("20261010_180000", EVENT, True),
                                           ("20261010_160000", EVENT, False), ("20261010_150000", "Daly", True)]):
        lid = _post_log(c, H_ADMIN, make_wpilog(volts=11.0 + k / 10), tier="important")["id"]
        store.patch_internal(lid, event_label=ev, has_match=match, match_label=f"Q{k + 1}", log_utc=time.mktime(time.strptime(when, "%Y%m%d_%H%M%S")))
        ids.append(lid)
    fakes = {"syncs": Syncs(store), "renders": Renders(store), "finder": Finder(store)}
    batch.syncs, batch.renders, batch.finder, batch.poll_s = fakes["syncs"], fakes["renders"], fakes["finder"], 0.0
    monkeypatch.setattr(app.state.renders.replay, "tba_lookup", lambda ml, key="": {"key": "k", "videos": ["https://youtu.be/aaaaaaaaaaa"], "teams": TEAMS})
    monkeypatch.setattr(app.state.finder, "worker", fakes["finder"].worker)
    return app, c, [ids[1], ids[2], ids[0]], fakes


def _run(app, c, **body):
    r = c.post("/api/batch", headers=H_ADMIN, json={"event": EVENT, **body})
    assert r.status_code == 200, r.text
    app.state.batch.run_now()
    return c.get("/api/batch", headers=H_ADMIN).json()


def test_every_match_of_the_event_gets_every_step_and_what_is_done_is_skipped(event):
    app, c, ids, f = event
    store = app.state.store
    done = ids[2]                                        # this one had everything already
    store.update(done, {"youtube_url": "https://youtu.be/bbbbbbbbbbb", "offset": 3.0})
    store.robots_path(done).write_text("{}")
    store.patch_internal(done, mp4={"status": "ready", "with_video": True})
    b = _run(app, c)
    assert b["status"] == "done" and b["by"] == "Mentor" and [m["id"] for m in b["matches"]] == ids, "only the event's matches, oldest first"
    assert [{k: m[k] for k in ("video", "sync", "robots", "render")} for m in b["matches"]] == [
        {"video": "found", "sync": "done", "robots": "done", "render": "done"}] * 2 + [
        {"video": "had", "sync": "had", "robots": "had", "render": "had"}]
    assert f["syncs"].asked == ids[:2] and f["renders"].asked == [(ids[0], True), (ids[1], True)]
    assert f["finder"].asked == [(i, [254, 971, 5940, 2429, 1678, 1323], "https://youtu.be/aaaaaaaaaaa", 5.25) for i in ids[:2]]
    assert store.get(done)["youtube_url"].endswith("bbbbbbbbbbb"), "a link already there is kept"


def test_robots_found_again_mean_the_mp4_is_rendered_again(event):
    app, c, ids, f = event
    for lid in ids:
        app.state.store.patch_internal(lid, mp4={"status": "ready", "with_video": True})
    b = _run(app, c, steps=["robots", "render"], redo=False)
    assert "video" not in b["matches"][0] and "robots" in b["matches"][0]
    assert all(m["robots"] == "skipped: no match video" and m["render"] == "had" for m in b["matches"]), "no video yet: nothing to look in"
    for lid in ids:
        app.state.store.update(lid, {"youtube_url": "https://youtu.be/aaaaaaaaaaa", "offset": 4.0})
    b = _run(app, c, steps=["robots", "render"])
    assert all(m["robots"] == "done" and m["render"] == "done" for m in b["matches"])


def test_a_failed_step_is_noted_and_the_batch_goes_on(event, monkeypatch):
    app, c, ids, f = event
    looked = []

    def tba(ml, key=""):
        looked.append(1)
        if len(looked) == 1:
            raise OSError("no network")
        return {"key": "k", "videos": [] if len(looked) == 2 else ["https://youtu.be/aaaaaaaaaaa"], "teams": TEAMS}
    monkeypatch.setattr(app.state.renders.replay, "tba_lookup", tba)
    f["finder"].answer = {"status": "failed", "message": "the camera's position could not be worked out"}
    b = _run(app, c)
    first, second, third = b["matches"]
    assert first["video"] == "failed: Could not reach The Blue Alliance (OSError)"
    assert second["video"] == "failed: no video on The Blue Alliance"
    assert {first["sync"], first["robots"], first["render"]} == {"skipped: no match video"}
    assert third["video"] == "found" and third["sync"] == "done"
    assert third["robots"] == "failed: the camera's position could not be worked out"
    assert third["render"] == "done", "the MP4 is still made, without the other robots"


def test_stopping_takes_back_the_robot_requests(event):
    app, c, ids, f = event
    f["finder"].answer = {"status": "queued"}
    calls = []

    def status(log_id):
        calls.append(log_id)
        if len(calls) == 3:
            app.state.batch.stop()
        return {"status": "queued"}
    f["finder"].status = status
    b = _run(app, c)
    assert b["status"] == "stopped" and sorted(f["finder"].cancelled) == sorted(ids)
    assert all(m["robots"] == "stopped" and m["render"] == "" for m in b["matches"])
    assert f["renders"].asked == []


def test_only_admins_one_at_a_time_and_the_finder_must_be_there(event):
    app, c, ids, f = event
    assert c.post("/api/batch", headers=H_MEMBER, json={"event": EVENT}).status_code == 403
    assert c.get("/api/batch", headers=H_MEMBER).status_code == 403
    assert c.post("/api/batch", headers=H_ADMIN, json={"event": "Nowhere"}).status_code == 400
    assert c.post("/api/batch", headers=H_ADMIN, json={"event": EVENT, "steps": ["teleport"]}).status_code == 400
    f["finder"].running = False
    r = c.post("/api/batch", headers=H_ADMIN, json={"event": EVENT})
    assert r.status_code == 503 and "robot finder" in r.json()["detail"]
    assert c.post("/api/batch", headers=H_ADMIN, json={"event": EVENT, "steps": ["video", "sync"]}).status_code == 200
    assert c.post("/api/batch", headers=H_ADMIN, json={"event": EVENT, "steps": ["video"]}).status_code == 409, "one batch at a time"
    assert c.get("/api/batch", headers=H_ADMIN).json()["status"] == "running"
    app.state.batch.run_now()
    assert c.get("/api/batch", headers=H_ADMIN).json()["status"] == "done"

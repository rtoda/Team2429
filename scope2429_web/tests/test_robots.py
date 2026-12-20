"""The other robots on the replay's field: the uploaded positions file, who may upload it, and that it is drawn."""
import json

import cv2
import numpy as np
from test_web import H_ADMIN, H_MEMBER, _admin_client, _post_log

from scope_web import replay


def _positions(log_id, n=100, x=8.0, **change):
    """A positions file: 254 (red) drives along the field, 1678 (blue) stands still and is hidden for a moment, 2429 is ours."""
    teams = [254, 971, 5940, 2429, 1678, 1323]
    empty = {"show": "0" * n, "x": [None] * n, "y": [None] * n}
    robots = [dict(empty) for _ in range(6)]
    robots[0] = {"show": "1" * n, "x": [x + 0.05 * k for k in range(n)], "y": [4.0] * n}
    robots[4] = {"show": "1" * 40 + "2" * 10 + "1" * (n - 50), "x": [3.0] * n, "y": [2.0] * n}
    return json.dumps({"scope2429_robots": 1, "log": log_id, "teams": teams, "t": [round(0.1 * k, 1) for k in range(n)], "robots": robots, **change}).encode()


def _send(c, lid, data, headers=H_ADMIN):
    return c.post(f"/api/logs/{lid}/robots", headers=headers, files={"robots": ("m.robots.json", data, "application/json")})


def _frame(c, lid, t=5.0):
    r = c.get(f"/api/logs/{lid}/frame.jpg", params={"t": t, "w": 1920}, headers=H_MEMBER)
    assert r.status_code == 200
    return cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR).astype(int)


def test_uploaded_robots_are_drawn_on_the_field_and_gone_after_deleting(tmp_path, wpilog_bytes):
    app, c = _admin_client(tmp_path)
    lid = _post_log(c, H_MEMBER, wpilog_bytes)["id"]
    before = _frame(c, lid)
    got = _send(c, lid, _positions(lid)).json()
    assert got["robots_ready"] and got["robots"]["teams"][0] == 254
    with_robots = _frame(c, lid)                                     # the dashboard was already built: it is not built again, only its robots
    changed = np.argwhere(np.abs(with_robots - before).max(2) > 60)
    assert len(changed) > 100, "the two tags and a trail"
    assert changed[:, 0].max() < 300 and changed[:, 1].max() < 480, "only the field panel, top left, changes"
    _send(c, lid, _positions(lid, x=1.0))
    assert np.abs(_frame(c, lid) - with_robots).max() > 60, "a new file replaces the old one at once"
    assert c.delete(f"/api/logs/{lid}/robots", headers=H_ADMIN).status_code == 200
    assert np.array_equal(_frame(c, lid), before)
    assert c.get(f"/api/logs/{lid}", headers=H_MEMBER).json()["robots_ready"] is False


def test_only_admins_upload_robots(tmp_path, wpilog_bytes):
    app, c = _admin_client(tmp_path)
    lid = _post_log(c, H_MEMBER, wpilog_bytes)["id"]
    assert _send(c, lid, _positions(lid), H_MEMBER).status_code == 403
    assert _send(c, lid, _positions(lid)).status_code == 200
    assert c.delete(f"/api/logs/{lid}/robots", headers=H_MEMBER).status_code == 403
    assert _send(c, "0" * 16, _positions("0" * 16)).status_code == 404


def test_a_file_of_another_match_or_a_broken_one_is_refused(tmp_path, wpilog_bytes):
    app, c = _admin_client(tmp_path)
    lid = _post_log(c, H_MEMBER, wpilog_bytes)["id"]
    r = _send(c, lid, _positions("ab" * 8))
    assert r.status_code == 400 and "another robot log" in r.json()["detail"]
    n = 100
    bad_robot = {"show": "1" * n, "x": [8.0] * n, "y": [None] * n}
    good = json.loads(_positions(lid))["robots"]
    for data in (b"", b"not json", b"[]", b"null", b"[" * 100_000, b"\xff\xfe\x00", _positions(lid, scope2429_robots=2), _positions(lid, teams=[1, 2]),
                 _positions(lid, teams=["<b>", 2, 3, 4, 5, 6]), _positions(lid, t=[0.0] * n), _positions(lid, t=[0.0, 0.1]), _positions(lid, robots={}),
                 _positions(lid, robots=[bad_robot] + good[1:]), _positions(lid, x=1e9), _positions(lid).replace(b"8.0", b"NaN", 1),
                 _positions(lid, t=list(range(7000)))):
        r = _send(c, lid, data)
        assert r.status_code == 400, data[:60]
    assert not app.state.store.robots_path(lid).exists()
    assert _send(c, lid, b" " * (5 * 1024 * 1024)).status_code == 400


def test_the_mp4_gets_the_same_robots(tmp_path, wpilog_bytes, monkeypatch):
    app, c = _admin_client(tmp_path)
    lid = _post_log(c, H_MEMBER, wpilog_bytes)["id"]
    seen = []

    def render(job, progress=None, cancel=None):
        seen.append(job.others)
        open(job.out_path, "wb").write(b"x" * 100)
        return job.out_path
    monkeypatch.setattr(app.state.renders.replay.core, "render", render)
    app.state.renders.run_now(lid)
    _send(c, lid, _positions(lid))
    app.state.renders.run_now(lid)
    assert seen[0] is None
    ml = replay.core.load_match_log(str(app.state.store.log_path(lid)), [])
    assert [r[0] for r in seen[1].at(ml.t_ref + 5)] == [254, 1678], "timed from the start of the log's match, ours left out"


def test_robots_are_in_the_backup_and_go_with_the_match(tmp_path, wpilog_bytes):
    app, c = _admin_client(tmp_path)
    lid = _post_log(c, H_MEMBER, wpilog_bytes)["id"]
    _send(c, lid, _positions(lid))
    assert f"logs/{lid}/robots.json" in [name for name, _ in app.state.store.backup_files("logs")]
    path = app.state.store.robots_path(lid)
    c.delete(f"/api/logs/{lid}", headers=H_ADMIN)
    assert not path.exists()


def test_the_website_has_none_of_the_agpl_robot_finding_code():
    helpers = replay.scope_dir() / "helpers"
    assert (helpers / "field_robots.py").exists()
    for name in ("robots.py", "camera.py", "bumper_numbers.py", "robot_tracks.py", "track_score.py"):
        assert not (helpers / name).exists(), name
    for f in helpers.rglob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert "onnxruntime" not in text and "huggingface" not in text, f.name

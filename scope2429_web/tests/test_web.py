"""
The Scope2429 website: who may use it, what an upload is allowed to be, that the replay and report come back, that the pages are safe to
embed, and that the MP4 queue works.  The robot logs themselves are synthetic (conftest.make_wpilog).
"""
import base64
import io
import json

import pytest
from fastapi.testclient import TestClient

from conftest import make_wpilog
import urllib.error

from scope_web import match13 as match13_mod
from scope_web import replay as replay_mod
from scope_web.app import create_app
from scope_web.config import ConfigError, Settings


# ------------------------------------------------------------------------------------------------------------------ auth
def test_refuses_to_start_without_any_authentication(tmp_path):
    with pytest.raises(ConfigError):
        create_app(Settings(data_dir=tmp_path), start_worker=False)


def _basic(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def test_password_mode(tmp_path):
    c = TestClient(create_app(Settings(data_dir=tmp_path, admin_password="s3cret"), start_worker=False))
    assert c.get("/api/logs").status_code == 200, "the site is open to anyone with the address"
    assert c.get("/api/me").json() == {"user": "", "admin": False}
    assert c.get("/api/me", headers=_basic("x", "wrong")).json()["admin"] is False
    assert c.get("/api/me", headers=_basic("mentor", "s3cret")).json() == {"user": "mentor", "admin": True}
    assert c.get("/login", follow_redirects=False).status_code == 401, "the Admin button asks for the password"
    assert c.get("/login", headers=_basic("x", "s3cret"), follow_redirects=False).status_code == 307
    assert c.get("/healthz").status_code == 200


def test_cloudflare_access_mode_checks_the_token_not_just_its_presence(tmp_path):
    def verifier(token):
        if token != "good-token":
            raise ValueError("bad signature")
        return "mentor@example.org"
    c = TestClient(create_app(Settings(data_dir=tmp_path, cf_team_domain="team", cf_aud="aud", admin_emails="mentor@example.org"),
                              auth_verifier=verifier, start_worker=False))
    assert c.get("/api/logs").status_code == 200, "the site is open to anyone with the address"
    assert c.get("/api/me").json()["admin"] is False
    assert c.get("/api/me", headers={"Cf-Access-Jwt-Assertion": "forged"}).json() == {"user": "", "admin": False}, "a made-up header proves nothing"
    assert c.get("/api/me", headers={"Cf-Access-Jwt-Assertion": "good-token"}).json() == {"user": "mentor@example.org", "admin": True, "name": "mentor"}


def test_admin_sign_in_and_out(tmp_path, wpilog_bytes):
    def verifier(token):
        return {"admin-token": "Mentor@Example.org", "member-token": "student@example.org"}[token]
    app = create_app(Settings(data_dir=tmp_path, cf_team_domain="team", cf_aud="aud", admin_emails="mentor@example.org"),
                     auth_verifier=verifier, start_worker=False)
    c = TestClient(app)
    assert c.get("/login", follow_redirects=False).status_code == 401, "Cloudflare Access did not sign it: no way in"
    r = c.get("/login", headers={"Cf-Access-Jwt-Assertion": "member-token"}, follow_redirects=False)
    assert r.status_code == 403 and "scope_session" not in r.headers.get("set-cookie", ""), "a signed-in non-admin is just a visitor"
    r = c.get("/login?next=/view/abc", headers={"Cf-Access-Jwt-Assertion": "admin-token"}, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/view/abc" and "scope_session=" in r.headers["set-cookie"]
    assert "httponly" in r.headers["set-cookie"].lower() and "samesite=lax" in r.headers["set-cookie"].lower()
    # the cookie alone (no Cloudflare header) now identifies the admin on every page and API call
    assert c.get("/api/me").json() == {"user": "Mentor@Example.org", "admin": True, "name": "mentor"}
    for evil in ("https://evil.example", "//evil.example", "/\evil.example"):
        r = c.get("/login", params={"next": evil}, headers={"Cf-Access-Jwt-Assertion": "admin-token"}, follow_redirects=False)
        assert r.headers["location"] == "/", "never send an admin to another site"
    forged = c.cookies.get("scope_session")
    r = c.get("/logout", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "https://team.cloudflareaccess.com/cdn-cgi/access/logout"
    assert c.get("/api/me").json()["admin"] is False, "logging out forgets the admin"
    # a cookie signed with another key, or edited, is not accepted
    other = TestClient(create_app(Settings(data_dir=tmp_path / "other", cf_team_domain="team", cf_aud="aud", admin_emails="mentor@example.org"),
                                  auth_verifier=verifier, start_worker=False))
    other.cookies.set("scope_session", forged)
    assert other.get("/api/me").json()["admin"] is False
    assert app.state.auth.read_session(forged) == "Mentor@Example.org"
    assert app.state.auth.read_session(forged + "x") == "" and app.state.auth.read_session("") == ""


def test_visitors_work_on_practice_logs_and_only_admins_on_important_ones(tmp_path, wpilog_bytes):
    def verifier(token):
        return "mentor@example.org"
    app = create_app(Settings(data_dir=tmp_path, cf_team_domain="team", cf_aud="aud", admin_emails="mentor@example.org"),
                     auth_verifier=verifier, start_worker=False)
    c = TestClient(app)
    log = ("WPILIB_20261011_204810_CAEL_E2.wpilog", wpilog_bytes, "application/octet-stream")
    up = c.post("/api/upload", files={"log": log}).json()                    # nobody is signed in
    assert up["tier"] == "practice" and up["uploaded_by"] == "anonymous"
    lid = up["id"]
    assert c.patch(f"/api/logs/{lid}", json={"title": "mine"}).json()["title"] == "mine"
    assert c.post(f"/api/logs/{lid}/reprocess").status_code == 200
    assert c.patch(f"/api/logs/{lid}", json={"tier": "important"}).status_code == 401, "only a signed-in admin promotes"
    admin = {"Cf-Access-Jwt-Assertion": "x"}
    assert c.patch(f"/api/logs/{lid}", headers=admin, json={"tier": "important"}).json()["tier"] == "important"
    assert c.get(f"/api/logs/{lid}").status_code == 200, "anyone may still look at it"
    assert c.patch(f"/api/logs/{lid}", json={"title": "x"}).status_code == 401
    assert c.delete(f"/api/logs/{lid}").status_code == 401
    assert c.post(f"/api/logs/{lid}/render").status_code == 401
    assert c.patch(f"/api/logs/{lid}", headers=admin, json={"title": "ok"}).status_code == 200


def test_a_visitor_can_only_upload_so_many_logs_per_hour(tmp_path):
    from conftest import make_wpilog
    c = TestClient(create_app(Settings(data_dir=tmp_path, allow_no_auth=True, upload_limit_per_hour=2), start_worker=False))
    # in no-auth mode everyone is an admin and is not limited, so use a Cloudflare app for the visitor
    app = create_app(Settings(data_dir=tmp_path / "x", cf_team_domain="team", cf_aud="aud", admin_emails="m@example.org", upload_limit_per_hour=2),
                     auth_verifier=lambda t: "m@example.org", start_worker=False)
    v = TestClient(app)
    codes = [v.post("/api/upload", files={"log": ("WPILIB_20261011_204810_CAEL_E2.wpilog", make_wpilog(volts=12.0 + i), "x")}).status_code
             for i in range(3)]
    assert codes == [200, 200, 429]
    assert v.post("/api/upload", headers={"Cf-Access-Jwt-Assertion": "x"},
                  files={"log": ("WPILIB_20261011_204810_CAEL_E2.wpilog", make_wpilog(volts=20.0), "x")}).status_code == 200, "admins are not limited"


# ------------------------------------------------------------------------------------------------------------------ uploads
def test_upload_list_and_summary(uploaded):
    client, meta = uploaded
    assert meta["created"] is True and len(meta["id"]) == 16
    assert meta["event"] and meta["log_date"] == "2026-10-11"
    assert meta["t_min"] < 0 < meta["t_max"]
    listed = client.get("/api/logs").json()
    assert [m["id"] for m in listed] == [meta["id"]]


def test_the_same_log_twice_is_one_entry(uploaded, wpilog_bytes):
    client, meta = uploaded
    r = client.post("/api/upload", files={"log": ("again.wpilog", wpilog_bytes, "x")})
    assert r.json()["id"] == meta["id"] and r.json()["created"] is False
    assert len(client.get("/api/logs").json()) == 1


def test_upload_rejects_things_that_are_not_logs(client):
    r = client.post("/api/upload", files={"log": ("evil.wpilog", b"#!/bin/sh\nrm -rf /\n", "x")})
    assert r.status_code == 400 and "not a .wpilog" in r.json()["detail"]
    r = client.post("/api/upload", files={"log": ("trunc.wpilog", b"WPILOG\x00", "x")})
    assert r.status_code == 400, "a file with the right first bytes that cannot be read is refused and not kept"
    assert client.get("/api/logs").json() == []


def test_upload_size_limit(tmp_path):
    c = TestClient(create_app(Settings(data_dir=tmp_path, allow_no_auth=True, max_upload_mb=1), start_worker=False))
    r = c.post("/api/upload", files={"log": ("big.wpilog", b"WPILOG" + b"\0" * (2 * 1024 * 1024), "x")})
    assert r.status_code == 400 and "limit" in r.json()["detail"]


def test_file_names_cannot_escape_the_data_directory(client, wpilog_bytes, settings):
    r = client.post("/api/upload", files={"log": ("../../../../etc/evil.wpilog", wpilog_bytes, "x")})
    assert r.status_code == 200
    stored = list((settings.data_dir / "logs").rglob("*.wpilog"))
    assert len(stored) == 1 and settings.data_dir.resolve() in stored[0].resolve().parents


def test_console_file_is_stored_next_to_the_log(client, wpilog_bytes, settings):
    r = client.post("/api/upload", files={"log": ("a.wpilog", wpilog_bytes, "x"), "console": ("run1.log", b"1.000 2026-10-25T00:00:00Z O hi\n", "x")})
    assert r.status_code == 200
    files = sorted(p.name for p in (settings.data_dir / "logs" / r.json()["id"]).iterdir())
    assert files == ["a.wpilog", "console_run1.log"], "it must be named console_*.log for Scope2429 to find it"


# ------------------------------------------------------------------------------------------------------------------ the replay
def test_frame_is_a_jpeg_of_the_requested_width(uploaded):
    import cv2
    import numpy as np
    client, meta = uploaded
    r = client.get(f"/api/logs/{meta['id']}/frame.jpg", params={"t": 3.0, "w": 960})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
    assert img.shape == (540, 960, 3), "the 1920x1080 dashboard scaled to the requested width"
    assert client.get(f"/api/logs/{meta['id']}/frame.jpg", params={"t": 1e9}).status_code == 200, "times outside the log are clamped"
    assert client.get(f"/api/logs/{meta['id']}/frame.jpg", params={"w": 10}).status_code == 422


def test_report_is_html_with_a_locked_down_policy(uploaded):
    client, meta = uploaded
    r = client.get(f"/api/logs/{meta['id']}/report")
    assert r.status_code == 200 and "<html" in r.text.lower()
    csp = r.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "script-src" not in csp, "the report has no scripts, so none are allowed"


# ------------------------------------------------------------------------------------------------------------------ batteries
def test_battery_is_picked_per_log_and_heads_the_report(uploaded):
    client, meta = uploaded
    app = client.app
    log_id = meta["id"]
    app.state.pipeline.run_now(log_id)
    st = app.state.store.get(log_id)["battery_stats"]
    assert st["battery"] == "" and st["v_min"] is not None and st["i_peak"] is not None, "the numbers are kept even with no battery picked"
    assert "Battery (which one was not recorded)" in client.get(f"/report/{log_id}/full").text
    assert client.patch(f"/api/logs/{log_id}", json={"battery": "2026-C"}).json()["battery"] == "2026-C"
    app.state.pipeline.run_now(log_id)                              # the patch queued a rebuild (no worker thread in tests)
    assert "Battery 2026-C" in client.get(f"/report/{log_id}/full").text
    assert "2026-C" in client.get("/api/batteries").json()["batteries"]
    assert client.patch(f"/api/logs/{log_id}", json={"battery": "<script>"}).status_code == 400
    assert client.patch(f"/api/logs/{log_id}", json={"battery": ""}).json()["battery"] == "", "cleared: not recorded"


def test_battery_comes_from_the_robot_console_log_unless_picked_here(uploaded):
    client, meta = uploaded
    app, log_id = client.app, meta["id"]
    console = (b"0.001 2026-10-11T20:40:00.000Z O hello\n"
               b"5.000 2026-10-11T20:40:05.000Z O BATTERY: 2026-A\n"
               b"9.000 2026-10-11T20:40:09.000Z O BATTERY: 2026-D  (was 2026-A)\n")
    r = client.post(f"/api/logs/{log_id}/attach", files=[("files", ("console_2026-10-11T20-40-00Z.log", console, "text/plain"))])
    assert r.status_code == 200, r.text
    app.state.pipeline.run_now(log_id)
    got = client.get(f"/api/logs/{log_id}").json()
    assert got["battery_auto"] == "2026-D" and not got.get("battery"), "the last pick wins, and the site's own field stays empty"
    assert "Battery 2026-D" in client.get(f"/report/{log_id}/full").text
    assert "2026-D" in client.get("/api/batteries").json()["batteries"]
    assert client.patch(f"/api/logs/{log_id}", json={"battery": "2026-B"}).json()["battery"] == "2026-B"
    app.state.pipeline.run_now(log_id)
    assert "Battery 2026-B" in client.get(f"/report/{log_id}/full").text, "a battery picked here beats the robot's"


def test_battery_report_page_lists_unrecorded_matches_without_guessing(uploaded):
    client, meta = uploaded
    client.app.state.pipeline.run_now(meta["id"])
    r = client.get("/batteries")
    assert r.status_code == 200 and "<svg" in r.text and f"/view/{meta['id']}" in r.text
    assert "No battery is recorded for these logs" in r.text
    csp = r.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "script-src" not in csp


# ------------------------------------------------------------------------------------------------------------------ embedding / safety
def test_pages_can_be_embedded_only_where_allowed(uploaded):
    client, meta = uploaded
    for url in ("/", f"/view/{meta['id']}", "/static/app.css", f"/api/logs/{meta['id']}"):
        r = client.get(url)
        csp = r.headers["content-security-policy"]
        assert "frame-ancestors 'self' https://team.example.org" in csp, url
        assert "x-frame-options" not in r.headers, "X-Frame-Options would block the embedding that frame-ancestors allows"
        assert r.headers["x-content-type-options"] == "nosniff"
    page = client.get("/").headers["content-security-policy"]
    assert "script-src 'self' https://www.youtube.com" in page and "'unsafe-inline'" not in page


def test_static_path_traversal_and_bad_ids(client, settings):
    assert client.get("/static/../../../etc/passwd").status_code in (404, 400)
    assert client.get("/static/%2e%2e/%2e%2e/scope_web/config.py").status_code == 404
    for bad in ("..", "0123456789abcdeg", "x" * 40, "0" * 16):
        assert client.get(f"/api/logs/{bad}").status_code in (404, 422), bad
    assert client.get("/view/not-a-log").status_code == 404


# ------------------------------------------------------------------------------------------------------------------ metadata
def test_editing_details(uploaded):
    client, meta = uploaded
    url = f"/api/logs/{meta['id']}"
    r = client.patch(url, json={"title": "E2 replay", "youtube_url": "https://www.youtube.com/watch?v=abcdefghijk", "offset": 90.5, "red_left": False})
    assert r.status_code == 200 and r.json()["title"] == "E2 replay" and r.json()["offset"] == 90.5 and r.json()["red_left"] is False
    assert client.patch(url, json={"youtube_url": "https://evil.example/x"}).status_code == 400, "only YouTube links are accepted"
    assert client.patch(url, json={"id": "ffffffffffffffff", "mp4": {"status": "ready"}}).json()["id"] == meta["id"], "internal fields cannot be edited"
    assert client.get(url).json()["mp4"] == {"status": "none"}


def test_delete_removes_the_log(uploaded, settings):
    client, meta = uploaded
    assert client.delete(f"/api/logs/{meta['id']}").status_code == 200
    assert client.get(f"/api/logs/{meta['id']}").status_code == 404
    assert not list((settings.data_dir / "logs").rglob("*.wpilog"))


# ------------------------------------------------------------------------------------------------------------------ MP4
def _fake_render(core_module, monkeypatch, written=b"\x00\x00\x00\x18ftypmp42" + b"x" * 5000):
    def render(job, progress=None, cancel=None):
        progress(0.5, "halfway")
        with open(job.out_path, "wb") as f:
            f.write(written)
    monkeypatch.setattr(core_module, "render", render)


def test_render_serves_the_local_file(uploaded, app, monkeypatch):
    client, meta = uploaded
    _fake_render(replay_mod.core, monkeypatch)
    assert client.get(f"/api/logs/{meta['id']}/video").status_code == 404, "no video before a render"
    app.state.renders.run_now(meta["id"])
    st = client.get(f"/api/logs/{meta['id']}/render").json()
    assert st["status"] == "ready" and st["bytes"] > 0
    assert client.get(f"/api/logs/{meta['id']}").json()["mp4"]["status"] == "ready", "the state is saved with the log"
    r = client.get(f"/api/logs/{meta['id']}/video", headers={"Range": "bytes=0-7"})
    assert r.status_code in (200, 206) and r.headers["content-type"] == "video/mp4"


def test_a_failed_render_is_reported_not_swallowed(uploaded, app, monkeypatch):
    client, meta = uploaded

    def boom(job, progress=None, cancel=None):
        raise RuntimeError("ffmpeg not found")
    monkeypatch.setattr(replay_mod.core, "render", boom)
    with pytest.raises(RuntimeError):
        app.state.renders.run_now(meta["id"])                      # the worker thread catches this; here we see it directly
    app.state.renders._set(meta["id"], status="failed", error="ffmpeg not found", message="failed")
    st = client.get(f"/api/logs/{meta['id']}/render").json()
    assert st["status"] == "failed" and "ffmpeg" in st["error"]


def test_a_restart_does_not_leave_a_render_stuck(tmp_path, wpilog_bytes):
    s = Settings(data_dir=tmp_path, allow_no_auth=True)
    app = create_app(s, start_worker=False)
    c = TestClient(app)
    log_id = c.post("/api/upload", files={"log": ("a.wpilog", wpilog_bytes, "x")}).json()["id"]
    app.state.store.patch_internal(log_id, mp4={"status": "rendering", "progress": 0.4})
    app2 = create_app(s, start_worker=False)                         # the server restarts
    st = TestClient(app2).get(f"/api/logs/{log_id}/render").json()
    assert st["status"] == "failed" and "restarted" in st["error"]


# ------------------------------------------------------------------------------------------------------------------ settings
def test_frame_ancestors_setting():
    assert Settings.frame_ancestors_from("") == "'self'"
    assert Settings.frame_ancestors_from("https://www.team.org   https://sites.google.com") == "'self' https://www.team.org https://sites.google.com"
    for bad in ("https://a.org; script-src *", "https://a.org\r\nX-Evil: 1", "'unsafe-inline'"):
        with pytest.raises(ConfigError):
            Settings.frame_ancestors_from(bad)


# ------------------------------------------------------------------------------------------------------------------ The Blue Alliance
def test_tba_lookup_fills_in_the_video_once(uploaded, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]
    seen = {}

    def find(key, api):
        seen["key"], seen["api"] = key, api
        return ["https://www.youtube.com/watch?v=aaaaaaaaaaa", "https://www.youtube.com/watch?v=bbbbbbbbbbb"], {"red": ["1"], "blue": ["2"]}
    monkeypatch.setattr(replay_mod.core, "tba_match_key", lambda event, ml: "2026test_qm7")
    monkeypatch.setattr(replay_mod.core, "tba_find_video", find)
    r = client.post(f"/api/logs/{log_id}/tba")
    assert r.status_code == 200
    assert r.json()["key"] == "2026test_qm7" and len(r.json()["videos"]) == 2
    assert r.json()["meta"]["youtube_url"].endswith("aaaaaaaaaaa")
    assert seen["api"] == ""
    # a link someone chose is never overwritten by a later lookup
    client.patch(f"/api/logs/{log_id}", json={"youtube_url": "https://youtu.be/ccccccccccc"})
    assert client.post(f"/api/logs/{log_id}/tba").json()["meta"]["youtube_url"] == "https://youtu.be/ccccccccccc"


def test_tba_practice_match_and_failures(uploaded, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]
    monkeypatch.setattr(replay_mod.core, "tba_match_key", lambda event, ml: None)
    assert client.post(f"/api/logs/{log_id}/tba").json()["videos"] == []
    monkeypatch.setattr(replay_mod.core, "tba_match_key", lambda event, ml: "2026test_qm7")

    def refused(key, api):
        raise urllib.error.HTTPError("u", 401, "no", {}, None)
    monkeypatch.setattr(replay_mod.core, "tba_find_video", refused)
    r = client.post(f"/api/logs/{log_id}/tba")
    assert r.status_code == 502 and "rejected the key" in r.json()["detail"]

    def offline(key, api):
        raise OSError("no route")
    monkeypatch.setattr(replay_mod.core, "tba_find_video", offline)
    assert client.post(f"/api/logs/{log_id}/tba").status_code == 502
    assert client.post("/api/logs/0000000000000000/tba").status_code == 404


# ------------------------------------------------------------------------------------------------------------------ MP4 with the match video
def test_render_with_the_match_video(uploaded, app, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]
    seen = {}

    def render(job, progress=None, cancel=None):
        seen["video"], seen["offset"] = job.video, job.offset
        with open(job.out_path, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42" + b"x" * 5000)
    monkeypatch.setattr(replay_mod.core, "render", render)
    monkeypatch.setattr(replay_mod.core, "download_youtube", lambda url, progress=None: "/cache/abc.mp4")
    r = client.post(f"/api/logs/{log_id}/render", json={"with_video": True})
    assert r.status_code == 400 and "YouTube link" in r.json()["detail"], "no link, nothing to download"
    client.patch(f"/api/logs/{log_id}", json={"youtube_url": "https://youtu.be/aaaaaaaaaaa", "offset": 12.5})
    assert client.post(f"/api/logs/{log_id}/render", json={"with_video": True}).status_code == 200
    app.state.renders.run_now(log_id)
    assert seen == {"video": "/cache/abc.mp4", "offset": 12.5}
    assert client.get(f"/api/logs/{log_id}/render").json()["with_video"] is True


def test_a_render_with_the_match_video_rebuilds_the_report_with_the_fuel_counter(uploaded, app, monkeypatch, tmp_path):
    client, meta = uploaded
    log_id = meta["id"]
    video = tmp_path / "abc.mp4"
    video.write_bytes(b"x" * 200_000)
    counter = {"t": [0.0], "ctr": [0.0]}
    looked_up, built_with = [], []

    def render(job, progress=None, cancel=None):
        with open(job.out_path, "wb") as f:
            f.write(b"x" * 5000)
    real_files = replay_mod.Replay.report_files

    def report_files(entry, flux=None):
        built_with.append(flux)
        return real_files(entry, None)
    monkeypatch.setattr(replay_mod.core, "render", render)
    monkeypatch.setattr(replay_mod.core, "download_youtube", lambda url, progress=None: str(video))
    monkeypatch.setattr(replay_mod.core, "detect_red_left", lambda v: None)
    monkeypatch.setattr(replay_mod.core, "cached_flux", lambda ml, v, off, red_left: looked_up.append((v, off)) or counter)
    monkeypatch.setattr(replay_mod.Replay, "report_files", staticmethod(report_files))
    client.patch(f"/api/logs/{log_id}", json={"youtube_url": "https://youtu.be/aaaaaaaaaaa", "offset": 12.5})
    app.state.pipeline.run_now(log_id)                              # the patch queued a rebuild: before any render, no counter
    assert built_with[-1] is None
    assert client.post(f"/api/logs/{log_id}/render", json={"with_video": True}).status_code == 200
    app.state.renders.run_now(log_id)
    assert log_id in app.state.pipeline._waiting, "the finished render queues a report rebuild"
    app.state.pipeline.run_now(log_id)
    assert looked_up[-1] == (str(video), 12.5) and built_with[-1] is counter
    assert client.get(f"/api/logs/{log_id}").json()["report"]["status"] == "ready"


def test_a_render_without_the_box_ticked_has_no_video(uploaded, app, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]
    seen = {}

    def render(job, progress=None, cancel=None):
        seen["video"] = job.video
        with open(job.out_path, "wb") as f:
            f.write(b"x" * 5000)
    monkeypatch.setattr(replay_mod.core, "render", render)
    client.patch(f"/api/logs/{log_id}", json={"youtube_url": "https://youtu.be/aaaaaaaaaaa"})
    assert client.post(f"/api/logs/{log_id}/render").status_code == 200        # no body at all
    app.state.renders.run_now(log_id)
    assert seen["video"] is None


def test_a_refused_download_says_why(uploaded, app, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]

    def refused(url, progress=None):
        raise RuntimeError("Sign in to confirm you are not a bot" + chr(10) * 2 + "Try updating yt-dlp: pip install -U yt-dlp")
    monkeypatch.setattr(replay_mod.core, "download_youtube", refused)
    client.patch(f"/api/logs/{log_id}", json={"youtube_url": "https://youtu.be/aaaaaaaaaaa"})
    client.post(f"/api/logs/{log_id}/render", json={"with_video": True})
    with pytest.raises(RuntimeError) as e:
        app.state.renders.run_now(log_id)
    assert "could not download the match video" in str(e.value) and "pip" not in str(e.value)


# ------------------------------------------------------------------------------------------------------------------ the archive
def _upload(client, name, volts):
    r = client.post("/api/upload", files={"log": (name, make_wpilog(volts=volts), "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


def test_archive_lists_the_newest_log_first(client):
    old = _upload(client, "WPILIB_20261010_093000_CAEL_Q3.wpilog", 12.1)
    new = _upload(client, "WPILIB_20261011_204810_CAEL_Q20.wpilog", 12.2)
    mid = _upload(client, "WPILIB_20261010_171500_CAEL_Q9.wpilog", 12.3)
    rows = client.get("/api/logs").json()
    assert [r["id"] for r in rows] == [new["id"], mid["id"], old["id"]]
    assert rows[0]["log_time"] == "2026-10-11 20:48:10"
    assert {"report_ready", "hoot_files", "console_files"} <= set(rows[0])


# ------------------------------------------------------------------------------------------------------------------ hoot + console files
class FakeHoot:
    offset, devices = 0.125, ["TalonFX-21", "TalonFX-23"]


def _fake_hoot(monkeypatch, fail=None):
    def convert(paths, robot_log, bin_dir=None):
        if fail:
            raise fail
        return ["/cache/fake_1.wpilog"], FakeHoot(), ["the hoot was not closed cleanly"]
    monkeypatch.setattr(replay_mod, "convert_hoots", convert)
    monkeypatch.setattr(replay_mod.hoot_mod, "load_many", lambda wpilogs, robot_log, warnings=None: None)   # the dashboard just runs without it


def test_hoot_and_console_files_are_attached_and_processed(uploaded, app, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]
    _fake_hoot(monkeypatch)
    r = client.post(f"/api/logs/{log_id}/attach", files=[("files", ("CAEL_Q20_2026-10-11.hoot", b"hoot-bytes", "application/octet-stream")),
                                                        ("files", ("console_2026-10-11T20-40-00Z.log", b"0.001 2026-10-11T20:40:00.000Z O hello\n", "text/plain"))])
    assert r.status_code == 200, r.text
    assert r.json()["hoot_files"] == ["CAEL_Q20_2026-10-11.hoot"] and r.json()["console_files"] == ["console_2026-10-11T20-40-00Z.log"]
    app.state.pipeline.run_now(log_id)
    got = client.get(f"/api/logs/{log_id}").json()
    assert got["hoot"]["status"] == "ready" and got["hoot"]["offset"] == 0.125 and got["hoot"]["warnings"]
    assert "converted" not in got["hoot"], "a server path must not reach the browser"
    assert got["report_ready"] is True and got["report"]["status"] == "ready" and got["report"]["console"] is True
    assert client.get(f"/report/{log_id}").status_code == 200


def test_a_hoot_that_cannot_be_converted_says_why_and_the_report_still_comes(uploaded, app, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]
    _fake_hoot(monkeypatch, fail=RuntimeError("owlet did not produce a log:\nunsupported version"))
    client.post(f"/api/logs/{log_id}/attach", files=[("files", ("a.hoot", b"x" * 100, "application/octet-stream"))])
    app.state.pipeline.run_now(log_id)
    got = client.get(f"/api/logs/{log_id}").json()
    assert got["hoot"]["status"] == "failed" and "owlet did not produce a log" in got["hoot"]["error"]
    assert got["report_ready"] is True


def test_attach_only_takes_hoot_and_console_files(uploaded):
    client, meta = uploaded
    r = client.post(f"/api/logs/{meta['id']}/attach", files=[("files", ("other.wpilog", make_wpilog(), "application/octet-stream"))])
    assert r.status_code == 400
    r = client.post(f"/api/logs/{meta['id']}/attach", files=[("files", ("notes.txt", b"hello", "text/plain"))])
    assert r.status_code == 400
    r = client.post(f"/api/logs/{meta['id']}/attach", files=[("files", ("empty.hoot", b"", "application/octet-stream"))])
    assert r.status_code == 400 and "empty" in r.json()["detail"]
    assert client.post("/api/logs/0000000000000000/attach", files=[("files", ("a.hoot", b"x", "application/octet-stream"))]).status_code == 404


def test_the_pipeline_makes_the_report_and_queues_the_mp4(tmp_path, wpilog_bytes):
    s = Settings(data_dir=tmp_path, allow_no_auth=True, auto_render=True)
    app = create_app(s, start_worker=False)
    c = TestClient(app)
    log_id = c.post("/api/upload", files={"log": ("WPILIB_20261011_204810_CAEL_E2.wpilog", wpilog_bytes, "application/octet-stream")}).json()["id"]
    assert c.get(f"/api/logs/{log_id}").json()["report_ready"] is False
    app.state.pipeline.run_now(log_id)
    got = c.get(f"/api/logs/{log_id}").json()
    assert got["report_ready"] is True
    assert got["mp4"]["status"] == "queued", "AUTO_RENDER queues the dashboard video"


# ------------------------------------------------------------------------------------------------------------------ admin: deleting bad data
def _admin_client(tmp_path):
    def verifier(token):
        return {"admin-token": "Mentor@Example.org", "member-token": "student@example.org"}[token]
    s = Settings(data_dir=tmp_path, cf_team_domain="team", cf_aud="aud", admin_emails="mentor@example.org, other@example.org")
    app = create_app(s, auth_verifier=verifier, start_worker=False)
    return app, TestClient(app)


def test_only_admins_may_delete(tmp_path, wpilog_bytes):
    app, c = _admin_client(tmp_path)
    admin, member = {"Cf-Access-Jwt-Assertion": "admin-token"}, {"Cf-Access-Jwt-Assertion": "member-token"}
    assert c.get("/api/me", headers=admin).json() == {"user": "Mentor@Example.org", "admin": True, "name": "mentor"}, "the email match ignores case"
    assert c.get("/api/me", headers=member).json()["admin"] is False
    log_id = c.post("/api/upload", headers=member, files={"log": ("WPILIB_20261011_204810_CAEL_E2.wpilog", wpilog_bytes, "application/octet-stream")}).json()["id"]
    assert c.get(f"/api/logs/{log_id}", headers=member).json()["tier"] == "practice", "a student's upload is practice"
    assert c.patch(f"/api/logs/{log_id}", headers=member, json={"tier": "important"}).status_code == 403, "only an admin promotes"
    assert c.patch(f"/api/logs/{log_id}", headers=admin, json={"tier": "important"}).json()["tier"] == "important"
    for path in ("", "/video", "/report", "/hoot", "/console"):
        assert c.delete(f"/api/logs/{log_id}{path}", headers=member).status_code == 403, "a member cannot delete " + (path or "the log")
        assert c.delete(f"/api/logs/{log_id}{path}").status_code == 401
    assert c.get(f"/api/logs/{log_id}", headers=member).status_code == 200, "nothing was deleted"
    assert c.delete(f"/api/logs/{log_id}", headers=admin).status_code == 200
    assert c.get(f"/api/logs/{log_id}", headers=admin).status_code == 404


def test_an_admin_can_remove_each_kind_of_processed_data(uploaded, app, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]
    _fake_hoot(monkeypatch)
    _fake_render(replay_mod.core, monkeypatch)
    client.post(f"/api/logs/{log_id}/attach", files=[("files", ("a.hoot", b"x" * 50, "application/octet-stream")),
                                                    ("files", ("console_x.log", b"0.001 2026-10-11T20:40:00.000Z O hi\n", "text/plain"))])
    app.state.pipeline.run_now(log_id)
    client.post(f"/api/logs/{log_id}/render")
    app.state.renders.run_now(log_id)
    got = client.get(f"/api/logs/{log_id}").json()
    assert got["mp4"]["status"] == "ready" and got["report_ready"] and got["hoot"]["status"] == "ready"

    assert client.delete(f"/api/logs/{log_id}/video").status_code == 200
    assert client.get(f"/api/logs/{log_id}/video").status_code == 404
    assert client.get(f"/api/logs/{log_id}").json()["mp4"]["status"] == "none"
    assert client.post(f"/api/logs/{log_id}/render").status_code == 200, "a deleted render can be made again"

    assert client.delete(f"/api/logs/{log_id}/report").status_code == 200
    assert client.get(f"/api/logs/{log_id}").json()["report_ready"] is False

    assert client.delete(f"/api/logs/{log_id}/hoot").status_code == 200
    got = client.get(f"/api/logs/{log_id}").json()
    assert got["hoot_files"] == [] and got["hoot"]["status"] == "none"
    assert client.delete(f"/api/logs/{log_id}/console").status_code == 200
    assert client.get(f"/api/logs/{log_id}").json()["console_files"] == []
    app.state.pipeline.run_now(log_id)
    assert client.get(f"/api/logs/{log_id}").json()["report_ready"] is True, "the report is rebuilt from what is left"

    assert client.delete(f"/api/logs/{log_id}").status_code == 200
    assert client.get("/api/logs").json() == []


def test_cancel_does_not_poison_the_next_render(uploaded, app, monkeypatch):
    client, meta = uploaded
    _fake_render(replay_mod.core, monkeypatch)
    client.delete(f"/api/logs/{meta['id']}/render")                   # nothing is rendering: must be a no-op
    client.post(f"/api/logs/{meta['id']}/render")
    app.state.renders.run_now(meta["id"])
    assert client.get(f"/api/logs/{meta['id']}/render").json()["status"] == "ready"


# ------------------------------------------------------------------------------------------------------------------ owlet download
def test_owlet_download_is_checked_and_not_repeated(tmp_path, monkeypatch):
    import hashlib
    from scope_web import owlet
    monkeypatch.setattr(owlet, "platform_key", lambda: "linuxx86-64")
    binary = b"\x7fELF-pretend-owlet"
    index = {"JsonVersion": "1.0.0.0", "ChannelCompliancy": [{"Compliancy": 19, "Name": "2026"}, {"Compliancy": 13, "Name": "2025"}],
             "Tools": [{"Name": "owlet", "Items": [
                 {"Version": "26.1.0", "Compliancy": 19, "Urls": {"linuxx86-64": "https://x/owlet-26.1.0", "linuxx86-64-sha1": hashlib.sha1(binary).hexdigest()}},
                 {"Version": "26.2.0", "Compliancy": 19, "Urls": {"linuxx86-64": "https://x/owlet-26.2.0", "linuxx86-64-sha1": hashlib.sha1(binary).hexdigest()}},
                 {"Version": "25.0.0", "Compliancy": 13, "Urls": {"linuxx86-64": "https://x/owlet-25", "linuxx86-64-sha1": hashlib.sha1(binary).hexdigest()}}]}]}
    calls = []

    def fetch(url, timeout=60.0):
        calls.append(url)
        return json.dumps(index).encode() if url == owlet.INDEX_URL else binary
    have = owlet.ensure_owlets(tmp_path / "bin", fetch=fetch, force=True)
    assert [p.name for p in have] == ["owlet-26.2.0-C19"], "the newest build of each wanted compliancy; the 2025 one is below the minimum"
    assert calls == [owlet.INDEX_URL, "https://x/owlet-26.2.0"]
    owlet.ensure_owlets(tmp_path / "bin", fetch=fetch, force=True)
    assert calls.count("https://x/owlet-26.2.0") == 1, "a copy with the right checksum is not downloaded again"
    index["Tools"][0]["Items"][1]["Urls"]["linuxx86-64-sha1"] = "0" * 40
    (tmp_path / "bin" / "owlet-26.2.0-C19").unlink()
    with pytest.raises(RuntimeError, match="checksum"):
        owlet.ensure_owlets(tmp_path / "bin", fetch=fetch, force=True)
    broken = lambda url, timeout=60.0: (_ for _ in ()).throw(OSError("offline"))      # noqa: E731
    with pytest.raises(RuntimeError, match="no owlet is installed"):
        owlet.ensure_owlets(tmp_path / "empty", fetch=broken, force=True)


# ------------------------------------------------------------------------------------------------------------------ what kind of log, and when
def test_times_are_shown_in_los_angeles():
    assert replay_mod.local_time(1791751690) == "2026-10-11 13:48 PDT"          # summer time
    assert replay_mod.local_time(1796083200) == "2026-11-30 16:00 PST"          # winter time
    assert replay_mod.local_time(None) == ""
    assert replay_mod.stamp_epoch("WPILIB_20261011_204810_CAEL_E2.wpilog") == 1791751690
    assert replay_mod.stamp_epoch("WPILIB_TBD_530c403f.wpilog") is None


class _ML:
    def __init__(self, mt=0, n=0, code="", replay=0):
        self.match_type, self.match_number, self.event_code, self.replay = mt, n, code, replay
        self.t_ref, self.t_first, self.t_last = 100.0, 0.0, 400.0


@pytest.mark.parametrize("mt,n,replay,kind,info", [
    (2, 13, 0, "qual", "Qualification 13"), (2, 13, 2, "qual", "Qualification 13 (replay 2)"), (3, 4, 0, "playoff", "Playoff match 4"),
    (3, 15, 0, "playoff", "Finals match 2"), (1, 3, 0, "practice-match", "Practice match 3"), (0, 0, 0, "drive", "Practice drive")])
def test_kinds_of_log(mt, n, replay, kind, info):
    d = replay_mod.describe(_ML(mt, n, "CAEL", replay), None, 1791751690.0)
    assert d["kind"] == kind and d["match_info"] == info
    assert d["log_local"] == "2026-10-11 13:48 PDT"


def test_event_names_and_the_shop():
    d = replay_mod.describe(_ML(2, 13, "CAEL"), None, 1791751690.0)
    assert d["match_full"] == "SoCal Showdown 2026 · Qualification 13"
    shop = replay_mod.describe(_ML(), None, 1791751690.0)
    assert shop["event_label"] == "" and shop["match_full"] == "Practice drive"


def test_a_robot_with_no_clock_does_not_invent_a_time():
    ml = _ML(2, 1, "CAEL")
    assert replay_mod.describe(ml, 5.0, None)["log_utc"] is None, "boot-relative zero: nothing usable"
    assert replay_mod.describe(ml, None, None)["log_local"] == ""


def test_the_archive_says_what_each_log_is(client):
    comp = _upload(client, "WPILIB_20261011_204810_CAEL_Q13.wpilog", 12.2)
    shop = _upload(client, "WPILIB_20261012_010000.wpilog", 12.4)
    rows = {r["id"]: r for r in client.get("/api/logs").json()}
    assert rows[comp["id"]]["match_full"] == "SoCal Showdown 2026 · Qualification 13" and rows[comp["id"]]["kind"] == "qual"
    assert rows[comp["id"]]["log_local"] == "2026-10-11 13:48 PDT"
    assert rows[shop["id"]]["kind"] == "drive" and rows[shop["id"]]["match_info"] == "Practice drive"
    assert rows[shop["id"]]["log_local"] == "2026-10-11 18:00 PDT"
    assert rows[shop["id"]]["title"] == "2429 · Practice drive · 2026-10-11 18:00 PDT"
    assert [r["id"] for r in client.get("/api/logs").json()][0] == shop["id"], "the shop drive is the newest"


def test_logs_from_before_the_archive_described_them_are_filled_in(uploaded, app):
    client, meta = uploaded
    old = {k: v for k, v in app.state.store.get(meta["id"]).items() if k not in ("kind", "match_info", "match_full", "event_label", "log_utc", "when_utc", "log_local", "when_local", "log_len")}
    app.state.store.put(meta["id"], old)
    assert "match_info" not in client.get(f"/api/logs/{meta['id']}").json()
    app.state.pipeline.run_now(meta["id"])
    got = client.get(f"/api/logs/{meta['id']}").json()
    assert got["match_info"] and got["log_local"] and got["title"] == meta["title"], "the person's title is left alone"


# ------------------------------------------------------------------------------------------------------------------ files that arrive without their log
def test_a_hoot_dropped_alone_finds_its_match_by_name(client, monkeypatch):
    q13 = _upload(client, "WPILIB_20261011_204810_CAEL_Q13.wpilog", 12.2)
    q14 = _upload(client, "WPILIB_20261011_212000_CAEL_Q14.wpilog", 12.3)
    r = client.post("/api/attach", files=[("files", ("CAEL_Q13_2026-10-11_13-48-00.hoot", b"hoot", "application/octet-stream"))])
    assert r.status_code == 200, r.text
    res = r.json()["results"][0]
    assert [m["id"] for m in res["matches"]] == [q13["id"]] and not res["why"]
    assert client.get(f"/api/logs/{q13['id']}").json()["hoot_files"] == ["CAEL_Q13_2026-10-11_13-48-00.hoot"]
    assert client.get(f"/api/logs/{q14['id']}").json()["hoot_files"] == [], "the other match is left alone"
    lost = client.post("/api/attach", files=[("files", ("CAEL_Q99.hoot", b"hoot", "application/octet-stream"))]).json()["results"][0]
    assert lost["matches"] == [] and "wpilog" in lost["why"]
    anon = client.post("/api/attach", files=[("files", ("whatever.hoot", b"hoot", "application/octet-stream"))]).json()["results"][0]
    assert anon["matches"] == [] and "CAEL_Q13" in anon["why"], "a name with no match in it says what is needed"


def test_a_console_log_dropped_alone_goes_to_the_logs_of_that_boot(client):
    a = _upload(client, "WPILIB_20261011_204810_CAEL_Q13.wpilog", 12.2)
    b = _upload(client, "WPILIB_20261011_204930_CAEL_Q14.wpilog", 12.3)         # the same boot, a minute later
    far = _upload(client, "WPILIB_20261012_010000.wpilog", 12.4)                # another day
    line = b"0.001 2026-10-11T20:48:10.000Z O robot code started\n"
    res = client.post("/api/attach", files=[("files", ("console_2026-10-11.log", line, "text/plain"))]).json()["results"][0]
    assert {m["id"] for m in res["matches"]} == {a["id"], b["id"]}, "a console file covers a whole boot, so every log from it gets it"
    assert client.get(f"/api/logs/{far['id']}").json()["console_files"] == []
    other = client.post("/api/attach", files=[("files", ("console_x.log", b"0.001 2026-03-01T10:00:00.000Z O hi\n", "text/plain"))]).json()["results"][0]
    assert other["matches"] == [] and "same robot boot" in other["why"]
    nostamp = client.post("/api/attach", files=[("files", ("console_y.log", b"no stamps here\n", "text/plain"))]).json()["results"][0]
    assert nostamp["matches"] == [] and "no clock stamps" in nostamp["why"]
    assert client.post("/api/attach", files=[("files", ("x.wpilog", make_wpilog(), "application/octet-stream"))]).status_code == 400


def test_pages_name_the_version_of_their_scripts(client):
    html = client.get("/").text
    assert '/static/index.js?v=' in html and '/static/app.css?v=' in html
    assert client.get("/static/index.js?v=123").status_code == 200, "a version in the address still finds the file"


# ------------------------------------------------------------------------------------------------------------------ memory: one heavy job at a time
def test_hoot_conversion_and_rendering_never_overlap(uploaded, app, monkeypatch):
    import threading
    import time
    client, meta = uploaded
    log_id = meta["id"]
    active, peak, guard = [0], [0], threading.Lock()

    def busy():
        with guard:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.3)
        with guard:
            active[0] -= 1

    def convert(paths, robot_log, bin_dir=None):
        busy()
        return ["/cache/x.wpilog"], FakeHoot(), []

    def render(job, progress=None, cancel=None):
        busy()
        with open(job.out_path, "wb") as f:
            f.write(b"x" * 5000)
    monkeypatch.setattr(replay_mod, "convert_hoots", convert)
    monkeypatch.setattr(replay_mod.core, "render", render)
    client.post(f"/api/logs/{log_id}/attach", files=[("files", ("a.hoot", b"x" * 50, "application/octet-stream"))])
    client.post(f"/api/logs/{log_id}/render")
    jobs = [threading.Thread(target=app.state.pipeline._hoot, args=(log_id, app.state.store.log_path(log_id))),
            threading.Thread(target=app.state.renders.run_now, args=(log_id,))]
    for j in jobs:
        j.start()
    for j in jobs:
        j.join()
    assert peak[0] == 1, "owlet (about 2 GB) and ffmpeg must not run together inside the container's memory limit"
    assert app.state.renders.heavy is app.state.pipeline.heavy


# ------------------------------------------------------------------------------------------------------------------ auto-sync with the YouTube video
class _Match:
    """As much of core.MatchLog as webcast.sync_video reads: when autonomous ran (it tells the arrow finder how long they stay lit)."""
    auto_start, auto_end = 0.0, 20.0


_MATCH = _Match()


def _fake_sync_inputs(monkeypatch, sound, clock, arrows, sure=True):
    """The three things webcast.sync_video combines: the sound (offset, confidence, ratio), the clock readings and the first lit arrows.
    sure: the lit stretch lasted as long as autonomous and then went dark (arrows.find_start's own check)."""
    monkeypatch.setattr(replay_mod.core, "auto_sync",
                        lambda video, ml, search=None, progress=None: (sound[0], sound[1], {"peaks": [(sound[0],)], "ratio": sound[2]}))
    monkeypatch.setattr(replay_mod.webcast_mod, "clock_starts", lambda video, ml=None, lo=0.0, hi=1e9, progress=None: list(clock))
    monkeypatch.setattr(replay_mod.arrows_mod, "find_start",
                        lambda video, estimate=None, window=10.0, auto_s=None, progress=None:
                        None if arrows is None else {"time": arrows, "lit_s": 33.0, "coarse": False, "sure": sure})


def _match_log(app, meta):
    """The synthetic log has no Driver Station enable; mark it as a match for the API's check."""
    app.state.store.patch_internal(meta["id"], has_match=True)


def test_auto_sync_sets_the_offset_from_the_picture(uploaded, app, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]
    seen = {}
    monkeypatch.setattr(replay_mod.core, "download_youtube", lambda url, progress=None: seen.setdefault("video", "/cache/abc.mp4"))
    _fake_sync_inputs(monkeypatch, sound=(5.0, 7.2, 1.3), clock=[33.25], arrows=None)
    r = client.post(f"/api/logs/{log_id}/sync")
    assert r.status_code == 400 and "YouTube link" in r.json()["detail"], "nothing to sync without a video"
    client.patch(f"/api/logs/{log_id}", json={"youtube_url": "https://youtu.be/aaaaaaaaaaa"})
    r = client.post(f"/api/logs/{log_id}/sync")
    assert r.status_code == 400 and "no match start" in r.json()["detail"], "a log with no autonomous has nothing to line up"
    _match_log(app, meta)
    assert client.post(f"/api/logs/{log_id}/sync").status_code == 200
    app.state.syncs.run_now(log_id)
    st = client.get(f"/api/logs/{log_id}/sync").json()
    assert st["status"] == "done" and st["offset"] == 33.25 and st["picture"] is True and st["quality"] == "good"
    assert st["message"] == "synced to the match clock in the picture (the sound said 5.0 s)"
    assert client.get(f"/api/logs/{log_id}").json()["offset"] == 33.25, "the result is saved as the offset"
    assert seen["video"] == "/cache/abc.mp4"


def test_auto_sync_says_when_it_only_has_the_sound(uploaded, app, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]
    monkeypatch.setattr(replay_mod.core, "download_youtube", lambda url, progress=None: "/cache/abc.mp4")
    _fake_sync_inputs(monkeypatch, sound=(12.0, 3.1, 1.0), clock=[], arrows=None)
    client.patch(f"/api/logs/{log_id}", json={"youtube_url": "https://youtu.be/aaaaaaaaaaa"})
    _match_log(app, meta)
    client.post(f"/api/logs/{log_id}/sync")
    app.state.syncs.run_now(log_id)
    st = client.get(f"/api/logs/{log_id}/sync").json()
    assert st["quality"].startswith("LOW") and "sound only" in st["message"] and "3.1" in st["message"]


def test_a_refused_download_fails_the_sync_with_the_reason(uploaded, app, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]

    def refused(url, progress=None):
        raise RuntimeError("Sign in to confirm you are not a bot" + chr(10) + "advice for the desktop app")
    monkeypatch.setattr(replay_mod.core, "download_youtube", refused)
    client.patch(f"/api/logs/{log_id}", json={"youtube_url": "https://youtu.be/aaaaaaaaaaa", "offset": 4.0})
    _match_log(app, meta)
    client.post(f"/api/logs/{log_id}/sync")
    with pytest.raises(RuntimeError, match="could not download the match video"):
        app.state.syncs.run_now(log_id)
    assert client.get(f"/api/logs/{log_id}").json()["offset"] == 4.0, "a failed sync leaves the offset alone"


def test_the_sync_takes_its_turn_with_the_other_heavy_jobs(app):
    assert app.state.syncs.heavy is app.state.renders.heavy is app.state.pipeline.heavy


# ------------------------------------------------------------------------------------------------------------------ the lit hub arrows
YELLOW = (0, 230, 255)        # BGR


def _video(path, lit_from, lit_to, seconds=14, fps=30, left=(40, 22), right=(268, 22), size=(320, 180), only=None, arrow=(14, 16)):
    """A grey 'broadcast' with the two yellow arrows lit between lit_from and lit_to (seconds); `only` lights just one of them."""
    import cv2
    import numpy as np
    w, h = size
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for i in range(seconds * fps):
        t = i / fps
        f = np.full((h, w, 3), (70, 70, 70), np.uint8)
        cv2.rectangle(f, (110, 15), (210, 40), (40, 40, 200), -1)                # a score box: red, not yellow
        if lit_from <= t < lit_to:
            for side, (x, y) in (("l", left), ("r", right)):
                if only in (None, side):
                    cv2.rectangle(f, (x, y), (x + arrow[0] - 1, y + arrow[1] - 1), YELLOW, -1)
        out.write(f)
    out.release()
    return path


def test_arrows_give_the_start_of_the_match(tmp_path):
    arrows = replay_mod.arrows_mod
    v = _video(tmp_path / "m.mp4", 4.0, 14.0)
    for guess in (None, 5.5, 2.0):
        got = arrows.find_start(v, estimate=guess)
        assert got is not None and abs(got["time"] - 4.0) <= 1 / 30 + 1e-6, f"guess {guess}: {got}"
        assert got["lit_s"] >= 9.0
    assert arrows.find_start(v, estimate=None)["coarse"] is True


def test_arrows_are_found_wherever_the_event_puts_them(tmp_path):
    arrows = replay_mod.arrows_mod
    v = _video(tmp_path / "other.mp4", 6.0, 14.0, left=(60, 8), right=(250, 8), arrow=(10, 12))        # higher, further in and smaller: another broadcast
    assert abs(arrows.find_start(v)["time"] - 6.0) <= 1 / 30 + 1e-6


def test_one_arrow_or_a_short_flash_is_not_the_start(tmp_path):
    arrows = replay_mod.arrows_mod
    assert arrows.find_start(_video(tmp_path / "one.mp4", 3.0, 14.0, only="l")) is None, "both arrows must be lit"
    assert arrows.find_start(_video(tmp_path / "flash.mp4", 3.0, 5.0)) is None, "yellow for two seconds is not the autonomous period"
    assert arrows.find_start(_video(tmp_path / "none.mp4", 99.0, 100.0)) is None
    assert arrows.find_start(tmp_path / "missing.mp4") is None


def test_the_arrows_confirm_or_replace_the_match_clock():
    resolve_sync = replay_mod.webcast_mod.resolve_sync
    picture = {"picture": True, "sound_off": 5.1}
    off, q, text, arrow = resolve_sync(33.30, 7.0, picture, 33.285)          # the arrows lit 0.04 s before the clock's answer + latency
    assert abs(off - 33.26) < 1e-9 and q == "good" and "agree" in text and arrow == off, "they agree: the frame-exact arrows are used"
    off, q, text, arrow = resolve_sync(33.30, 7.0, picture, 32.75)
    assert off == 33.30, "the clock reading is kept when the arrows disagree (events differ in how the two are tied)"
    assert "hub arrows say 32.73 s" in text and "earlier" in text
    off, q, text, arrow = resolve_sync(33.30, 7.0, picture, None)
    assert off == 33.30 and text == "synced to the match clock in the picture (the sound said 5.1 s)" and arrow is None
    off, q, text, arrow = resolve_sync(12.0, 3.0, {"picture": False, "ratio": 1.0}, 12.6)
    assert abs(off - 12.575) < 1e-9 and q == "good" and "clock was not readable" in text, "no clock: the arrows beat the sound alone"
    off, q, text, arrow = resolve_sync(12.0, 3.0, {"picture": False, "ratio": 1.0}, None)
    assert off == 12.0 and q.startswith("LOW") and "sound only" in text


def test_sync_video_uses_the_arrows_when_the_clock_cannot_be_read(monkeypatch):
    """Q27's TBA video: it starts 1.35 s before the match, so the clock reader finds nothing; the sound alone said 0.34 s (a second early)."""
    sync = replay_mod.webcast_mod.sync_video
    _fake_sync_inputs(monkeypatch, sound=(0.34, 4.1, 1.0), clock=[], arrows=1.35)
    off, conf, det = sync("v.mp4", _MATCH)
    assert abs(off - 1.325) < 1e-9 and det["arrows"] and det["picture"] is False
    assert "hub arrows" in det["text"] and det["quality"] == "good"
    assert conf > 6 and det["ratio"] > 1.15, "the batch export counts this as a good sync, not a weak one"


def test_arrows_that_do_not_look_like_autonomous_do_not_replace_the_sound(monkeypatch):
    """No readable clock, and the lit stretch is not autonomous-long-then-dark (it could be the transition or endgame re-lighting):
    the sound's answer is kept and it is not called good."""
    sync = replay_mod.webcast_mod.sync_video
    _fake_sync_inputs(monkeypatch, sound=(0.34, 4.1, 1.0), clock=[], arrows=23.9, sure=False)
    off, conf, det = sync("v.mp4", _MATCH)
    assert abs(off - 0.34) < 1e-9 and det["quality"] != "good" and det["arrows"] is False


def test_sync_video_confirms_the_clock_with_the_arrows_or_keeps_the_clock(monkeypatch):
    sync = replay_mod.webcast_mod.sync_video
    _fake_sync_inputs(monkeypatch, sound=(5.0, 6.0, 1.2), clock=[5.167], arrows=5.19)
    off, conf, det = sync("v.mp4", _MATCH)
    assert abs(off - 5.165) < 1e-9 and "agree" in det["text"]
    _fake_sync_inputs(monkeypatch, sound=(5.0, 6.0, 1.2), clock=[5.167], arrows=4.625)
    off, conf, det = sync("v.mp4", _MATCH)
    assert off == 5.167 and "hub arrows say 4.60 s" in det["text"] and det["arrow_offset"] is not None, "disagreement: the clock stays"
    _fake_sync_inputs(monkeypatch, sound=(5.0, 6.0, 1.2), clock=[5.167], arrows=None)
    off, conf, det = sync("v.mp4", _MATCH)
    assert off == 5.167 and det["arrows"] is False and det["text"].startswith("synced to the match clock")
    _fake_sync_inputs(monkeypatch, sound=(7.0, 3.0, 1.0), clock=[], arrows=None)
    off, conf, det = sync("v.mp4", _MATCH)
    assert off == 7.0 and det["quality"].startswith("LOW") and conf == 3.0


# ------------------------------------------------------------------------------------------------------------------ tiers + clip
H_ADMIN, H_MEMBER = {"Cf-Access-Jwt-Assertion": "admin-token"}, {"Cf-Access-Jwt-Assertion": "member-token"}


def _post_log(c, headers, wpilog_bytes, **data):
    return c.post("/api/upload", headers=headers, data=data,
                  files={"log": ("WPILIB_20261011_204810_CAEL_E2.wpilog", wpilog_bytes, "application/octet-stream")}).json()


def test_students_may_delete_and_rebuild_practice_logs_only(tmp_path, wpilog_bytes):
    app, c = _admin_client(tmp_path)
    practice = _post_log(c, H_MEMBER, wpilog_bytes)["id"]
    assert c.post(f"/api/logs/{practice}/reprocess", headers=H_MEMBER).status_code == 200
    assert c.post(f"/api/logs/{practice}/render", headers=H_MEMBER).status_code == 200
    assert c.delete(f"/api/logs/{practice}", headers=H_MEMBER).status_code == 200

    important = _post_log(c, H_ADMIN, wpilog_bytes, tier="important")
    assert important["tier"] == "important" and important["created"]
    iid = important["id"]
    for call in (lambda: c.post(f"/api/logs/{iid}/reprocess", headers=H_MEMBER), lambda: c.post(f"/api/logs/{iid}/render", headers=H_MEMBER),
                 lambda: c.patch(f"/api/logs/{iid}", headers=H_MEMBER, json={"title": "x"}), lambda: c.delete(f"/api/logs/{iid}", headers=H_MEMBER),
                 lambda: c.post(f"/api/logs/{iid}/attach", headers=H_MEMBER, files=[("files", ("a.hoot", b"x" * 9, "application/octet-stream"))])):
        assert call().status_code == 403
    assert c.get(f"/api/logs/{iid}", headers=H_MEMBER).status_code == 200, "anyone can still look at it"
    # the same file uploaded again by a student, with an extra, must not touch the important log
    r = c.post("/api/upload", headers=H_MEMBER, files=[("log", ("a.wpilog", wpilog_bytes, "application/octet-stream")),
                                                       ("hoot", ("a.hoot", b"x" * 9, "application/octet-stream"))])
    assert r.status_code == 403
    assert c.patch(f"/api/logs/{iid}", headers=H_ADMIN, json={"tier": "practice"}).json()["tier"] == "practice"
    assert c.delete(f"/api/logs/{iid}", headers=H_MEMBER).status_code == 200, "demoted, so a student may delete it"


def test_a_student_cannot_file_an_upload_as_important(tmp_path, wpilog_bytes):
    app, c = _admin_client(tmp_path)
    assert _post_log(c, H_MEMBER, wpilog_bytes, tier="important")["tier"] == "practice"


def test_a_log_from_before_tiers_is_important(tmp_path, wpilog_bytes):
    app, c = _admin_client(tmp_path)
    lid = _post_log(c, H_ADMIN, wpilog_bytes)["id"]
    meta = app.state.store.get(lid)
    meta.pop("tier")
    app.state.store.put(lid, meta)
    assert c.get(f"/api/logs/{lid}", headers=H_MEMBER).json()["tier"] == "important"
    assert c.delete(f"/api/logs/{lid}", headers=H_MEMBER).status_code == 403


def test_admin_clip_upload(tmp_path, wpilog_bytes):
    app, c = _admin_client(tmp_path)
    lid = _post_log(c, H_MEMBER, wpilog_bytes)["id"]
    mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
    files = {"clip": ("Q13.mp4", mp4, "video/mp4")}
    assert c.post(f"/api/logs/{lid}/clip", headers=H_MEMBER, files=files).status_code == 403
    assert c.post(f"/api/logs/{lid}/clip", headers=H_ADMIN, files={"clip": ("x.mp4", b"not a video at all", "video/mp4")}).status_code == 400
    got = c.post(f"/api/logs/{lid}/clip", headers=H_ADMIN, files=files, data={"offset": "3.5"}).json()
    assert got["clip_ready"] and got["offset"] == 3.5 and got["clip"]["bytes"] == len(mp4)
    assert c.get(f"/api/logs/{lid}/clip", headers=H_MEMBER).content == mp4
    # a render with the match video no longer needs a YouTube link
    assert c.post(f"/api/logs/{lid}/render", headers=H_MEMBER, json={"with_video": True}).status_code == 200
    assert c.delete(f"/api/logs/{lid}/clip", headers=H_MEMBER).status_code == 403
    assert c.delete(f"/api/logs/{lid}/clip", headers=H_ADMIN).status_code == 200
    assert c.get(f"/api/logs/{lid}/clip", headers=H_ADMIN).status_code == 404


# ------------------------------------------------------------------------------------------------------------------ match13.com
M13 = {"key": "2026test_qm7", "pred": {"redScore": 177.0, "blueScore": 109.0, "winProb": 0.59, "redRp1": 0.5, "redRp2": 0.2, "redRp3": 0.9,
                                       "blueRp1": 0.4, "blueRp2": 0.1, "blueRp3": 0.8},
       "teams": {"2429": {"xpPre": 60.0, "xAutoPre": 10.0, "xTelePre": 40.0, "xEndPre": 10.0}, "294": {"xpPre": 50.0}}}


def _tba_alliances(monkeypatch):
    monkeypatch.setattr(replay_mod.core, "tba_match_key", lambda event, ml: "2026test_qm7")
    monkeypatch.setattr(replay_mod.core, "tba_find_video", lambda key, api: ([], {"red": ["4141", "2429", "3473"], "blue": ["294"]}))


def test_match13_odds_are_fetched_and_split_by_alliance(uploaded, app, settings, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]
    _tba_alliances(monkeypatch)
    seen = {}

    def fake_get(url, key, timeout=15.0):
        seen["url"], seen["key"] = url, key
        return json.dumps(M13).encode()
    monkeypatch.setattr(match13_mod, "_http_get", fake_get)
    assert client.post(f"/api/logs/{log_id}/match13").status_code == 400, "no key configured"
    settings.match13_api_key = "m13_live_secret"
    got = client.post(f"/api/logs/{log_id}/match13").json()
    assert seen == {"url": "https://actions.match13.com/v1/matches/2026test_qm7", "key": "m13_live_secret"}
    assert got["status"] == "ready" and got["red"]["teams"] == ["4141", "2429", "3473"] and got["red"]["win"] == 0.59
    assert abs(got["blue"]["win"] - 0.41) < 1e-9 and got["xp"]["2429"]["xp"] == 60.0
    assert client.get(f"/api/logs/{log_id}").json()["match13"]["status"] == "ready", "kept with the log"
    assert "m13_live_secret" not in client.get(f"/api/logs/{log_id}").text


def test_final_score_comes_from_tba():
    played = json.dumps({"alliances": {"red": {"score": 520}, "blue": {"score": 339}}}).encode()
    assert match13_mod.tba_result("2026test_qm7", "k", lambda url, key: played) == {"red": 520, "blue": 339}
    unplayed = json.dumps({"alliances": {"red": {"score": -1}, "blue": {"score": -1}}}).encode()
    assert match13_mod.tba_result("2026test_qm7", "k", lambda url, key: unplayed) is None
    assert match13_mod.tba_result("2026test_qm7", "", lambda url, key: played) is None, "no TBA key, no result"
    got = match13_mod.normalize(M13, {"red": ["2429"], "blue": []}, "red", {"red": 520, "blue": 339})
    assert got["result"] == {"red": 520, "blue": 339}


def test_match13_failures_are_reported_not_raised(uploaded, settings, monkeypatch):
    client, meta = uploaded
    settings.match13_api_key = "k"
    _tba_alliances(monkeypatch)

    def refused(url, key, timeout=15.0):
        raise urllib.error.HTTPError(url, 401, "no", {}, None)
    monkeypatch.setattr(match13_mod, "_http_get", refused)
    got = client.post(f"/api/logs/{meta['id']}/match13").json()
    assert got["status"] == "failed" and "rejected" in got["message"]

    def missing(url, key, timeout=15.0):
        raise urllib.error.HTTPError(url, 404, "no", {}, None)
    monkeypatch.setattr(match13_mod, "_http_get", missing)
    assert client.post(f"/api/logs/{meta['id']}/match13").json()["status"] == "none"
    monkeypatch.setattr(replay_mod.core, "tba_match_key", lambda event, ml: None)         # a practice match has no key
    assert client.post(f"/api/logs/{meta['id']}/match13").json()["status"] == "none"


def test_report_opens_as_a_one_page_picture_with_a_button_to_the_detailed_one(uploaded, settings):
    client, meta = uploaded
    lid = meta["id"]
    page = client.get(f"/report/{lid}")
    assert page.status_code == 200 and f"/api/logs/{lid}/report.png" in page.text, "the summary shows the picture"
    assert f"/report/{lid}/full" in page.text and "Detailed report" in page.text, "and a button to the detailed report"
    assert "script" not in page.text.lower() and "script-src" not in page.headers["content-security-policy"]
    png = client.get(f"/api/logs/{lid}/report.png")
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG")
    full = client.get(f"/report/{lid}/full")
    assert full.status_code == 200 and "<html" in full.text.lower() and "default-src 'none'" in full.headers["content-security-policy"]
    assert client.delete(f"/api/logs/{lid}/report").status_code == 200
    assert not (settings.data_dir / "reports" / f"{lid}.png").exists(), "deleting the report removes the picture too"
    assert client.get(f"/api/logs/{lid}/report.png").status_code == 200, "and it is made again when asked for"


def test_auto_sync_also_reads_which_side_red_is_on(uploaded, app, monkeypatch):
    """The Daly Division broadcast has blue on the left; the dashboard must follow it, as the desktop app does when it loads a video."""
    client, meta = uploaded
    log_id = meta["id"]
    monkeypatch.setattr(replay_mod.core, "download_youtube", lambda url, progress=None: "/cache/abc.mp4")
    monkeypatch.setattr(replay_mod.core, "detect_red_left", lambda video: False)
    _fake_sync_inputs(monkeypatch, sound=(5.0, 7.2, 1.3), clock=[33.25], arrows=None)
    client.patch(f"/api/logs/{log_id}", json={"youtube_url": "https://youtu.be/aaaaaaaaaaa"})
    _match_log(app, meta)
    assert client.get(f"/api/logs/{log_id}").json()["red_left"] is True
    client.post(f"/api/logs/{log_id}/sync")
    app.state.syncs.run_now(log_id)
    assert client.get(f"/api/logs/{log_id}/sync").json()["red_left"] is False
    assert client.get(f"/api/logs/{log_id}").json()["red_left"] is False
    monkeypatch.setattr(replay_mod.core, "detect_red_left", lambda video: None)           # cannot tell: left as it was
    client.post(f"/api/logs/{log_id}/sync")
    app.state.syncs.run_now(log_id)
    assert client.get(f"/api/logs/{log_id}").json()["red_left"] is False


def test_a_video_found_on_tba_is_synced_by_itself(uploaded, app, settings, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]
    _match_log(app, meta)
    _tba_alliances(monkeypatch)
    monkeypatch.setattr(replay_mod.core, "tba_find_video", lambda key, api: (["https://www.youtube.com/watch?v=aaaaaaaaaaa"], {}))
    queued = []
    monkeypatch.setattr(app.state.syncs, "submit", lambda lid: queued.append(lid))
    client.post(f"/api/logs/{log_id}/tba")
    assert queued == [log_id], "the new link starts an auto-sync"
    client.patch(f"/api/logs/{log_id}", json={"youtube_url": "", "offset": 12.0})
    app.state.store.patch_internal(log_id, youtube_url="")
    client.post(f"/api/logs/{log_id}/tba")
    assert queued == [log_id], "a log that already has an offset is left alone"
    settings.auto_sync = False
    client.patch(f"/api/logs/{log_id}", json={"offset": 0.0})
    app.state.store.patch_internal(log_id, youtube_url="")
    client.post(f"/api/logs/{log_id}/tba")
    assert queued == [log_id], "AUTO_SYNC=0 turns it off"


def test_a_render_with_the_match_video_draws_red_on_the_side_the_broadcast_shows(uploaded, app, monkeypatch):
    """Daly Q13 was synced by hand: the offset was right but the dashboard still had red on the left while the broadcast had blue there."""
    client, meta = uploaded
    log_id = meta["id"]
    seen = []

    def render(job, progress=None, cancel=None):
        seen.append(job.style.red_left)
        open(job.out_path, "wb").write(b"x" * 100)
    monkeypatch.setattr(replay_mod.core, "render", render)
    monkeypatch.setattr(replay_mod.core, "download_youtube", lambda url, progress=None: "/cache/abc.mp4")
    monkeypatch.setattr(replay_mod.core, "detect_red_left", lambda video: False)
    client.patch(f"/api/logs/{log_id}", json={"youtube_url": "https://youtu.be/aaaaaaaaaaa", "offset": 6.3})
    client.post(f"/api/logs/{log_id}/render", json={"with_video": True})
    app.state.renders.run_now(log_id)
    assert seen == [False] and client.get(f"/api/logs/{log_id}").json()["red_left"] is False
    assert client.get(f"/api/logs/{log_id}").json()["offset"] == 6.3, "the hand-set offset is untouched"
    client.post(f"/api/logs/{log_id}/render")                                      # without the video there is nothing to read
    app.state.renders.run_now(log_id)
    assert seen[-1] is False, "the stored side is kept"


def test_a_video_the_server_cannot_decode_is_converted_to_h264(tmp_path, monkeypatch):
    """Daly Q13: YouTube served AV1, the container's OpenCV could not read it, so the clock and arrows were unreadable and the sync fell back to the sound (42.6 s, wrong)."""
    core = replay_mod.core
    v = tmp_path / "abc.mp4"
    v.write_bytes(b"av1" * 50_000)
    state = {"ok": False, "calls": []}
    monkeypatch.setattr(core, "_decodable", lambda p: state["ok"])

    def fake_ff(args, **kw):
        state["calls"].append(args)
        open(args[-1], "wb").write(b"h264" * 50_000)
    monkeypatch.setattr(core, "run_ff", fake_ff)
    assert core.ensure_decodable(str(v)) == str(v) and "libx264" in state["calls"][0]
    assert v.read_bytes().startswith(b"h264"), "converted in place"
    state["ok"], state["calls"] = True, []
    assert core.ensure_decodable(str(v)) == str(v) and state["calls"] == [], "a readable video is left alone"
    state["ok"] = False
    monkeypatch.setattr(core, "run_ff", lambda args, **kw: None)
    with pytest.raises(RuntimeError, match="cannot decode"):
        core.ensure_decodable(str(v))


def test_arrows_already_lit_where_the_search_begins_are_not_the_start(tmp_path):
    """Daly Q13: a wrong sound guess (42.6 s) made the search begin inside the lit stretch and report its first frame (32.6 s) as the start (6.3 s)."""
    arrows = replay_mod.arrows_mod
    v = _video(tmp_path / "late.mp4", 4.0, 18.0, seconds=24)
    got = arrows.find_start(v, estimate=14.0, window=2.0)              # the scan begins at 12.0 s, with the arrows already lit
    assert got is not None and abs(got["time"] - 4.0) <= 1 / 30 + 1e-6 and got["coarse"] is True
    assert abs(arrows.find_start(v, estimate=4.5, window=2.0)["time"] - 4.0) <= 1 / 30 + 1e-6, "a good guess still finds it quickly"


def test_the_servers_copy_of_the_youtube_video_can_be_played_for_a_hand_sync(uploaded, app, monkeypatch, tmp_path):
    client, meta = uploaded
    log_id = meta["id"]
    monkeypatch.setattr(replay_mod.core, "CACHE_DIR", tmp_path / "cache")
    (tmp_path / "cache").mkdir()
    assert client.post(f"/api/logs/{log_id}/source").status_code == 400, "no link, nothing to download"
    client.patch(f"/api/logs/{log_id}", json={"youtube_url": "https://www.youtube.com/watch?v=27yKtqiDUPg"})
    assert client.get(f"/api/logs/{log_id}").json()["source_ready"] is False
    assert client.get(f"/api/logs/{log_id}/source").status_code == 404
    fetched = []
    monkeypatch.setattr(replay_mod.core, "download_youtube", lambda url, progress=None: fetched.append(url) or str(tmp_path / "cache" / "27yKtqiDUPg.mp4"))
    assert client.post(f"/api/logs/{log_id}/source").status_code == 200
    app.state.syncs.run_now(log_id)
    st = client.get(f"/api/logs/{log_id}/sync").json()
    assert st["status"] == "done" and st["only_video"] is True and "offset" not in st, "only downloaded: the offset is left alone"
    assert client.get(f"/api/logs/{log_id}").json()["offset"] == 0.0
    (tmp_path / "cache" / "27yKtqiDUPg.mp4").write_bytes(b"h264" * 50_000)
    (tmp_path / "cache" / "27yKtqiDUPg.h264.tmp.mp4").write_bytes(b"half" * 90_000)           # a cut-short conversion is never served
    assert client.get(f"/api/logs/{log_id}").json()["source_ready"] is True
    assert client.get(f"/api/logs/{log_id}/source").content.startswith(b"h264")


def test_a_new_render_replaces_the_mp4_and_a_failed_one_keeps_it(uploaded, app, settings, monkeypatch):
    client, meta = uploaded
    log_id = meta["id"]
    made = []

    def good(job, progress=None, cancel=None):
        made.append(job.out_path)
        open(job.out_path, "wb").write(b"video-%d" % len(made) + b"x" * 5000)
    monkeypatch.setattr(replay_mod.core, "render", good)
    client.post(f"/api/logs/{log_id}/render")
    app.state.renders.run_now(log_id)
    mp4 = settings.data_dir / "videos" / f"{log_id}.mp4"
    assert mp4.read_bytes().startswith(b"video-1") and made[0] != str(mp4), "built beside the old one, then swapped in"
    client.post(f"/api/logs/{log_id}/render")
    app.state.renders.run_now(log_id)
    assert mp4.read_bytes().startswith(b"video-2"), "rendering again simply replaces the previous MP4"
    assert not list((settings.data_dir / "videos").glob("*.rendering.mp4"))

    def bad(job, progress=None, cancel=None):
        open(job.out_path, "wb").write(b"half")
        raise RuntimeError("ffmpeg died")
    monkeypatch.setattr(replay_mod.core, "render", bad)
    client.post(f"/api/logs/{log_id}/render")
    with pytest.raises(RuntimeError):
        app.state.renders.run_now(log_id)
    app.state.renders._restore_previous(log_id, "the new render failed; the previous video is kept")      # what the worker does after an error
    assert mp4.read_bytes().startswith(b"video-2"), "a failed render leaves the old MP4 alone"
    got = client.get(f"/api/logs/{log_id}").json()["mp4"]
    assert got["status"] == "ready" and "previous video is kept" in got["message"]
    assert client.get(f"/api/logs/{log_id}/video").status_code == 200


def test_render_asked_for_during_another_render_follows_it(uploaded, app):
    """The automatic dashboard-only render is running when someone asks for one with the match video: it must not be silently dropped."""
    log_id = uploaded[1]["id"]
    q = app.state.renders
    q._status[log_id] = {"status": "rendering", "progress": 0.4, "message": "x", "with_video": False}
    cur = q.submit(log_id, True)
    assert cur["status"] == "rendering" and cur["then"] == "with the match video"
    assert q._next[log_id] is True
    q._status[log_id]["status"] = "ready"
    q._next.pop(log_id)
    q.submit(log_id, True)                                       # not running any more: queued as asked
    assert q._status[log_id]["with_video"] is True and log_id not in q._next


def test_scoring_panel_estimates_when_the_video_has_no_fuel_counter(uploaded, app, settings, monkeypatch):
    """Playoff broadcasts show the alliance score, not the fuel counter: the panel then shows the labelled shot estimate, not a flat 0."""
    import numpy as np
    client, meta = uploaded
    entry = app.state.replay.entry(meta["id"], app.state.store.log_path(meta["id"]), "t", True, ())
    ml = entry.ml
    monkeypatch.setattr(type(ml), "has_match", True, raising=False)               # the fixture log has no FMS match; a real match has
    flux = {"t": np.arange(-3.0, 168.0, 0.5), "ctr": -np.ones(342)}               # the counter could not be read anywhere
    d = replay_mod.dash.DashRenderer(ml, app.state.replay._field, "t", True, pose_names={"drive": replay_mod.DRIVE, "quest": replay_mod.QUEST}, flux=flux)
    assert d.vshots is not None and not d.vshots.available and d.score is d.shots
    img = d.render(ml.t_ref + 10.0, None)
    assert img is not None and img.size


# ------------------------------------------------------------------------------------------------------------------ pit display
def test_pit_list_is_the_last_ten_processed_important_matches(client, app):
    from conftest import make_wpilog
    ids = []
    for i in range(12):
        r = client.post("/api/upload", data={"tier": "important"},
                        files={"log": (f"WPILIB_20261011_2048{i:02d}_CAEL_E2.wpilog", make_wpilog(volts=12.0 + i), "x")}).json()
        ids.append(r["id"])
    practice = client.post("/api/upload", files={"log": ("WPILIB_20261011_210000_CAEL_E3.wpilog", make_wpilog(volts=30.0), "x")}).json()["id"]

    def ready(lid, rendered_at):
        app.state.store.video_path(lid).write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32)
        app.state.store.patch_internal(lid, mp4={"status": "ready", "rendered_at": rendered_at, "bytes": 41})
    for n, lid in enumerate(ids[:11]):
        ready(lid, 1000 - n)                                         # the 12th is not processed yet; older logs were rendered later
    ready(practice, 5000)                                           # newest of all, but Practice
    got = client.get("/api/pit").json()
    assert [m["id"] for m in got] == ids[10:0:-1], "the ten latest Important matches by log time, newest first"
    assert got[0]["v"] == 1000 - 10 and got[0]["local"] is True and got[0]["match_info"] != ""
    assert len(client.get("/api/pit?limit=3").json()) == 3
    ready(ids[0], 9000)                                              # an old match rendered again is still ordered by when it was played
    assert [m["id"] for m in client.get("/api/pit").json()] == ids[10:0:-1]


# ------------------------------------------------------------------------------------------------------------------ all three files
def _strict(tmp_path):
    from fastapi.testclient import TestClient
    app = create_app(Settings(data_dir=tmp_path, allow_no_auth=True, require_all_files=True), start_worker=False)
    return TestClient(app), app


def test_a_match_waits_until_wpilog_hoot_and_console_are_all_here(tmp_path, wpilog_bytes, monkeypatch):
    client, app = _strict(tmp_path)
    _fake_hoot(monkeypatch)
    r = client.post("/api/upload", files={"log": ("WPILIB_20261011_204810_CAEL_E2.wpilog", wpilog_bytes, "x")})
    assert r.status_code == 200, r.text
    log_id = r.json()["id"]
    assert r.json()["missing_files"] == [".hoot", "console .log"]
    app.state.pipeline.run_now(log_id)
    got = client.get(f"/api/logs/{log_id}").json()
    assert got["report"] == {"status": "waiting", "missing": [".hoot", "console .log"]} and not got["report_ready"], "nothing is processed yet"
    assert client.get(f"/report/{log_id}").status_code == 409 and client.post(f"/api/logs/{log_id}/render", json={}).status_code == 409
    client.post(f"/api/logs/{log_id}/attach", files=[("files", ("CAEL_Q20_2026-10-11.hoot", b"hoot", "x"))])
    assert client.get(f"/api/logs/{log_id}").json()["missing_files"] == ["console .log"], "it says which type is still missing"
    client.post(f"/api/logs/{log_id}/attach", files=[("files", ("console_2026-10-11T20-40-00Z.log", b"0.001 2026-10-11T20:40:00.000Z O hi\n", "x"))])
    assert client.get(f"/api/logs/{log_id}").json()["missing_files"] == []
    app.state.pipeline.run_now(log_id)
    assert client.get(f"/api/logs/{log_id}").json()["report_ready"] is True, "all three are here: processed"


def test_all_three_files_in_one_upload_and_process_anyway(tmp_path, wpilog_bytes, monkeypatch):
    client, app = _strict(tmp_path)
    _fake_hoot(monkeypatch)
    r = client.post("/api/upload", files=[("log", ("WPILIB_20261011_204810_CAEL_E2.wpilog", wpilog_bytes, "x")),
                                          ("hoot", ("CAEL_E2_2026-10-11.hoot", b"hoot", "x")),
                                          ("console", ("console_2026-10-11T20-40-00Z.log", b"0.001 2026-10-11T20:40:00.000Z O hi\n", "x"))])
    assert r.json()["missing_files"] == []
    other = make_wpilog(volts=11.9)
    r2 = client.post("/api/upload", files={"log": ("WPILIB_20261011_214810_CAEL_E3.wpilog", other, "x")})
    lid = r2.json()["id"]
    assert r2.json()["missing_files"] == [".hoot", "console .log"]
    assert client.post(f"/api/logs/{lid}/process-anyway").status_code == 200
    app.state.pipeline.run_now(lid)
    assert client.get(f"/api/logs/{lid}").json()["report_ready"] is True, "a boot that has no hoot can be processed without it"


# ------------------------------------------------------------------------------------------------------------------ behind the team sign-in
def test_nothing_is_shown_before_sign_in(tmp_path):
    def verifier(token):
        return {"member": "student@example.org", "admin": "mentor@example.org"}[token]
    app = create_app(Settings(data_dir=tmp_path, cf_team_domain="team", cf_aud="aud", admin_emails="mentor@example.org", require_login=True),
                     auth_verifier=verifier, start_worker=False)
    c = TestClient(app)
    r = c.get("/", headers={"accept": "text/html"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/", "a visitor (or a search engine) gets the sign-in, not the page"
    r = c.get("/view/abc?x=1", headers={"accept": "text/html"}, follow_redirects=False)
    assert r.headers["location"] == "/login?next=/view/abc%3Fx%3D1" or r.headers["location"].startswith("/login?next=/view/abc")
    assert c.get("/api/logs").status_code == 401 and c.get("/guide/tutorial.mp4").status_code == 401
    assert c.get("/healthz").status_code == 200 and "Disallow: /" in c.get("/robots.txt").text
    assert c.get("/", headers={"accept": "text/html"}, follow_redirects=False).headers["x-robots-tag"] == "noindex, nofollow"
    # a team member signs in through /login (Cloudflare Access decides who is on the team) and then sees the site, not as an admin
    r = c.get("/login", headers={"Cf-Access-Jwt-Assertion": "member"}, follow_redirects=False)
    assert r.status_code == 307 and "scope_session=" in r.headers["set-cookie"]
    assert c.get("/api/logs").status_code == 200
    assert c.get("/api/me").json()["admin"] is False
    c2 = TestClient(app)
    assert c2.get("/api/logs", headers={"Cf-Access-Jwt-Assertion": "member"}).status_code == 200, "Access's own header is enough too"
    assert c2.get("/api/logs", headers={"Cf-Access-Jwt-Assertion": "forged"}).status_code == 401


def test_without_require_login_the_site_stays_open(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, cf_team_domain="team", cf_aud="aud", admin_emails="m@example.org"),
                     auth_verifier=lambda t: "m@example.org", start_worker=False)
    assert TestClient(app).get("/api/logs").status_code == 200

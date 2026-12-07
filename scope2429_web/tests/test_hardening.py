"""The site is open to anyone with the address: what keeps a visitor from filling the disk, using up the memory or stalling the queue."""
import io
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from conftest import make_wpilog
from scope_web import config as config_mod
from scope_web import replay as replay_mod
from scope_web.app import create_app
from scope_web.config import Settings
from scope_web.store import MAX_HOOTS, LogStore, StorageFull, UploadError

LOG = "WPILIB_20261011_204810_CAEL_E2.wpilog"


def _visitor_app(tmp_path, **kw):
    """In no-auth mode everyone is an admin (and not limited), so a visitor needs a Cloudflare app."""
    app = create_app(Settings(data_dir=tmp_path, cf_team_domain="team", cf_aud="aud", admin_emails="m@example.org", **kw),
                     auth_verifier=lambda t: "m@example.org", start_worker=False)
    return TestClient(app)


def test_a_visitor_can_only_attach_so_many_files_per_hour(tmp_path):
    v = _visitor_app(tmp_path, attach_limit_per_hour=3)
    lid = v.post("/api/upload", files={"log": (LOG, make_wpilog(), "x")}).json()["id"]
    two = [("files", (f"can{i}.hoot", b"h" * 50, "x")) for i in range(2)]
    assert v.post(f"/api/logs/{lid}/attach", files=two).status_code == 200
    r = v.post(f"/api/logs/{lid}/attach", files=[("files", (f"more{i}.hoot", b"h" * 50, "x")) for i in range(2)])
    assert r.status_code == 429, "2 + 2 files is over the 3 an hour"
    assert v.post("/api/attach", files=[("files", ("CAEL_E2_a.hoot", b"h" * 50, "x")), ("files", ("CAEL_E2_b.hoot", b"h" * 50, "x"))]).status_code == 429
    admin = {"Cf-Access-Jwt-Assertion": "x"}
    assert v.post(f"/api/logs/{lid}/attach", headers=admin, files=[("files", ("more0.hoot", b"h" * 50, "x"))]).status_code == 200, "admins are not limited"


def test_a_match_holds_only_a_few_hoot_files(client, uploaded):
    _c, meta = uploaded
    for i in range(MAX_HOOTS):
        assert client.post(f"/api/logs/{meta['id']}/attach", files=[("files", (f"bus{i}.hoot", b"h" * 50, "x"))]).status_code == 200
    r = client.post(f"/api/logs/{meta['id']}/attach", files=[("files", ("one_more.hoot", b"h" * 50, "x"))])
    assert r.status_code == 400 and "already has" in r.json()["detail"]
    assert client.post(f"/api/logs/{meta['id']}/attach", files=[("files", ("bus0.hoot", b"new" * 50, "x"))]).status_code == 200, "replacing one is fine"


def test_a_console_log_has_its_own_small_limit(tmp_path):
    c = TestClient(create_app(Settings(data_dir=tmp_path, allow_no_auth=True, console_max_mb=1), start_worker=False))
    lid = c.post("/api/upload", files={"log": (LOG, make_wpilog(), "x")}).json()["id"]
    big = b"0.001 2026-10-11T20:40:00.000Z O hello\n" * 40000          # about 1.5 MB
    r = c.post(f"/api/logs/{lid}/attach", files=[("files", ("console_big.log", big, "text/plain"))])
    assert r.status_code == 400 and "1 MB" in r.json()["detail"]
    assert c.post("/api/attach", files=[("files", ("console_big.log", big, "text/plain"))]).status_code == 400
    assert not list((tmp_path / "tmp").iterdir()), "nothing of a refused file is left behind"
    assert c.post(f"/api/logs/{lid}/attach", files=[("files", ("console_ok.log", big[:1000], "text/plain"))]).status_code == 200


def test_nothing_is_taken_when_the_disk_is_nearly_full(tmp_path, monkeypatch):
    import shutil
    from collections import namedtuple
    usage = namedtuple("usage", "total used free")
    free = {"gb": 100.0}
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(500e9, 0, free["gb"] * 1e9))
    c = TestClient(create_app(Settings(data_dir=tmp_path, allow_no_auth=True, min_free_gb=2), start_worker=False))
    lid = c.post("/api/upload", files={"log": (LOG, make_wpilog(), "x")}).json()["id"]
    free["gb"] = 1.0
    r = c.post("/api/upload", files={"log": (LOG, make_wpilog(volts=13.0), "x")})
    assert r.status_code == 507 and "low on disk space" in r.json()["detail"], "also for an admin: it protects the server"
    assert c.post(f"/api/logs/{lid}/attach", files=[("files", ("a.hoot", b"h" * 50, "x"))]).status_code == 507
    assert c.get(f"/api/logs/{lid}").status_code == 200, "what is already there still opens"
    with pytest.raises(StorageFull):
        c.app.state.store.check_space(tmp_path / "not" / "made" / "yet")
    free["gb"] = 100.0
    assert c.post(f"/api/logs/{lid}/attach", files=[("files", ("a.hoot", b"h" * 50, "x"))]).status_code == 200


def test_a_video_is_not_downloaded_when_the_disk_is_nearly_full(uploaded, app, monkeypatch):
    client, meta = uploaded
    called = []
    monkeypatch.setattr(replay_mod.core, "download_youtube", lambda url, progress=None: called.append(url) or "x.mp4")
    monkeypatch.setattr(app.state.store, "min_free_bytes", 10 ** 18)
    client.patch(f"/api/logs/{meta['id']}", json={"youtube_url": "https://youtu.be/aaaaaaaaaaa"})
    client.post(f"/api/logs/{meta['id']}/render", json={"with_video": True})
    with pytest.raises(RuntimeError) as e:
        app.state.renders.run_now(meta["id"])
    assert "low on disk space" in str(e.value) and not called


def test_owlet_is_stopped_after_the_time_limit(tmp_path, monkeypatch):
    assert replay_mod.hoot_mod._run is replay_mod._owlet_run_limited, "hoot.py starts owlet through _run: the limit is put there"
    monkeypatch.setattr(replay_mod, "HOOT_TIMEOUT_S", 1)
    out = tmp_path / "half.wpilog"
    out.write_bytes(b"x" * 5000)                                   # what a conversion that was cut short leaves behind
    hang = tmp_path / "owlet_that_hangs.py"                        # stands in for owlet: called as  owlet <hoot> <out> -f wpilog
    hang.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    with pytest.raises(replay_mod.hoot_mod.HootError) as e:
        replay_mod.hoot_mod._run([sys.executable, str(hang), str(out), "-f", "wpilog"])
    assert "was stopped" in str(e.value) and not out.exists(), "a half-written log must not be taken for a finished conversion"


def test_owlet_that_finishes_in_time_is_left_alone(monkeypatch):
    monkeypatch.setattr(replay_mod, "HOOT_TIMEOUT_S", 30)
    r = replay_mod.hoot_mod._run([sys.executable, "-c", "print('owlet: 18')"])
    assert r.returncode == 0 and b"owlet: 18" in r.stdout


def test_the_whole_day_stream_is_allowed_and_longer_or_live_ones_are_not():
    core = replay_mod.core
    core.check_video_length({"duration": 12 * 3600})                # 8 am to 8 pm
    core.check_video_length({"duration": None})                     # length unknown: left to the download itself
    with pytest.raises(core.VideoRefused) as e:
        core.check_video_length({"duration": 15 * 3600})
    assert "15.0 hours" in str(e.value)
    with pytest.raises(core.VideoRefused):
        core.check_video_length({"is_live": True, "duration": None})
    core.check_video_length({"duration": 40 * 3600}, max_hours=0)   # 0 = any length


def test_secrets_leave_the_environment_once_they_are_read(tmp_path, monkeypatch):
    monkeypatch.setattr(config_mod, "_from_env", None)
    for name, value in (("DATA_DIR", str(tmp_path)), ("ADMIN_PASSWORD", "s3cret"), ("R2_SECRET_ACCESS_KEY", "r2"), ("TBA_AUTH_KEY", "tba"),
                        ("TUNNEL_TOKEN", "tunnel"), ("ROSTER_KEY", "roster")):
        monkeypatch.setenv(name, value)
    s = config_mod.settings_from_env()
    assert (s.admin_password, s.tba_auth_key, s.roster_key) == ("s3cret", "tba", "roster")
    assert not [n for n in config_mod.SECRET_ENV if n in os.environ], "owlet, ffmpeg and the others are started without them"
    seen = subprocess.run([sys.executable, "-c", "import os; print(sorted(n for n in os.environ if 'KEY' in n or 'TOKEN' in n or 'PASSWORD' in n))"],
                          capture_output=True, text=True).stdout
    assert "ADMIN_PASSWORD" not in seen and "TUNNEL_TOKEN" not in seen and "R2_SECRET_ACCESS_KEY" not in seen
    assert config_mod.settings_from_env() is s, "asked again, the same settings (the environment no longer has them)"


def test_store_limits_without_the_site(tmp_path):
    st = LogStore(tmp_path, max_bytes=10 * 1024 * 1024, max_console_bytes=1024)
    lid, _ = st.save_log(io.BytesIO(make_wpilog()), "a.wpilog")
    with pytest.raises(UploadError):
        st.save_console(lid, io.BytesIO(b"x" * 2000), "console_a.log")
    assert st.save_console(lid, io.BytesIO(b"x" * 500), "a.log") == "console_a.log"


def test_the_portal_fetches_the_backup_with_the_backup_key(tmp_path):
    """Download everything (the portal): the logs and the code, with BACKUP_KEY over the private network only, past the sign-in."""
    import io
    import zipfile
    key = "c" * 32
    app = create_app(Settings(data_dir=tmp_path, cf_team_domain="team", cf_aud="aud", admin_emails="m@example.org", require_login=True,
                              backup_key=key), auth_verifier=lambda t: "m@example.org", start_worker=False)
    c = TestClient(app)
    c.post("/api/upload", files={"log": (LOG, make_wpilog(), "x")}, headers={"Cf-Access-Jwt-Assertion": "x"})
    r = c.get("/api/backup.zip?what=logs&source=1", headers={"X-Backup-Key": key})
    assert r.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert any(n.startswith("meta/") for n in names) and any(n.startswith("logs/") for n in names)
    assert "source/scope_web/app.py" in names and not any(n.endswith(".env") or n.startswith("videos/") for n in names)
    assert c.get("/api/backup.zip", headers={"X-Backup-Key": key, "Cf-Connecting-IP": "203.0.113.9"}).status_code == 401
    assert c.get("/api/backup.zip", headers={"X-Backup-Key": "x" * 32}).status_code == 401
    assert c.get("/api/logs", headers={"X-Backup-Key": key}).status_code == 401, "the key opens the backup, nothing else"

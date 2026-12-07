"""Requests forged by another web site are refused, the pages cannot be framed, and the export holds Skill2429's data too."""
import io
import zipfile

from conftest import ADMIN


def test_a_request_from_another_site_is_refused(client):
    assert client.post("/api/catalog/load", headers={**ADMIN, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post("/api/catalog/load", headers={**ADMIN, "Sec-Fetch-Site": "same-site"}).status_code == 403
    assert client.post("/api/catalog/load", headers={**ADMIN, "Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/catalog/load", headers={**ADMIN, "Sec-Fetch-Site": "same-origin"}).status_code == 200
    assert client.post("/api/catalog/load", headers={**ADMIN, "Origin": "http://testserver"}).status_code == 200
    assert client.post("/api/catalog/load", headers=ADMIN).status_code == 200, "a script or the tests: no browser headers"
    assert client.get("/api/summary", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200, "reading is not forgery"


def test_pages_cannot_be_framed(client):
    for path in ("/", "/skills", "/api/config"):
        h = client.get(path).headers
        assert h["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in h["content-security-policy"]


def test_export_includes_skill2429(client):
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/export/all.zip", headers=ADMIN).content))
    assert {"skills.db", "gear.db", "pit.db"} <= set(z.namelist()), "every database is in the export"
    assert not any(n.endswith(".env") for n in z.namelist())


def test_the_document_reader_is_started_without_the_sites_secrets(tmp_path, monkeypatch):
    """The reader opens uploaded PDFs and photos with big native libraries, in a child process: it gets none of the secrets."""
    import subprocess
    from gear_web import extract
    for name in ("ADMIN_CODE", "TEAM_CODE", "ROSTER_KEY", "CF_ACCESS_AUD", "ADMIN_EMAILS"):
        monkeypatch.setenv(name, "secret-value")
    monkeypatch.setenv("GEAR_HARMLESS", "kept")
    seen = {}

    def run(args, **kw):
        seen.update(kw["env"])
        raise subprocess.TimeoutExpired(args, 1)
    monkeypatch.setattr(subprocess, "run", run)
    try:
        extract.read_in_child(tmp_path / "x.pdf", "application/pdf", True, tmp_path / "work")
    except subprocess.TimeoutExpired:
        pass
    assert seen.get("GEAR_HARMLESS") == "kept" and "PATH" in {k.upper() for k in seen}
    assert "secret-value" not in seen.values()

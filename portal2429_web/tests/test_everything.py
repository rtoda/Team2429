"""Download everything: one zip of every site's data and code, for mentors, with README.md and CLAUDE.md; each site's part fetched
with BACKUP_KEY (made-up sites here: no network)."""
import io
import sqlite3
import sys
import urllib.error
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portal_web import backup  # noqa: E402
from portal_web.app import Settings, create_app  # noqa: E402

COACH, ANA = "coach@example.org", "ana@lacanadaengineeringclub.org"
KEY = "k" * 32


def gear_zip(tmp: Path) -> bytes:
    db = tmp / "g.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, sku TEXT)")
    con.executemany("INSERT INTO items (name, sku) VALUES (?, ?)", [("Bearing", "WCP-0034"), ("Belt", "WCP-0618")])
    con.commit()
    con.close()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.write(db, "gear.db")
        z.writestr("README.md", "Gear export")
        z.writestr("source/gear_web/app.py", "# code")
    return buf.getvalue()


def make(tmp_path, key=KEY, scope_breaks=True):
    asked = []
    gear = gear_zip(tmp_path)

    def fetch(url, k):
        asked.append((url, k))
        if "gear" in url:
            return [gear[:100], gear[100:]]
        if "scout" in url:
            raise urllib.error.HTTPError(url, 403, "refused", {}, None)

        def scope():
            yield b"PK partial"
            if scope_breaks:
                raise ConnectionResetError("gone")
        return scope()
    env = {"CF_ACCESS_TEAM_DOMAIN": "team", "CF_ACCESS_AUD": "aud", "ADMIN_EMAILS": COACH, "EXTRA_EMAILS": COACH,
           "DATA_DIR": str(tmp_path / "data"), "BACKUP_KEY": key}
    c = TestClient(create_app(Settings(env), verifier=lambda t: t, backup_fetch=fetch))
    return c, asked


def H(who):
    return {"Cf-Access-Jwt-Assertion": who}


def test_a_mentor_gets_every_site_in_one_zip_with_notes(tmp_path):
    c, asked = make(tmp_path)
    r = c.get("/api/backup/everything.zip", headers=H(COACH))
    assert r.status_code == 200 and r.headers["content-disposition"].startswith('attachment; filename="team2429_everything_')
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert {"README.md", "CLAUDE.md", "portal/links.json", "portal/manuals/index.json", "portal/sims/index.json",
            "gear/gear2429_export.zip", "scope/scope2429_backup_logs.zip"} <= set(names)
    assert any(n.startswith("portal/source/portal_web/") for n in names), "the portal's own code"
    assert not any(n.endswith(".env") for n in names), "never the keys"
    assert zipfile.ZipFile(io.BytesIO(z.read("gear/gear2429_export.zip"))).read("README.md") == b"Gear export", "Gear's zip, whole"
    assert not any(n.startswith("scout/") for n in names), "a site that refuses leaves no empty file"
    assert [k for _u, k in asked] == [KEY] * 3 and asked[0][0] == "http://gear:8020/api/export/all.zip"
    assert asked[2][0] == "http://scope:8000/api/backup.zip?what=logs&source=1", "Scope: the logs, not the rendered videos"

    readme, claude = z.read("README.md").decode(), z.read("CLAUDE.md").decode()
    assert "Keep it private" in readme and "refused the key" in readme
    assert "BROKE OFF" in readme and "incomplete" in readme, "a site that broke off is said to be incomplete"
    assert "- `items` (2 rows): id, name, sku" in claude, "each database's tables, read from the database itself"
    assert "| `source/` | 1 |" in claude and "never commit it" in claude
    assert not list((tmp_path / "data" / "tmp").glob("everything_*")), "the copies kept to describe the zips are gone"


def test_only_mentors_and_without_a_key_only_the_portal(tmp_path):
    c, asked = make(tmp_path, key="")
    assert c.get("/api/backup/everything.zip", headers=H(ANA)).status_code == 403
    assert "Download everything" not in c.get("/", headers=H(ANA)).text
    assert "Download everything" in c.get("/", headers=H(COACH)).text
    z = zipfile.ZipFile(io.BytesIO(c.get("/api/backup/everything.zip", headers=H(COACH)).content))
    assert asked == [] and not any(n.startswith(("gear/", "scout/", "scope/")) for n in z.namelist())
    assert "BACKUP_KEY is not set" in z.read("README.md").decode()


def test_the_backup_key_works_only_inside_the_server():
    ok = {"x-backup-key": KEY}
    assert backup.key_ok(ok, KEY)
    assert not backup.key_ok({"x-backup-key": "x" * 32}, KEY), "the wrong key"
    assert not backup.key_ok(ok, ""), "no key set: nobody"
    assert not backup.key_ok({"x-backup-key": "short"}, "short"), "a key under 24 characters is not accepted"
    assert not backup.key_ok({**ok, "cf-connecting-ip": "203.0.113.9"}, KEY), "through the Cloudflare Tunnel: refused"


def test_the_zip_stream_takes_chunks_from_elsewhere():
    out = b"".join(backup.stream_zip([("a.txt", "hello"), ("far/b.zip", iter([b"PK", b"rest"]))]))
    z = zipfile.ZipFile(io.BytesIO(out))
    assert z.read("a.txt") == b"hello" and z.read("far/b.zip") == b"PKrest"
    assert z.getinfo("far/b.zip").compress_type == zipfile.ZIP_STORED, "a zip is stored, not compressed again"

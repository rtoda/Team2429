import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portal_web.app import Settings, create_app  # noqa: E402

ENV = {"CF_ACCESS_TEAM_DOMAIN": "team", "CF_ACCESS_AUD": "aud", "EXTRA_EMAILS": "Coach@Example.com"}


def client(env=ENV):
    # a fake verifier: the "token" is the e-mail itself, and "bad" fails the signature check
    def verify(token):
        if token == "bad":
            raise ValueError("signature")
        return token
    return TestClient(create_app(Settings(env), verifier=verify))


def get(c, path, email=None):
    return c.get(path, headers={"Cf-Access-Jwt-Assertion": email} if email else {})


def test_club_member_sees_every_tile():
    r = get(client(), "/", "Student@LaCanadaEngineeringClub.org")
    assert r.status_code == 200
    for name in ("Scope2429", "Gear2429", "Scout2429"):
        assert name in r.text
    assert "student@lacanadaengineeringclub.org" in r.text and "Sign out" in r.text


def test_extra_email_is_let_in():
    assert get(client(), "/", "coach@example.com").status_code == 200


@pytest.mark.parametrize("email", [None, "bad", "someone@gmail.com", "x@lacanadaengineeringclub.org.evil.com",
                                   "x@notlacanadaengineeringclub.org"])
def test_everyone_else_is_turned_away(email):
    c = client()
    r = get(c, "/", email)
    assert r.status_code == 403 and "Scope2429" not in r.text
    assert get(c, "/api/me", email).status_code == 403


def test_cookie_works_like_the_header():
    c = client()
    c.cookies.set("CF_Authorization", "a@lacanadaengineeringclub.org")
    assert c.get("/").status_code == 200


def test_open_paths_need_no_sign_in():
    c = client()
    assert c.get("/healthz").json() == {"ok": True}
    r = c.get("/apple-touch-icon.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert c.get("/static/portal.css").status_code == 200
    assert c.get("/static/..%2Fportal_web%2Fapp.py").status_code == 404


def test_server_refuses_to_start_without_cloudflare():
    with pytest.raises(SystemExit):
        create_app(Settings({}))


def test_local_preview():
    r = TestClient(create_app(Settings({"LOCAL_MODE": "1"}))).get("/")
    assert r.status_code == 200 and "Gear2429" in r.text and "Sign out" not in r.text


def test_help_is_open_to_someone_who_cannot_sign_in_yet():
    c = client()
    r = c.get("/help")
    assert r.status_code == 200 and "Send login code" in r.text and "@lacanadaengineeringclub.org" in r.text
    for name in ("Gear2429", "Skill2429", "Scout2429", "Scope2429"):
        assert name in r.text
    assert ">Sign in<" in r.text and ">All sites<" in get(c, "/help", "a@lacanadaengineeringclub.org").text
    assert c.get("/help/nope.mp4").status_code == 404 and c.get("/help/..%2Fportal.css").status_code == 404
    assert 'href="/help"' in get(c, "/", "a@lacanadaengineeringclub.org").text and 'href="/help"' in c.get("/").text


def test_help_video_streams_with_ranges():
    r = client().get("/help/intro.mp4", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and r.headers["content-type"] == "video/mp4" and len(r.content) == 100
    assert client().get("/help/intro.vtt").text.startswith("WEBVTT")


def test_pages_cannot_be_framed():
    for path in ("/", "/help"):
        h = client().get(path).headers
        assert h["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in h["content-security-policy"] and h["x-content-type-options"] == "nosniff"


def test_shows_the_team_lists_name():
    from portal_web.roster import Roster
    calls = []

    def fetch():
        calls.append(1)
        return {"Student@LaCanadaEngineeringClub.org": "Ana R"}
    c = TestClient(create_app(Settings(ENV), verifier=lambda t: t, roster=Roster("http://gear", "key", fetch=fetch)))
    assert "<b>Ana R</b>" in get(c, "/", "student@lacanadaengineeringclub.org").text
    assert get(c, "/api/me", "other@lacanadaengineeringclub.org").json()["name"] == "other", "not on the list: the e-mail's first part"
    get(c, "/", "student@lacanadaengineeringclub.org")
    assert len(calls) == 1, "the list is read once a minute, not on every page"


def test_a_list_that_cannot_be_read_breaks_nothing():
    from portal_web.roster import Roster

    def down():
        raise OSError("gear restarting")
    assert Roster("http://gear", "key", fetch=down).name("Ana.R@x.org") == "ana.r"
    assert Roster("", "").name("ana.r@x.org") == "ana.r", "not set up: no network call at all"


class FakeGear:
    def __init__(self):
        self.calls = []

    def call(self, method, path, as_email, body=None):
        self.calls.append((method, path, as_email, body))
        return 200, {"me": {"id": as_email, "mentor": False, "auto": False}, "people": []}

    def name(self, email):
        return "Ana R"


def test_roster_page_and_relay():
    g = FakeGear()
    c = TestClient(create_app(Settings(ENV), verifier=lambda t: t, roster=g))
    who = "ana@lacanadaengineeringclub.org"
    assert "Team roster" in get(c, "/roster", who).text and 'href="/roster"' in get(c, "/", who).text
    assert get(c, "/api/roster", who).status_code == 200 and g.calls[-1][:3] == ("GET", "/roster/people", who)
    r = c.post("/api/roster/edit", json={"slack": "ana"}, headers={"Cf-Access-Jwt-Assertion": who})
    assert r.status_code == 200 and g.calls[-1] == ("POST", "/roster/edit", who, {"slack": "ana"}), "the portal says who is asking"
    assert c.post("/api/roster/edit", json={}, headers={"Cf-Access-Jwt-Assertion": who, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert c.get("/api/roster").status_code == 403 and "Team roster" not in c.get("/roster").text, "not for anyone not signed in"

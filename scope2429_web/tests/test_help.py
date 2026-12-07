"""The How-to-use card's tutorial video and its captions: playable on an iPhone (Range requests), and nothing else in docs/ is served."""


def test_tutorial_video_streams_with_ranges(client):
    r = client.get("/guide/tutorial.mp4", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and r.headers["content-type"] == "video/mp4" and len(r.content) == 100


def test_captions(client):
    r = client.get("/guide/tutorial.vtt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/vtt") and r.text.startswith("WEBVTT")


def test_only_the_listed_files(client):
    for bad in ("make_scope_video.py", "..%2Fscope_web%2Fapp.py", "Scope2429_Student_Tutorial.mp4", "video_src"):
        assert client.get(f"/guide/{bad}").status_code == 404


def test_archive_page_plays_it(client):
    page = client.get("/").text
    assert 'src="/guide/tutorial.mp4"' in page and 'src="/guide/tutorial.vtt"' in page

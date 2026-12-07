"""The Help page's files: the tutorial video (playable on an iPhone, so Range requests work), its captions, the guides; nothing else."""


def test_tutorial_video_streams_with_ranges(client):
    r = client.get("/guide/tutorial.mp4", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and r.headers["content-type"] == "video/mp4" and len(r.content) == 100


def test_guides_and_captions(client):
    assert client.get("/guide/student-guide.pdf").headers["content-type"] == "application/pdf"
    assert client.get("/guide/mentor-guide.pdf").status_code == 200


def test_only_the_listed_files(client):
    for bad in ("make_video.py", "..%2Fgear_web%2Fapp.py", "Gear2429_Student_Tutorial.mp4", "catalog_src"):
        assert client.get(f"/guide/{bad}").status_code == 404


def test_skill2429_help_files(client):
    r = client.get("/guide/skill-tutorial.mp4", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and r.headers["content-type"] == "video/mp4"
    assert client.get("/guide/skill-tutorial.vtt").text.startswith("WEBVTT")
    for name in ("skill-student-guide.pdf", "skill-mentor-guide.pdf"):
        assert client.get(f"/guide/{name}").content[:4] == b"%PDF"
    assert 'href="#help"' in client.get("/skills").text


def test_make2429_video(client):
    r = client.get("/guide/make-tutorial.mp4", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and r.headers["content-type"] == "video/mp4"
    assert client.get("/guide/make-tutorial.vtt").text.startswith("WEBVTT")
    assert 'href="#video"' in client.get("/make").text, "the video is linked at the top of every Make2429 page"

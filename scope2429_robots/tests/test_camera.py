"""Working out the camera: what happens when the tags that were read do not fit together.  No video: the fit itself is played by the test."""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scope2429_robots" / "helpers"), str(ROOT / "scope2429" / "helpers")]
import camera  # noqa: E402

IDS = range(1, 7)


@pytest.fixture
def no_fit_without_tag_6(monkeypatch):
    """Tag 6 lands far off, and once it is left out no camera fits (SoCal Showdown Q39, with tag 16)."""
    def solve(obj, img, size, start):
        return SimpleNamespace(tags={i: 99.0 if i == 6 else 0.5 for i in obj}, notes=[]) if 6 in obj else None
    monkeypatch.setattr(camera, "load_tags", lambda: {i: np.zeros((4, 3)) for i in IDS})
    monkeypatch.setattr(camera, "read_tags", lambda gray, tags: {i: np.zeros((4, 2)) for i in IDS})
    monkeypatch.setattr(camera, "_agree", lambda gray, tags, img, size: (SimpleNamespace(), list(IDS)))
    monkeypatch.setattr(camera, "_match", lambda *a: {})
    monkeypatch.setattr(camera, "_solve", solve)
    monkeypatch.setattr(camera, "_moved", lambda *a: 0.0)
    monkeypatch.setattr(camera, "medians", lambda *a: [np.zeros((1080, 1920, 3), np.uint8)] * 3)


def test_a_fit_that_fails_without_a_bad_tag_turns_to_the_kept_cameras(no_fit_without_tag_6, monkeypatch):
    kept = SimpleNamespace(tags={}, notes=["kept"])
    monkeypatch.setattr(camera, "from_reference", lambda med, tags: kept)
    assert camera.calibrate("video", 0, 1)[0] is kept


def test_and_is_a_reason_not_a_crash_when_there_is_none(no_fit_without_tag_6, monkeypatch):
    monkeypatch.setattr(camera, "from_reference", lambda med, tags: None)
    with pytest.raises(RuntimeError, match="without tag 6"):
        camera.calibrate("video", 0, 1)

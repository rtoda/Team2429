"""The robot finder's service: requests in order, and a job that crashes, hangs or is taken back.  No models, no video: jobs are tiny programs.

    cd scope2429_robots && ../scope2429_web/.venv/Scripts/python -m pytest tests -q
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import worker  # noqa: E402

A, B = "a" * 16, "b" * 16


@pytest.fixture(autouse=True)
def jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "JOBS", tmp_path)
    return tmp_path


def _request(jobs, log_id, age=0):
    p = jobs / f"{log_id}.request.json"
    p.write_text("{}")
    os.utime(p, (time.time() - age,) * 2)


def _status(jobs, log_id):
    return json.loads((jobs / f"{log_id}.status.json").read_text())


def _program(code):
    return [sys.executable, "-c", code]


def test_the_oldest_request_without_an_answer_is_next(jobs):
    _request(jobs, A, age=10)
    _request(jobs, B, age=50)
    (jobs / "..evil.request.json").write_text("{}")
    assert worker.waiting() == [B, A]
    worker.status(B, "failed", 0, "no")
    assert worker.waiting() == [A]


def test_a_job_that_dies_without_a_word_is_reported(jobs):
    _request(jobs, A)
    worker.run_one(A, _program("import os; os._exit(9)"))
    s = _status(jobs, A)
    assert s["status"] == "failed" and "code 9" in s["message"]


def test_a_job_that_hangs_is_stopped(jobs, monkeypatch):
    monkeypatch.setattr(worker, "TIMEOUT_S", 1)
    _request(jobs, A)
    t = time.time()
    worker.run_one(A, _program("import time; time.sleep(60)"))
    assert time.time() - t < 10 and "too long" in _status(jobs, A)["message"]


def test_taking_the_request_back_stops_the_job_and_leaves_nothing(jobs):
    _request(jobs, A)
    threading.Timer(0.5, lambda: (jobs / f"{A}.request.json").unlink()).start()
    t = time.time()
    worker.run_one(A, _program("import time; time.sleep(60)"))
    assert time.time() - t < 15 and list(jobs.iterdir()) == []


def test_a_job_that_answered_is_left_alone(jobs):
    _request(jobs, A)
    (jobs / f"{A}.status.json").write_text("{}")
    path = str(jobs / f"{A}.status.json")
    worker.run_one(A, _program(f"import json; open({path!r}, 'w').write(json.dumps(dict(status='done', message='done')))"))
    assert _status(jobs, A)["status"] == "done"


def test_a_missing_log_is_a_reason_not_a_crash(jobs, tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "DATA", tmp_path / "data")
    (jobs / f"{A}.request.json").write_text(json.dumps({"id": A, "teams": [1, 2, 3, 4, 5, 6], "clip": True, "offset": 1.0}))
    assert worker.run_job(A) == 1
    assert "robot log is gone" in _status(jobs, A)["message"]

"""
Which of the match's teams a bumper belongs to, read from its number with Team 3128's reader.  EXPERIMENTAL, phase 4 of the robot tracking
(see robots.py for the licence: the model is AGPL-3.0, downloaded to ~/.scope2429/models, never stored in this repo).

reader.onnx does not read digits freely: it says how well each of six given numbers fits a picture, so it is only ever asked about the six
teams of the match.  FORMAT (not documented; it is the standard PARSeq one, checked on 2026cascmp Q7, where 90 % of the bumpers got a team of
their own colour, and all of the surest 40 %):

    image    the bumper, RGB, stretched to 128 x 32, scaled to -1..1
    context  per team: 11 (begin), its digits + 1, then 12 (empty) up to 7
    actual   per team: its digits + 1, 0 (end), then 12 up to 7
    scores   per team the log of how likely that number is: near 0 = it is written there, below about -6 = it is not, or cannot be read
"""
from __future__ import annotations

import hashlib
import os
import urllib.request

import cv2
import numpy as np

import core
from robots import MODEL_COMMIT, onnx_session

URL = f"https://huggingface.co/escouting3128/manta-vision/resolve/{MODEL_COMMIT}/reader.onnx"
SHA256 = "49c6525582aa983671df445bae1204ebe3325b2e45547e077328089838c0fc87"
FILE = core.APP_DIR / "models" / f"reader_{MODEL_COMMIT[:8]}.onnx"
LOWER = 0.25                                         # this much of the box is cut off at the top: robot, not bumper
FLOOR = -6.0                                         # a number this unlikely says nothing about which team it is


def model_path():
    if FILE.exists() and hashlib.sha256(FILE.read_bytes()).hexdigest() == SHA256:
        return FILE
    with urllib.request.urlopen(URL, timeout=120) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise RuntimeError("reader.onnx: the download does not match the expected checksum")
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, FILE)
    return FILE


class Reader:
    def __init__(self, teams, threads: int = 0):
        """teams: the six team numbers, red first."""
        if len(teams) != 6 or any(not 1 <= len(str(t)) <= 5 for t in teams):
            raise ValueError(f"six team numbers are needed, got {teams}")
        self.session = onnx_session(model_path(), threads)
        self.context, self.actual = np.full((6, 7), 12, np.int64), np.full((6, 7), 12, np.int64)
        for k, team in enumerate(teams):
            d = [int(c) + 1 for c in str(team)]
            self.context[k, :len(d) + 1] = [11, *d]
            self.actual[k, :len(d) + 1] = [*d, 0]

    def scores(self, bumper):
        """The six scores for a BGR picture of a bumper box."""
        x = cv2.resize(bumper[int(bumper.shape[0] * LOWER):], (128, 32), interpolation=cv2.INTER_CUBIC)
        x = x[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 127.5 - 1.0
        return self.session.run(None, {"image": x, "context": self.context, "actual": self.actual})[0]


def read_boxes(frames, boxes, rows, teams, scale: float, threads: int = 0):
    """(n boxes x 3) scores for the three teams of each box's own alliance, NaN where it was not read.  frames: (index, picture) pairs, `scale`
    times the size the boxes are in; rows: which boxes to read."""
    reader = Reader(teams, threads)
    out = np.full((len(boxes), 3), np.nan)
    want = {}
    for r in rows:
        want.setdefault(int(boxes[r, 0]), []).append(r)
    for i, f in frames:
        for r in want.get(i, ()):
            x1, y1, x2, y2 = (np.clip(boxes[r, 1:5] * scale, 0, None)).round().astype(int)
            crop = f[y1:y2, x1:x2]
            if crop.shape[0] >= 8 and crop.shape[1] >= 16:
                first = 3 * int(boxes[r, 6])
                out[r] = reader.scores(crop)[first:first + 3]
    return out

"""
Where the broadcast's main camera is, worked out from the field's AprilTags, so that a place in the picture can be turned into a place on
the field.  EXPERIMENTAL, phase 2 of the robot tracking (see robots.py); nothing in Scope2429 calls it yet.

    python helpers/camera.py <video.mp4> --start 8 --end 168 --out <folder>      writes <video>_camera.json and a picture to check

HOW.  The camera stands still for a match, so the median of 60 frames shows the field without people, robots and noise.  Most tags in it are
too small for an ordinary AprilTag decoder, which has to allow for every tag at every turn; here only the field's 32, upright, are possible, so
every tag-like square is compared with just those patterns (read_tags).  Some of those are misreads, so the camera most tags agree on is
searched for (_agree), then fitted: position, direction, focal length, picture centre and two lens distortion terms.  Tags not found yet are
looked for where that camera says they must be (_match), and the fit is done again.

USE A 1080p VIDEO.  On 2026cascmp Q7 the tags are 9-13 px wide at 720p and 15-20 px at 1080p.  A Camera can be scaled to the 720p video
afterwards.  The picture centre is fitted because a composite broadcast shows a cut-out of the camera's picture: on Q7 it lies far below the
middle of the main view.

AN EVENT WHOSE TAGS ARE TOO SMALL TO READ (SoCal Showdown) is solved once by a person with --points and kept in camera_refs/ (--save-ref).  The
camera of its other matches is found from that one: the two median pictures are laid over each other, which says how far every tag has moved
(from_reference).

Never fit the camera to 2429's logged pose: that pose is what the result is scored against.
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

import core
import robots

LAYOUT = Path(__file__).resolve().parents[2] / "2026-rebuilt-welded_json"      # the dashboard's copy, gui/
TAG_M = 0.1651                                       # 6.5 in, the black square
MIN_TAGS = 4                                         # to start from; more are looked for with the first camera
MIN_MATCH = 0.65                                     # correlation of a tag's pattern with the picture
MARGIN = 0.1                                         # ... and how much better than the next best tag's, when nothing else is known
CELL = 6                                             # straightened tags: pixels a cell; a tag is 8 x 8 cells
MAX_RESIDUAL = 4.0                                   # px at 1080p; a tag further off than this is left out
HUBS_X, HUB_Y, HUB_HALF = (4.626, 11.915), 4.035, 0.597
_DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)


def load_tags(path=None) -> dict[int, np.ndarray]:
    """{tag: its corners in field metres, top left, top right, bottom right, bottom left as seen from the front}."""
    out = {}
    for t in json.loads(Path(path or LAYOUT).read_text(encoding="utf-8-sig"))["tags"]:
        p, q = t["pose"]["translation"], t["pose"]["rotation"]["quaternion"]
        a = 2 * math.atan2(q["Z"], q["W"])           # the field's tags stand upright, so the turn is about z only
        c, left, up = np.array([p["x"], p["y"], p["z"]]), np.array([math.sin(a), -math.cos(a), 0.0]), np.array([0.0, 0.0, 1.0])
        h = TAG_M / 2
        out[int(t["ID"])] = np.array([c + h * left + h * up, c - h * left + h * up, c - h * left - h * up, c + h * left - h * up])
    return out


REFS = Path(__file__).resolve().parent.parent / "camera_refs"


@dataclass
class Camera:
    K: np.ndarray
    dist: np.ndarray
    rvec: np.ndarray
    tvec: np.ndarray
    size: tuple                                      # width, height of the main view it was solved in
    rms: float = 0.0
    tags: dict = field(default_factory=dict)         # tag -> its residual, px
    notes: list = field(default_factory=list)

    @property
    def R(self):
        return cv2.Rodrigues(self.rvec)[0]

    @property
    def position(self):
        return (-self.R.T @ self.tvec).ravel()

    def project(self, pts):
        """Field points (n x 3, metres) -> pixels (n x 2); NaN for points behind the camera."""
        pts = np.asarray(pts, float).reshape(-1, 3)
        px = cv2.projectPoints(pts, self.rvec, self.tvec, self.K, self.dist)[0][:, 0]
        px[(self.R @ pts.T + self.tvec.reshape(3, 1))[2] < 0.1] = np.nan
        return px

    def ground(self, px, z: float = 0.0):
        """Pixels (n x 2) -> field x, y (n x 2) at height z; NaN where the line of sight does not come down to it."""
        n = cv2.undistortPointsIter(np.asarray(px, float).reshape(-1, 1, 2), self.K, self.dist, None, None,      # the plain one stops too early
                                    (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 200, 1e-9))[:, 0]
        rays = np.column_stack([n, np.ones(len(n))]) @ self.R
        c = self.position
        with np.errstate(divide="ignore", invalid="ignore"):
            k = (z - c[2]) / rays[:, 2]
        k[~(k > 0)] = np.nan
        return c[:2] + k[:, None] * rays[:, :2]

    def scaled(self, width: int) -> "Camera":
        """The same camera for a copy of the video of another width."""
        k = width / self.size[0]
        K = self.K.copy()
        K[:2] *= k
        return Camera(K, self.dist, self.rvec, self.tvec, (width, round(self.size[1] * k)), self.rms * k, self.tags, self.notes)

    def save(self, path):
        d = {"K": self.K.tolist(), "dist": self.dist.ravel().tolist(), "rvec": self.rvec.ravel().tolist(), "tvec": self.tvec.ravel().tolist(),
             "size": list(self.size), "rms": self.rms, "tags": self.tags, "notes": self.notes}
        Path(path).write_text(json.dumps(d, indent=1), encoding="utf-8")

    @staticmethod
    def load(path) -> "Camera":
        d = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return Camera(np.array(d["K"]), np.array(d["dist"]), np.array(d["rvec"]), np.array(d["tvec"]), tuple(d["size"]), d["rms"],
                      {int(k): v for k, v in d["tags"].items()}, d["notes"])


def _upright(q):
    """A tag's four corners put in the order of load_tags, by their place in the picture: the tags stand upright."""
    c = q - q.mean(0)
    return q[np.argsort(np.arctan2(c[:, 1], c[:, 0]))]


def _patterns(tags):
    """The straightened picture of each tag, blurred about as much as a broadcast's.  Without the white rim: it made matches worse.  OpenCV
    draws a 36h11 tag upside down compared with the field's."""
    return {i: cv2.GaussianBlur(cv2.rotate(cv2.aruco.generateImageMarker(_DICT, i, 8 * CELL), cv2.ROTATE_180), (0, 0), CELL * 0.6) for i in tags}


def _compare(gray, quad, patterns, pad: int):
    """The quad straightened with `pad` pixels to spare around it, against every pattern: ({tag: (score, (x, y))}, the straightening)."""
    side = 8 * CELL
    H = cv2.getPerspectiveTransform(np.float32([[0, 0], [side, 0], [side, side], [0, side]]) - 0.5 + pad, quad.astype(np.float32))
    flat = cv2.warpPerspective(gray, H, (side + 2 * pad,) * 2, flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP)
    got = {}
    for i, p in patterns.items():
        _, score, _, at = cv2.minMaxLoc(cv2.matchTemplate(flat, p, cv2.TM_CCOEFF_NORMED))
        got[i] = (score, at)
    return got, H


def medians(video, t0: float, t1: float, n: int = 60):
    """The median picture of the main view over the whole time, and over its first and second half."""
    split = robots.view_split(video)
    cap = cv2.VideoCapture(str(video))
    got = []
    for t in np.linspace(t0, t1, n):
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
        ok, f = cap.read()
        if ok:
            got.append(f[:split] if split else f)
    cap.release()
    if len(got) < 10:
        raise RuntimeError(f"only {len(got)} frames could be read from {video}")
    return [np.median(np.stack(g), axis=0).astype(np.uint8) for g in (got, got[:len(got) // 2], got[len(got) // 2:])]


def read_tags(gray, tags) -> dict:
    """{tag: corners} for every square in the picture that looks like one tag and clearly less like any other.  Some are misreads."""
    pat, best = _patterns(tags), {}
    for scale in (2, 3, 4):
        for sharpen in (0, 1.0, 1.5, 2.5):
            big = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            if sharpen:
                big = cv2.addWeighted(big, 1 + sharpen, cv2.GaussianBlur(big, (0, 0), scale * 1.2), -sharpen, 0)
            par = cv2.aruco.DetectorParameters()
            par.adaptiveThreshWinSizeMax = 53
            par.minMarkerPerimeterRate = 0.01
            found, _, other = cv2.aruco.ArucoDetector(_DICT, par).detectMarkers(big)
            for q in list(found) + list(other):
                q = _upright((q[0] + 0.5) / scale - 0.5)
                e = np.linalg.norm(q - np.roll(q, -1, 0), axis=1)
                if e.min() < 6 or e.max() > 80 or e.max() > 3 * e.min():
                    continue
                got, _ = _compare(gray, q, pat, CELL)       # the square may be a cell off
                (a, i), (b, _) = sorted(((v[0], k) for k, v in got.items()), reverse=True)[:2]
                if a >= MIN_MATCH and a - b >= MARGIN and a > best.get(i, (0,))[0]:
                    best[i] = (a, q)
    return {i: q for i, (_, q) in best.items()}


def _agree(gray, tags, img, size, near: float = 0.008):
    """The rough camera that explains the picture best, and the read tags that agree with it.  Every three (two, if there are few) tags propose
    one for a range of lenses.  Tags on one wall fit a near camera with a wide lens as well as a far one with a long lens, so the best of
    each lens is tried on the picture: the right one also finds the other tags where it says they are.  `near` is how far off a read tag may
    land, as a share of the picture's width."""
    few = 3 if len(img) > 4 else 2
    tries = []
    for f, k1, cy in itertools.product((0.45, 0.55, 0.65, 0.8, 1.0, 1.3), (0.0, -0.1, -0.2, -0.3), (0.5, 0.8)):
        K = np.array([[f * size[0], 0, size[0] / 2], [0, f * size[0], size[1] * cy], [0, 0, 1.0]])
        dist = np.array([k1, 0, 0, 0, 0.0])
        best = (0, 0.0, None, None)
        for trio in itertools.combinations(img, few):
            ok, r, t = cv2.solvePnP(np.concatenate([tags[i] for i in trio]), np.concatenate([img[i] for i in trio]), K, dist, flags=cv2.SOLVEPNP_SQPNP)
            if not ok:
                continue
            cam = Camera(K, dist, r, t, size)
            x, y, z = cam.position
            if not (1 < z < 12 and 0 < x < core.FIELD_W_M and (-20 < y < 0 or 0 < y - core.FIELD_H_M < 20)):
                continue                             # the main camera stands beside the field, above the people
            off = {i: np.linalg.norm(cam.project(tags[i]) - img[i], axis=1).mean() for i in img}
            good = [i for i, v in off.items() if v < near * size[0]]
            key = (len(good), -sum(off[i] for i in good))
            if key > best[:2]:
                best = (*key, cam, good)
        if best[0] >= 3:                             # placed again by all the tags it agrees with
            _, off, cam, good = best
            ok, r, t = cv2.solvePnP(np.concatenate([tags[i] for i in good]), np.concatenate([img[i] for i in good]), K, dist, cam.rvec.copy(),
                                    cam.tvec.copy(), True)
            tries.append((len(good), off, Camera(K, dist, r, t, size) if ok else cam, good))
    found, limit = [], MAX_RESIDUAL * size[0] / 1920
    for n, _, cam, good in tries:
        for _ in range(3 if n >= 5 else 0):          # enough tags to fit the lens too; then only tags that really land on their place count
            new = _solve({i: tags[i] for i in good}, {i: img[i] for i in good}, size, cam)
            if new is None:
                break
            cam, off = new, {i: np.linalg.norm(new.project(tags[i]) - img[i], axis=1).mean() for i in img}
            near_now = [i for i, v in off.items() if v < limit]
            if len(near_now) < 4 or set(near_now) == set(good):
                break
            good = near_now
        if n >= 5:                                   # a tag near the rim can look wrong only because the fit did not have it yet
            for i in [i for i in img if i not in good]:
                new = _solve({j: tags[j] for j in (*good, i)}, {j: img[j] for j in (*good, i)}, size, cam)
                if new is not None and max(new.tags.values()) < limit:
                    cam, good = new, [*good, i]
        off = {i: np.linalg.norm(cam.project(tags[i]) - img[i], axis=1).mean() for i in good}
        more = _match(gray, cam, tags, good, 40)
        found.append((sum(v < limit for v in off.values()) + len(more), -float(np.mean(list(off.values()))), cam, good))
    if not found:
        return None, []
    return max(found, key=lambda v: v[:2])[2:]


def _solve(obj: dict, img: dict, size, start: Camera):
    """Fit a camera to the points of each tag (obj: metres, img: pixels), starting from `start`; None if there is no sensible one."""
    o = [np.concatenate([obj[i] for i in obj]).astype(np.float32)]
    p = [np.concatenate([img[i] for i in obj]).astype(np.float32)]
    flags = (cv2.CALIB_USE_INTRINSIC_GUESS | cv2.CALIB_USE_EXTRINSIC_GUESS | cv2.CALIB_ZERO_TANGENT_DIST | cv2.CALIB_FIX_ASPECT_RATIO |
             cv2.CALIB_FIX_K3)
    cam, done = start, None
    for more in (cv2.CALIB_FIX_K2 | cv2.CALIB_FIX_PRINCIPAL_POINT, cv2.CALIB_FIX_K2, 0):      # a few terms at a time
        if len(obj) < 6 and not more:
            break                                    # too few tags to pin down the second lens term
        try:
            rms, K, d, r, t = cv2.calibrateCamera(o, p, size, cam.K.copy(), cam.dist.copy(), [cam.rvec.copy()], [cam.tvec.copy()],
                                                  flags=flags | more)
        except cv2.error:
            break
        cam = Camera(K, d.ravel(), r[0], t[0], size, float(rms))
        if K[0, 0] <= 0 or cam.position[2] <= 0:
            break
        if _folds_outside(cam):                      # a half-finished fit may fail this and the next one pass
            done = cam
    cam = done
    if cam is None:
        return None
    cam.tags = {i: round(float(np.linalg.norm(cam.project(obj[i]) - img[i], axis=1).mean()), 2) for i in obj}
    return cam


def _folds_outside(cam) -> bool:
    """Is the lens model one-to-one over the whole picture?  A bad fit can fold back near the edges and put robots there anywhere."""
    w, h = cam.size
    far = max(math.hypot(x - cam.K[0, 2], y - cam.K[1, 2]) for x in (0, w) for y in (0, h)) / cam.K[0, 0]
    r = np.linspace(0, far * 3, 300)                  # a wide lens squeezes its rim a lot
    k1, k2 = cam.dist.ravel()[:2]
    out = r * (1 + k1 * r ** 2 + k2 * r ** 4)
    n = int(np.argmax(out >= far)) if out.max() >= far else len(r)
    return out.max() >= far and bool(np.all(np.diff(out[:n + 1]) > 0))


def _match(gray, cam, tags, skip, reach: float):
    """Look for the tags that were not read, within `reach` px of where `cam` puts them.  {tag: (centre px, score)}."""
    pat, out = _patterns(tags), {}
    for i, obj in tags.items():
        if i in skip:
            continue
        normal = np.cross(obj[1] - obj[0], obj[3] - obj[0])
        if normal @ (obj.mean(0) - cam.position) <= 0:      # seen from behind (the normal points into the tag)
            continue
        q = cam.project(obj)
        if np.isnan(q).any() or (q < 12).any() or (q > np.array(cam.size) - 12).any() or cv2.contourArea(q.astype(np.float32)) < 60:
            continue
        pad = int(min(reach / np.linalg.norm(q[1] - q[0]) * 8 * CELL, 40 * CELL))
        got, H = _compare(gray, q, {i: pat[i]}, pad)
        score, (x, y) = got[i]
        c = cv2.perspectiveTransform(np.array([[[x + 4 * CELL - 0.5, y + 4 * CELL - 0.5]]], np.float32), H)[0, 0]
        if score < MIN_MATCH:
            continue
        there, _ = _compare(gray, q + (c - q.mean(0)), pat, CELL)      # the other patterns are compared at that spot, not anywhere in reach
        if there[i][0] - max(v[0] for j, v in there.items() if j != i) >= MARGIN / 2:
            out[i] = (c, round(score, 2))
    return out


def _moved(a, b, img) -> float:
    """How far (px) the read tags moved between two pictures, the median over the tags."""
    a, b = (cv2.cvtColor(v, cv2.COLOR_BGR2GRAY) for v in (a, b))
    out = []
    for q in img.values():
        (x, y), m, r = np.round(q.mean(0)).astype(int), 14, 25
        if min(x, y) < m + r or x > a.shape[1] - m - r or y > a.shape[0] - m - r:
            continue
        _, _, _, at = cv2.minMaxLoc(cv2.matchTemplate(b[y - m - r:y + m + r, x - m - r:x + m + r], a[y - m:y + m, x - m:x + m], cv2.TM_CCOEFF_NORMED))
        out.append(math.hypot(at[0] - r, at[1] - r))
    return float(np.median(out)) if out else 0.0


def calibrate(video, t0: float, t1: float, points: dict | None = None) -> tuple[Camera, np.ndarray]:
    """The main camera of a match video, and the median picture it was solved in.  Raises RuntimeError with the reason if it can't.
    points: {tag: centre px} pointed out by a person, for a video whose tags are too small to read; at least 3 that are not on one wall."""
    tags = load_tags()
    med, first, second = medians(video, t0, t1)
    try:
        cam, read = from_picture(med, tags, points)
    except RuntimeError:
        cam = None if points else from_reference(med, tags)
        if cam is None:
            raise
        read = {i: cam.project(tags[i]) for i in cam.tags}
    if _moved(first, second, read) > 3:
        cam.notes.append("THE CAMERA MOVED during the match: positions are wrong for part of it")
    return cam, med


def _still(gray):
    """Where a picture may be compared with another match's: not the score bar, the near edge with its people, or the stands' upper part."""
    h, w = gray.shape
    m = np.zeros((h, w), np.uint8)
    m[int(h * 0.36):int(h * 0.93)] = 255
    return m


def from_reference(med, tags, folder=None):
    """The camera of a median picture from the kept cameras of earlier matches, or None if it looks like none of them."""
    k = 1920 / med.shape[1]
    gray = cv2.resize(cv2.cvtColor(med, cv2.COLOR_BGR2GRAY), (1920, round(med.shape[0] * k)), interpolation=cv2.INTER_CUBIC)
    sift = cv2.SIFT_create(6000)
    kp, de = sift.detectAndCompute(gray, _still(gray))
    best = None
    for f in sorted(Path(folder or REFS).glob("*.json")):
        ref, pic = Camera.load(f), cv2.imread(str(f.with_suffix(".jpg")), cv2.IMREAD_GRAYSCALE)
        if pic is None or de is None:
            continue
        kr, dr = sift.detectAndCompute(pic, _still(pic))
        pairs = [a for a, b in cv2.BFMatcher().knnMatch(dr, de, k=2) if a.distance < 0.75 * b.distance]
        if len(pairs) < 60:
            continue
        a, b = np.float32([kr[p.queryIdx].pt for p in pairs]), np.float32([kp[p.trainIdx].pt for p in pairs])
        H, ok = cv2.findHomography(a, b, cv2.RANSAC, 4.0)
        if H is None:
            continue
        # spread over the whole field, or the far ends are only guessed
        columns = len(np.unique((a[ok.ravel() > 0, 0] // 240).astype(int)))
        if ok.sum() >= 60 and columns >= 6 and (best is None or ok.sum() > best[0]):
            best = (int(ok.sum()), f.stem, ref, H)
    if best is None:
        return None
    n, name, ref, H = best
    img, obj = {}, {}
    for i, o in tags.items():
        q = ref.project(o)
        if np.isfinite(q).all() and (q > 0).all() and (q < np.array(ref.size)).all():
            img[i], obj[i] = cv2.perspectiveTransform(q[None].astype(np.float32), H)[0].astype(float), o
    size = (1920, gray.shape[0])
    cam = _solve(obj, img, size, ref)
    if cam is None:
        return None
    # the tags that can be read here are the check: they were not used so far
    read = {i: q for i, q in read_tags(gray, tags).items() if i in img}
    off = {i: float(np.linalg.norm(cam.project(tags[i]) - q, axis=1).mean()) for i, q in read.items()}
    near = {i: v for i, v in off.items() if v < 12}
    if len(near) < 3 or np.median(list(near.values())) > MAX_RESIDUAL + 1:
        return None
    for i in near:
        img[i] = read[i]
    cam = _solve(obj, img, size, cam) or cam
    cam.tags = {i: round(float(np.linalg.norm(cam.project(tags[i]) - read[i], axis=1).mean()), 2) for i in near}
    cam.notes = [f"from the kept camera {name}: {n} matching points; before the last fit the tags read here were off by "
                 f"{ {i: round(v, 1) for i, v in near.items()} } px"]
    return cam.scaled(med.shape[1])


def from_picture(med, tags, points: dict | None = None):
    """The camera of one picture without people in it, and the tags it started from."""
    size = (med.shape[1], med.shape[0])
    gray = cv2.cvtColor(med, cv2.COLOR_BGR2GRAY)
    read = read_tags(gray, tags)
    if points:
        return _from_points(gray, tags, read, points, size)
    rough, good = _agree(gray, tags, read, size) if len(read) >= MIN_TAGS else (None, [])
    if rough is None or len(good) < 3:
        raise RuntimeError(f"{len(read)} field tags were read ({sorted(read)}) and {len(good or [])} of them agree on a camera; {MIN_TAGS} are "
                           f"needed.  Is this the 1080p video?")
    img, obj = {i: read[i] for i in good}, {i: tags[i] for i in good}
    notes = [f"read: {sorted(good)}" + (f", misread: {sorted(set(read) - set(good))}" if len(good) < len(read) else "")]
    cam = _solve(obj, img, size, rough)
    if cam is None:
        raise RuntimeError("the tags were read, but no camera position fits them")
    limit = MAX_RESIDUAL * size[0] / 1920
    for reach in (40, 25, 15, 10):                   # each round's better camera brings further tags into reach
        new = _match(gray, cam, tags, img, reach)
        for i, (c, score) in new.items():
            img[i], obj[i] = c[None], tags[i].mean(0)[None]
        cam = _solve(obj, img, size, cam) or cam
        while len(img) > MIN_TAGS and max(cam.tags.values()) > limit:
            worst = max(cam.tags, key=cam.tags.get)
            del img[worst], obj[worst]
            cam = _solve(obj, img, size, cam)
            if cam is None:                          # calibrate() then tries the kept cameras
                raise RuntimeError(f"the tags were read, but no camera position fits them without tag {worst}")
    notes.append(f"found by their place: {sorted(set(img) - set(good))}")
    return _checked(cam, obj, img, size, notes), {i: read[i] for i in good}


def _from_points(gray, tags, read, points, size):
    """The camera from the tags a person pointed out, and those of the read ones that agree with it."""
    img = {i: np.asarray(p, float).reshape(1, 2) for i, p in points.items()}
    obj = {i: tags[i].mean(0)[None] for i in img}
    near, best = 12 * size[0] / 1920, None
    for f in (0.5, 0.65, 0.8, 1.0, 1.3):
        K = np.array([[f * size[0], 0, size[0] / 2], [0, f * size[0], size[1] / 2], [0, 0, 1.0]])
        also = {i: q for i, q in read.items() if i not in img}
        for trust in itertools.chain([()], itertools.combinations(also, 2)):      # two read tags at a time help to place the rest
            o, p = {**obj, **{i: tags[i] for i in trust}}, {**img, **{i: also[i] for i in trust}}
            ok, r, t = cv2.solvePnP(np.concatenate(list(o.values())), np.concatenate(list(p.values())), K, np.zeros(5), flags=cv2.SOLVEPNP_SQPNP)
            cam = _solve(o, p, size, Camera(K, np.zeros(5), r, t, size)) if ok and sum(map(len, p.values())) >= 6 else None
            if cam is None:
                continue
            good = {i for i, q in also.items() if np.linalg.norm(cam.project(tags[i]) - q, axis=1).mean() < near}
            key = (len(good), -cam.rms)
            if best is None or key > best[0]:
                best = (key, cam, good)
    if best is None:
        raise RuntimeError("no camera fits the tags that were pointed out")
    _, cam, good = best
    for i in good:
        img[i], obj[i] = read[i], tags[i]
    cam = _solve(obj, img, size, cam) or cam
    return _checked(cam, obj, img, size, [f"pointed out: {sorted(points)}, read: {sorted(good)}"]), {i: read[i] for i in good}


def _checked(cam, obj, img, size, notes):
    """The camera with its notes, if tags left out of the fit still land near their place; RuntimeError if not."""
    held = _held_out(obj, img, size, cam)
    cam.notes = notes + [f"held out: {held}"]
    typical = float(np.median([np.inf if v is None or v != v else v for v in held.values()]))
    if typical > MAX_RESIDUAL * size[0] / 1920:
        raise RuntimeError(f"a camera fits the {len(img)} tags, but not reliably: a tag left out of the fit lands {typical:.0f} px off.  " +
                           "  ".join(cam.notes))
    return cam


def _held_out(obj, img, size, start) -> dict:
    """For each tag, how far off (px) it lands with a camera fitted to all the others: the honest error, largest at the rim."""
    out = {}
    for h in obj:
        cam = _solve({i: obj[i] for i in obj if i != h}, {i: img[i] for i in img if i != h}, size, start)
        out[h] = None if cam is None else round(float(np.linalg.norm(cam.project(obj[h]) - img[h], axis=1).mean()), 1)
    return out


def draw_field(img, cam: Camera):
    """The field's edge, centre line, 1 m ticks, hubs and tags drawn over the picture, to check a camera by eye."""
    img = img.copy()
    L, W = core.FIELD_W_M, core.FIELD_H_M

    def line(a, b, col, n=60):
        p = cam.project(np.linspace(a, b, n))
        for q, r in zip(p[:-1], p[1:]):
            if np.isfinite([q, r]).all() and max(np.abs(q).max(), np.abs(r).max()) < 5000:
                cv2.line(img, tuple(np.round(q).astype(int).tolist()), tuple(np.round(r).astype(int).tolist()), col, 1, cv2.LINE_AA)
    green, orange = (80, 255, 80), (0, 170, 255)
    for a, b in (((0, 0), (L, 0)), ((L, 0), (L, W)), ((L, W), (0, W)), ((0, W), (0, 0)), ((L / 2, 0), (L / 2, W))):
        line((*a, 0), (*b, 0), green)
    for x in range(1, int(L) + 1):
        line((x, 0, 0), (x, 0.25, 0), green, 2)
    for hx in HUBS_X:
        c = [(hx + sx * HUB_HALF, HUB_Y + sy * HUB_HALF) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        for a, b in zip(c, c[1:] + c[:1]):
            line((*a, 0), (*b, 0), orange, 10)
    for i, o in load_tags().items():
        if i in cam.tags:
            for a, b in zip(o, np.roll(o, -1, 0)):
                line(a, b, (255, 0, 255), 2)
            p = cam.project(o)[0]
            cv2.putText(img, str(i), (int(p[0]), int(p[1]) - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 255), 1, cv2.LINE_AA)
    return img


def main():
    ap = argparse.ArgumentParser(description="Find the broadcast camera from the AprilTags in a match video (experimental).")
    ap.add_argument("video")
    ap.add_argument("--start", type=float, required=True, help="video second the match starts at")
    ap.add_argument("--end", type=float, required=True)
    ap.add_argument("--points", default="", help="when the tags are too small to read: 'tag:x,y tag:x,y ...', the middle of at least 3 tags")
    ap.add_argument("--save-ref", metavar="NAME", help="keep this camera in camera_refs/ for the event's other matches")
    ap.add_argument("--out", default=".")
    a = ap.parse_args()
    points = {int(k): tuple(float(v) for v in xy.split(",")) for k, xy in (w.split(":") for w in a.points.split())}
    cam, med = calibrate(a.video, a.start, a.end, points)
    base = Path(a.out) / (Path(a.video).stem + "_camera")
    base.parent.mkdir(parents=True, exist_ok=True)
    cam.save(f"{base}.json")
    cv2.imwrite(f"{base}.png", draw_field(med, cam))
    if a.save_ref:
        if med.shape[1] != 1920:
            ap.error("a kept camera must come from a 1080p video")
        REFS.mkdir(exist_ok=True)
        cam.save(REFS / f"{a.save_ref}.json")
        cv2.imwrite(str(REFS / f"{a.save_ref}.jpg"), cv2.cvtColor(med, cv2.COLOR_BGR2GRAY), [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(f"camera at {np.round(cam.position, 2)} m, focal length {cam.K[0, 0]:.0f} px, fit {cam.rms:.2f} px, {len(cam.tags)} tags {cam.tags}")
    print("\n".join(cam.notes))
    print(f"{base}.json")


if __name__ == "__main__":
    main()

"""
The other robots of a match on the dashboard's field: where they were and when, as drawn by dash_left.GuiPanel.

Only positions are handled here.  Finding the robots in the video is robot_tracks.py's work, which uses Team 3128's AGPL models; this
module uses none of that code or those models, and is the only part of it Scope2429 Web gets (its tools/sync_scope2429.py leaves the rest out).

  app_file(video)   what robot_tracks.py --app wrote for a video on this computer, timed in seconds of that video: the desktop's preview and MP4
  a .robots.json    the same for one robot log, timed from the start of the match, so it needs neither the video nor its sync.  Made with

                        python helpers/field_robots.py --log <match.wpilog> --video <match video> --out <folder>

                    and uploaded on the match's page of Scope2429 Web.  It names its log by the first 16 hex digits of the file's SHA-256,
                    which is also the match's id there, so it cannot end up on another match.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

import core

APP_VERSION = 1
JSON_VERSION = 1
MAX_SAMPLES = 6000                                   # 10 minutes at 10 a second: a file with more is not one of ours
HIDDEN, SEEN, HELD = 0, 1, 2                         # not shown, seen, hidden for a moment


class FieldRobots:
    """t: log times (n); teams: 6 numbers, red first; xy: 6 x n x 2 field metres; show: 6 x n of HIDDEN / SEEN / HELD."""
    OURS, HOLD_S, TRAIL_S = 2429, 2.0, 2.0

    def __init__(self, t, teams, xy, show):
        self.t, self.teams, self.xy, self.show = np.asarray(t, float), [int(v) for v in teams], np.asarray(xy, float), np.asarray(show, int)

    @classmethod
    def from_tracks(cls, z, t):
        """From robot_tracks.py's arrays: a robot is shown only where its number is known, and through gaps of up to HOLD_S."""
        show = np.where(z["seen"] & z["named"], SEEN, HIDDEN)
        for k in range(6):
            i = np.flatnonzero(z["seen"][k])
            for a, b in zip(i[:-1], i[1:]):
                if 1 < b - a and t[b] - t[a] <= cls.HOLD_S and show[k, a] and show[k, b]:
                    show[k, a + 1:b] = HELD
        return cls(t, z["teams"], z["xy"], show)

    def _index(self, t: float):
        if not len(self.t) or not self.t[0] - 0.2 <= t <= self.t[-1] + 0.2:
            return None
        return int(np.argmin(np.abs(self.t - t)))

    def at(self, t: float):
        """[(team, is blue, x, y, seen)] at a log time."""
        i = self._index(t)
        return [] if i is None else [(team, k > 2, *self.xy[k, i], self.show[k, i] == SEEN) for k, team in enumerate(self.teams)
                                     if self.show[k, i] and team != self.OURS]

    def trails(self, t: float):
        """[(is blue, points n x 2)]: where each robot that is shown now was in the last TRAIL_S, back to where it was last not shown."""
        i, out = self._index(t), []
        if i is not None:
            a = min(int(np.searchsorted(self.t, t - self.TRAIL_S)), i)
            for k, team in enumerate(self.teams):
                if team != self.OURS and self.show[k, i]:
                    off = np.flatnonzero(self.show[k, a:i + 1] == HIDDEN)
                    out.append((k > 2, self.xy[k, a + (off[-1] + 1 if len(off) else 0):i + 1]))
        return out


# ------------------------------------------------------------------ on this computer, by video
def app_file(video) -> Path:
    return core.CACHE_DIR / f"{Path(video).stem}_field_robots.npz"


def load_for_app(video, ml, offset: float, rate: float):
    """The FieldRobots made with robot_tracks.py --app for this video, or None."""
    if not video or not app_file(video).exists():
        return None
    z = np.load(app_file(video))
    return FieldRobots.from_tracks(z, ml.t_ref + (z["t"] - offset) / rate) if int(z["version"]) == APP_VERSION else None


# ------------------------------------------------------------------ for Scope2429 Web, by robot log
def log_id(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()[:16]


def to_json(robots: FieldRobots, t_ref: float, of_log: str) -> str:
    out = {"scope2429_robots": JSON_VERSION, "log": of_log, "teams": robots.teams, "t": [round(float(v), 2) for v in robots.t - t_ref], "robots": []}
    for k in range(6):
        on = robots.show[k] != HIDDEN
        out["robots"].append({"show": "".join(str(int(v)) for v in robots.show[k]),
                              **{c: [round(float(v), 2) if s else None for v, s in zip(robots.xy[k, :, j], on)] for j, c in enumerate("xy")}})
    return json.dumps(out, separators=(",", ":"))


def parse(data) -> dict:
    """The contents of a .robots.json, every value checked (it can come from an upload): {"log", "teams", "t", "xy", "show"}.  ValueError if not."""
    def no_constant(_):
        raise ValueError
    try:
        d = json.loads(data, parse_constant=no_constant)
        if d["scope2429_robots"] != JSON_VERSION:
            raise ValueError
        t, teams, robots = d["t"], d["teams"], d["robots"]
        n = len(t)
        if not (isinstance(d["log"], str) and 2 <= n <= MAX_SAMPLES and len(teams) == len(robots) == 6):
            raise ValueError
        if not all(type(v) is int and 0 < v < 100000 for v in teams):
            raise ValueError
        times = np.array([float(v) for v in t])
        if not (np.isfinite(times).all() and np.all(np.diff(times) > 0) and abs(times).max() < 3600):
            raise ValueError
        xy, show = np.full((6, n, 2), np.nan), np.zeros((6, n), int)
        for k, r in enumerate(robots):
            if not (len(r["show"]) == len(r["x"]) == len(r["y"]) == n and set(r["show"]) <= set("012")):
                raise ValueError
            show[k] = [int(c) for c in r["show"]]
            for j, c in enumerate("xy"):
                xy[k, :, j] = [np.nan if v is None else float(v) for v in r[c]]
        there = xy[show != HIDDEN]
        if not (np.isfinite(there).all() and (there.size == 0 or (there.min() > -2 and there.max() < 20))):
            raise ValueError
    except (ValueError, KeyError, TypeError, IndexError, OverflowError, RecursionError):
        raise ValueError("that is not a robot positions file made by Scope2429 (field_robots.py)") from None
    return {"log": d["log"], "teams": teams, "t": times, "xy": xy, "show": show}


def load(path, ml) -> FieldRobots:
    """A .robots.json for a loaded log."""
    d = parse(Path(path).read_bytes())
    return FieldRobots(ml.t_ref + d["t"], d["teams"], d["xy"], d["show"])


def main():
    ap = argparse.ArgumentParser(description="Write the robots found in a match video as a .robots.json for Scope2429 Web.")
    ap.add_argument("--log", required=True)
    ap.add_argument("--video", required=True, help="the video robot_tracks.py was run on with --app")
    ap.add_argument("--offset", type=float, help="video second at which autonomous starts (default: found from the hub arrows)")
    ap.add_argument("--out", default=".")
    a = ap.parse_args()
    import arrows
    import webcast
    ml = core.load_match_log(a.log, [])
    offset = a.offset
    if offset is None:
        # the arrows, not the app's saved offset: against 2429's own log they were within 0.25 s on three matches, saved ones up to 2.8 s off
        saved = (core.load_settings().get("per_log") or {}).get(Path(a.log).name) or {}
        lit = arrows.find_start(a.video, estimate=float(saved.get("offset") or 6.0),
                                auto_s=(ml.auto_end - ml.auto_start) if ml.auto_end and ml.auto_start is not None else None)
        if lit is None:
            ap.error("the start of the match was not found in the video: give it with --offset")
        offset = lit["time"]
    robots = load_for_app(a.video, ml, offset, webcast.clock_rate(a.video, ml, offset))
    if robots is None:
        ap.error("no robots have been found in this video yet: run robot_tracks.py with --app first")
    out = Path(a.out) / (Path(a.log).stem + ".robots.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    text = to_json(robots, ml.t_ref, log_id(a.log))
    parse(text)
    out.write_text(text, encoding="utf-8")
    shown = {t: f"{(robots.show[k] != HIDDEN).mean():.0%}" for k, t in enumerate(robots.teams) if t != robots.OURS}
    print(f"{out}  ({len(text) / 1024:.0f} KB; match starts at {offset:.2f} s of the video; shown: {shown})")


if __name__ == "__main__":
    main()

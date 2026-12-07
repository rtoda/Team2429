"""
Robot tracks on the field -> the per-team numbers Scout2429's role scores read (scoring.ROLE_SOURCES `video` entries).

Pure Python, no GPU: analyze.py turns a match video into tracks, this turns tracks into behaviour.  Tested on its own (tests/test_zones.py).

A track is a list of (t, x, y): seconds since the match started (auto starts at 0) and metres in WPILib field coordinates (blue alliance
wall at x = 0, red at x = FIELD_X).  The 2026 REBUILT zones as metres along x; CHECK THEM against the official field drawings before
trusting the shares (they are from the game manual's overview figures, rounded):
"""
from __future__ import annotations

import math

FIELD_X, FIELD_Y = 16.54, 8.07
ZONE_X = 4.03                  # each alliance zone runs from its wall to its hub line
AUTO_END, TELEOP_START, MATCH_END = 20.0, 23.0, 163.0
NEAR_M = 1.5                   # "playing defense" = in the opponents' zone within this distance of one of their robots


def zone(x: float, color: str) -> str:
    """'own' / 'neutral' / 'opp' for a robot of alliance `color` at field x."""
    if x <= ZONE_X:
        return "own" if color == "blue" else "opp"
    if x >= FIELD_X - ZONE_X:
        return "own" if color == "red" else "opp"
    return "neutral"


def _at(track: list, t: float):
    """The track's position at time t (nearest sample within 0.5 s), or None."""
    best = min(track, key=lambda p: abs(p[0] - t), default=None)
    return best if best and abs(best[0] - t) <= 0.5 else None


def metrics(tracks: dict, colors: dict, dt: float = 0.25) -> dict:
    """{team: {...}} from {team: track} and {team: "red"|"blue"}.  Shares are fractions of teleop time the robot was SEEN (not of the
    whole match), so a robot hidden behind the hub part of the time is not counted as idle.
        shoot_share    time in its own alliance zone (where fuel is shot into its hub)
        feed_share     time in the neutral zone (where fuel is collected and passed toward partners)
        opp_share      time in the opponents' zone
        defense_share  time in the opponents' zone within NEAR_M of an opponent robot
        speed          mean speed while moving (m/s), a stand-in for driving
        seen           fraction of teleop the robot was tracked (low = treat the rest with care)
    plus the autonomous metrics of auto_metrics()."""
    out = {}
    steps = [TELEOP_START + i * dt for i in range(int((MATCH_END - TELEOP_START) / dt))]
    for team, tr in tracks.items():
        if team not in colors:                 # a misread bumper number, or a hand-made tracks file naming a team not in this match
            continue
        tr = sorted(tr)
        c = colors[team]
        opps = [o for o, oc in colors.items() if oc != c and o in tracks]
        seen = own = neutral = opp = near = 0
        for t in steps:
            p = _at(tr, t)
            if not p:
                continue
            seen += 1
            z = zone(p[1], c)
            own += z == "own"
            neutral += z == "neutral"
            if z == "opp":
                opp += 1
                for o in opps:
                    q = _at(tracks[o], t)
                    if q and math.hypot(q[1] - p[1], q[2] - p[2]) <= NEAR_M:
                        near += 1
                        break
        speeds = []
        for a, b in zip(tr, tr[1:]):
            if TELEOP_START <= a[0] and b[0] <= MATCH_END and 0 < b[0] - a[0] <= 0.6:
                v = math.hypot(b[1] - a[1], b[2] - a[2]) / (b[0] - a[0])
                if 0.2 < v < 7.0:                                     # parked, or a tracker jump
                    speeds.append(v)
        rec = auto_metrics(tr, c)
        if seen:
            rec.update({"shoot_share": round(own / seen, 3), "feed_share": round(neutral / seen, 3), "opp_share": round(opp / seen, 3),
                        "defense_share": round(near / seen, 3), "speed": round(sum(speeds) / len(speeds), 2) if speeds else None,
                        "seen": round(seen / len(steps), 3)})
        rec = {k: v for k, v in rec.items() if v is not None}
        if rec:
            out[team] = rec
    return out


def lane(y: float, color: str) -> int:
    """0 = left, 1 = centre, 2 = right, as that alliance's drivers see the field (blue looks toward +x, so its left is +y;
    red looks toward -x, so its left is -y)."""
    third = min(2, max(0, int(y / (FIELD_Y / 3))))                  # 0 = low y
    return 2 - third if color == "blue" else third


def auto_metrics(track: list, color: str) -> dict:
    """How a robot ran its autonomous: where it started and where it went (the Strategy page uses these to find each robot's best auto
    and to keep partners out of each other's way).
        auto_lane     starting lane, 0 left / 1 centre / 2 right from its drivers' view (first sighting in the first second)
        auto_neutral  fraction of auto spent in the neutral zone (going for the fuel in the middle of the field)
        auto_dist     metres driven in auto"""
    pts = [p for p in track if 0 <= p[0] <= AUTO_END]
    if not pts:
        return {}
    out = {}
    if pts[0][0] <= 1.0:
        out["auto_lane"] = lane(pts[0][2], color)
    out["auto_neutral"] = round(sum(zone(p[1], color) == "neutral" for p in pts) / len(pts), 3)
    out["auto_dist"] = round(sum(math.hypot(b[1] - a[1], b[2] - a[2]) for a, b in zip(pts, pts[1:]) if b[0] - a[0] <= 0.6), 1)
    return out

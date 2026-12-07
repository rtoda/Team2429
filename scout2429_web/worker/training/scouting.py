"""
Defence and cycles per team, from follow.py's tracks mapped onto the field (heatmap.py's mapping).

    python scouting.py out/tracks.json        -> prints the table, writes out/scouting.json and out/cycles.png

Zones along the field (x, m from the blue alliance wall; REBUILT 2026, hubs at x = 4.63 and 11.92, 1.19 m square):

    blue alliance zone   x < 4.0   (wall side of the blue hub: where blue scores)
    red alliance zone    x > 12.5
    the rest             the hubs, bumps, trenches and the neutral zone between them

defence   time a team spent in the OPPOSING alliance zone, and in the opposing half (x past the centre line).  Only the time
          the robot was named counts, so a robot named half the match has half its time seen.
cycle     out of its own alliance zone (past its hub, to collect fuel) and back: one cycle runs from one return home to the next.
          Counted only in teleop (from 20 s), and only when the robot was seen all the way round (no gap over CYCLE_GAP s):
          with a longer gap it may have made a trip nobody saw, and the time would be wrong.  The zone edges have a margin
          (HOME / OUT), so a robot hovering at its hub does not count as leaving.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

import follow
import heatmap as hm

MID = hm.L / 2
HOME = {"blue": lambda x: x < 4.0, "red": lambda x: x > 12.5}      # in its own alliance zone
OUT = {"blue": lambda x: x > 5.4, "red": lambda x: x < 11.1}       # clearly past its own hub
THEIR_ZONE = {"blue": lambda x: x > 12.5, "red": lambda x: x < 4.0}
THEIR_HALF = {"blue": lambda x: x > MID, "red": lambda x: x < MID}
TELEOP = 20.0
CYCLE_GAP = 4.0       # s unseen allowed inside a counted cycle
SMOOTH = 1.0          # s, median of x over this window (positions jitter by a box or two)


def timelines(tracks):
    """{(colour, team): (t, x, y) arrays} of where each named robot was, at most one place per moment."""
    Hi = np.linalg.inv(hm.homography())
    tl: dict = {}
    for k, items in follow.shown(tracks).items():
        for tr, i in items:
            if tr.team:
                tl.setdefault((tr.color, tr.team), []).append((k / follow.HZ, *tr.pts[i][1:]))
    out = {}
    for key, s in tl.items():
        s.sort()
        t = np.array([a[0] for a in s])
        xy = hm.to_field([a[1:] for a in s], Hi)
        half = int(SMOOTH * follow.HZ / 2)
        x = np.array([np.median(xy[max(0, i - half):i + half + 1, 0]) for i in range(len(t))])
        out[key] = (t, x, xy[:, 1])
    return out


def cycles(colour, t, x):
    """[(start, end)] of the complete cycles seen: home -> out -> home, each a return home to the next."""
    state, home_at, been_out, last_t, found = None, None, False, None, []
    for ti, xi in zip(t, x):
        if last_t is not None and ti - last_t > CYCLE_GAP:
            home_at, been_out = None, False        # lost it: start again at the next return home
        last_t = ti
        if HOME[colour](xi):
            if state != "home":
                if home_at is not None and been_out and home_at >= TELEOP:
                    found.append((home_at, ti))
                home_at, been_out = ti, False
            state = "home"
        elif OUT[colour](xi):
            state, been_out = "out", been_out or home_at is not None
    return found


def analyse(tracks):
    dt = 1.0 / follow.HZ
    rows = {}
    for (colour, team), (t, x, _y) in sorted(timelines(tracks).items()):
        cy = cycles(colour, t, x)
        lengths = [b - a for a, b in cy]
        rows[team] = {
            "alliance": colour,
            "named_s": round(len(t) * dt, 1),
            "their_zone_s": round(sum(THEIR_ZONE[colour](v) for v in x) * dt, 1),
            "their_half_s": round(sum(THEIR_HALF[colour](v) for v in x) * dt, 1),
            "home_s": round(sum(HOME[colour](v) for v in x) * dt, 1),
            "cycles": len(cy),
            "cycle_s": [round(v, 1) for v in lengths],
            "cycle_median_s": round(float(np.median(lengths)), 1) if lengths else None,
            "cycle_times": [[round(a, 1), round(b, 1)] for a, b in cy],
        }
        r = rows[team]
        r["their_zone_share"] = round(r["their_zone_s"] / r["named_s"], 2) if r["named_s"] else 0.0
    return rows


def table(rows):
    lines = [f"{'team':>6} {'all.':5} {'named':>6} | {'in their zone':>14} {'in their half':>14} | {'cycles':>6} {'median':>7}  each (s)",
             "-" * 96]
    for team, r in sorted(rows.items(), key=lambda kv: (kv[1]["alliance"], -kv[1]["their_zone_share"])):
        lines.append(f"{team:>6} {r['alliance']:5} {r['named_s']:5.0f}s | {r['their_zone_s']:5.0f}s ({r['their_zone_share']:4.0%}) "
                     f"{r['their_half_s']:9.0f}s     | {r['cycles']:>6} {('%.0fs' % r['cycle_median_s']) if r['cycle_median_s'] else '-':>7}  "
                     f"{', '.join('%.0f' % v for v in r['cycle_s'])}")
    return "\n".join(lines)


def chart(tracks, rows, png, title=""):
    """Each team's place along the field over the match, its zones shaded and the counted cycles marked: to check by eye."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    tl = timelines(tracks)
    order = sorted(tl, key=lambda k: (k[0] != "red", k[1]))
    fig, axes = plt.subplots(len(order), 1, figsize=(13, 1.7 * len(order) + 1), sharex=True, dpi=110, facecolor="white")
    axes = np.atleast_1d(axes)
    for ax, (colour, team) in zip(axes, order):
        t, x, _ = tl[(colour, team)]
        col = hm.BLUE if colour == "blue" else hm.RED
        ax.axhspan(0, 4.0, color=hm.BLUE, alpha=0.08, lw=0)
        ax.axhspan(12.5, hm.L, color=hm.RED, alpha=0.08, lw=0)
        ax.axhline(MID, color=hm.MUTED, lw=0.6, ls="--")
        gaps = np.where(np.diff(t) > CYCLE_GAP)[0] + 1
        for seg_t, seg_x in zip(np.split(t, gaps), np.split(x, gaps)):
            ax.plot(seg_t, seg_x, color=col, lw=2)
        for a, b in rows[team]["cycle_times"]:
            ax.annotate("", xy=(b, 15.6), xytext=(a, 15.6), arrowprops=dict(arrowstyle="<->", color=hm.INK, lw=1))
            ax.text((a + b) / 2, 15.9, f"{b - a:.0f}s", ha="center", va="bottom", fontsize=8, color=hm.INK)
        ax.axvline(TELEOP, color=hm.MUTED, lw=0.6)
        ax.set_ylim(0, 17.5)
        ax.set_yticks([2, MID, 14.5], ["blue zone", "centre", "red zone"], fontsize=8, color=hm.MUTED)
        r = rows[team]
        ax.set_title(f"{team} ({colour})   {r['cycles']} cycles seen"
                     + (f", median {r['cycle_median_s']:.0f} s" if r["cycle_median_s"] else "")
                     + f"   |   {r['their_zone_s']:.0f} s in the opposing zone", loc="left", fontsize=10, color=hm.INK)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
    axes[-1].set_xlabel("match time (s)   (auto until 20 s; line breaks = robot not named)", color=hm.MUTED)
    axes[-1].set_xlim(0, follow.MATCH)
    fig.suptitle(title or "Where each robot was along the field", x=0.06, ha="left", fontsize=14, color=hm.INK)
    fig.tight_layout()
    fig.savefig(png, bbox_inches="tight", facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("tracks", help="tracks.json from follow.py")
    ap.add_argument("--title", default="")
    a = ap.parse_args()
    p = Path(a.tracks)
    tracks = hm.load(p)
    rows = analyse(tracks)
    print(table(rows))
    p.with_name("scouting.json").write_text(json.dumps({str(k): v for k, v in rows.items()}, indent=1))
    chart(tracks, rows, p.with_name("cycles.png"), a.title)
    print("wrote", p.with_name("scouting.json"), p.with_name("cycles.png"))

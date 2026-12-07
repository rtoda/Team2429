"""
Where the robots went, top-down: follow.py's tracks mapped from the broadcast camera onto the field, as heatmaps of time spent.

    python heatmap.py out/tracks.json                      -> out/heatmap.png
    python heatmap.py out/tracks.json --check frame.png    -> also draws the field grid over a frame of the wide camera, to see
                                                              whether the mapping fits this broadcast

The mapping is a homography fitted to field landmarks seen in the wide top camera of the FIRST Championship split screen
(calibrated on the Daly division broadcast, 2026; field and hub positions from the 2026 AprilTag layout,
2026-rebuilt-welded_json).  The lens is wide, so it is good to a few tens of cm in the middle of the field and worse near the
alliance walls; the near corners by the alliance walls are out of the camera's view.  Another division's camera, or another
event, needs its own FIELD_PTS (check with --check).

Each robot is placed at its bumper's bottom centre (where it touches the carpet).  What is counted is what follow.py shows: at
most three robots per alliance at a time.  The alliance maps count every robot followed; the team maps only the time the
robot was named.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

import follow

L, W = 16.541, 8.069                     # field, m (x from the blue alliance wall, y from the near side of the camera)
HUBS = ((4.626, 4.035), (11.915, 4.035))
HUB = 1.194                              # hub footprint, m
FIELD_PTS = [((935, 212), (L / 2, W)),          # (px in the wide-camera crop) <-> (m on the field)
             ((932, 500), (L / 2, 0.0)),        # centre line at the far and the near wall
             ((517, 347), (4.626, 3.43)),       # blue hub, near face, at the floor
             ((1345, 357), (11.915, 3.43)),     # red hub
             ((320, 208), (0.0, W)),            # far wall at the blue and the red alliance wall
             ((1560, 210), (L, W))]
CELL = 0.25                              # m
BLUR = 0.35                              # m, smoothing

BLUE, RED, GREY = "#2a6fdb", "#d6403a", "#e8e8e8"
INK, MUTED = "#222222", "#6b6b6b"


def homography():
    img = np.float32([p for p, _ in FIELD_PTS])
    fld = np.float32([f for _, f in FIELD_PTS])
    return cv2.findHomography(fld, img, 0)[0]       # field -> image


def to_field(xy, H_inv):
    return cv2.perspectiveTransform(np.float32(xy).reshape(-1, 1, 2), H_inv).reshape(-1, 2)


def grid(points):
    """Seconds spent per CELL x CELL square, smoothed: points are field positions, each one sample (1 / follow.HZ s)."""
    nx, ny = int(np.ceil(L / CELL)), int(np.ceil(W / CELL))
    g = np.zeros((ny, nx), np.float32)
    for x, y in points:
        if 0 <= x < L and 0 <= y < W:
            g[int(y / CELL), int(x / CELL)] += 1.0 / follow.HZ
    s = BLUR / CELL
    return cv2.GaussianBlur(g, (0, 0), s) if s > 0 else g


def load(path):
    out = []
    for j in json.load(open(path))["tracks"]:
        t = follow.Track.__new__(follow.Track)
        t.id, t.color, t.pts = j["id"], j["color"], [tuple(p) for p in j["pts"]]
        t.team = int(j["team"]) if j["team"] not in (None, "") else None
        t.votes = {(int(k) if k.isdigit() else k): v for k, v in j["votes"].items()}
        t.boxes = [tuple(b) for b in j.get("boxes", [])]
        out.append(t)
    return out


def draw(tracks, png, title=""):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    H_inv = np.linalg.inv(homography())
    pos = {"red": [], "blue": []}
    team_pos: dict = {}
    # an unnamed box that does not look like a robot (a scrap of colour, a fixture parked in one place) is not counted
    fake = {id(tr) for tr in tracks if not tr.team and not follow.robot_like(tr, tracks)}
    for _k, items in follow.shown(tracks).items():
        for tr, i in items:
            if id(tr) in fake:
                continue
            p = tr.pts[i][1:]
            pos[tr.color].append(p)
            if tr.team:
                team_pos.setdefault((tr.color, tr.team), []).append(p)
    gf = {c: grid(to_field(v, H_inv)) if v else grid([]) for c, v in pos.items()}
    teams = {k: grid(to_field(v, H_inv)) for k, v in team_pos.items()}

    seq = {c: LinearSegmentedColormap.from_list(c, ["#ffffff", col]) for c, col in (("blue", BLUE), ("red", RED))}
    div = LinearSegmentedColormap.from_list("div", [RED, GREY, BLUE])
    extent = (0, L, 0, W)

    def field(ax, label=""):
        ax.set_xlim(-0.2, L + 0.2)
        ax.set_ylim(-0.2, W + 0.2)
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        for s in ax.spines.values():
            s.set_visible(False)
        ax.add_patch(plt.Rectangle((0, 0), L, W, fill=False, ec=INK, lw=1.2))
        ax.plot([L / 2, L / 2], [0, W], color=MUTED, lw=0.8, ls="--")
        for (hx, hy), col in zip(HUBS, (BLUE, RED)):
            ax.add_patch(plt.Rectangle((hx - HUB / 2, hy - HUB / 2), HUB, HUB, fill=False, ec=col, lw=1.4))
        ax.plot([0, 0], [0, W], color=BLUE, lw=4, solid_capstyle="butt")
        ax.plot([L, L], [0, W], color=RED, lw=4, solid_capstyle="butt")
        if label:
            ax.set_title(label, loc="left", fontsize=11, color=INK)

    fig = plt.figure(figsize=(14, 15), dpi=110, facecolor="white")
    gs = fig.add_gridspec(4, 6, height_ratios=[6.2, 3.3, 2.1, 2.1], hspace=0.32, wspace=0.12)
    fig.suptitle(title or "Where the robots went", x=0.07, y=0.925, ha="left", fontsize=16, color=INK)

    # 1. both alliances: blue minus red seconds
    ax = fig.add_subplot(gs[0, :])
    d = gf["blue"] - gf["red"]
    v = max(1e-6, float(np.percentile(np.abs(d), 99.5)))
    im = ax.imshow(d, origin="lower", extent=extent, cmap=div, vmin=-v, vmax=v, interpolation="bilinear")
    field(ax, "Blue vs red: where each alliance spent more time")
    cb = fig.colorbar(im, ax=ax, fraction=0.02, pad=0.01)
    cb.set_label("seconds (blue more  /  red more)", color=MUTED)
    cb.ax.tick_params(colors=MUTED)

    # 2. each alliance
    for col, c0, c1 in (("blue", 0, 3), ("red", 3, 6)):
        ax = fig.add_subplot(gs[1, c0:c1])
        g = gf[col]
        im = ax.imshow(g, origin="lower", extent=extent, cmap=seq[col], vmin=0, vmax=max(g.max(), 1e-6), interpolation="bilinear")
        secs = len(pos[col]) / follow.HZ
        field(ax, f"{col.capitalize()} alliance  ({secs:.0f} robot-seconds followed)")
        cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01, orientation="horizontal")
        cb.set_label("seconds per 0.25 m square", color=MUTED)
        cb.ax.tick_params(colors=MUTED)

    # 3. each team (only while named), alliance colour; one shared scale per alliance
    al = {}
    for (col, team), g in teams.items():
        al.setdefault(col, []).append((team, g))
    for row, col in ((2, "blue"), (3, "red")):
        ts = sorted(al.get(col, []))
        vmax = max([g.max() for _, g in ts] + [1e-6])
        for i in range(3):
            ax = fig.add_subplot(gs[row, i * 2:i * 2 + 2])
            if i < len(ts):
                team, g = ts[i]
                ax.imshow(g, origin="lower", extent=extent, cmap=seq[col], vmin=0, vmax=vmax, interpolation="bilinear")
                field(ax, f"{team}  ({len(team_pos[(col, team)]) / follow.HZ:.0f} s named)")
            else:
                field(ax, "")
    fig.text(0.07, 0.035, "Top-down from the broadcast's wide camera; positions are within a few tens of cm mid-field, less near "
             "the alliance walls, and the near corners by the walls are out of view. Team maps count only the time the robot "
             "was named.", fontsize=9, color=MUTED, wrap=True)
    fig.savefig(png, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def check(frame_png, out_png):
    """The field grid (1 m) drawn back over a frame, to see whether FIELD_PTS fit this broadcast."""
    H = homography()
    img = cv2.imread(str(frame_png))

    def line(a, b, c):
        pts = np.float32([[a[0] + (b[0] - a[0]) * s, a[1] + (b[1] - a[1]) * s] for s in np.linspace(0, 1, 40)])
        cv2.polylines(img, [cv2.perspectiveTransform(pts[None], H)[0].astype(np.int32)], False, c, 2)
    for x in np.arange(0, L + 0.01, 1.0):
        line((x, 0), (x, W), (0, 255, 255))
    for y in np.arange(0, W + 0.01, 1.0):
        line((0, y), (L, y), (0, 255, 255))
    for hx, hy in HUBS:
        h = HUB / 2
        for a, b in (((-h, -h), (h, -h)), ((h, -h), (h, h)), ((h, h), (-h, h)), ((-h, h), (-h, -h))):
            line((hx + a[0], hy + a[1]), (hx + b[0], hy + b[1]), (255, 0, 255))
    cv2.imwrite(str(out_png), img)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("tracks", help="tracks.json from follow.py")
    ap.add_argument("--out", help="PNG (default: heatmap.png next to tracks.json)")
    ap.add_argument("--title", default="")
    ap.add_argument("--check", help="a frame of the wide camera (the crop follow.py uses): draws the field grid over it")
    a = ap.parse_args()
    p = Path(a.tracks)
    draw(load(p), a.out or p.with_name("heatmap.png"), a.title)
    print("wrote", a.out or p.with_name("heatmap.png"))
    if a.check:
        check(a.check, p.with_name("field_check.png"))
        print("wrote", p.with_name("field_check.png"))

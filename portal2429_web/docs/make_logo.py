"""The team's blockhead logo in each site's color, for the web apps' icons and the tutorial videos.

The artwork is Red_Blockhead_master.png (next to this script).  Its red fill is swapped for each site's color; the outline, eyes, brows
and mouth are left alone.

    python make_logo.py            writes blockhead-64/96/192.png into each web app's static folder
    python make_logo.py preview    writes logo_preview.png next to this script instead (nothing else is touched)
"""
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

GUI = Path(__file__).resolve().parents[2]
MASTER = Path(__file__).with_name("Red_Blockhead_master.png")
RED = (233, 60, 60)                                              # the master's own red
SITES = {"portal2429_web": (RED, (64, 192)),                     # the team's red
         "scout2429_web": (RED, (64, 96, 192)),
         "gear2429_web": ((253, 205, 5), (64, 96, 192)),         # yellow
         "scope2429_web": ((10, 99, 181), (64, 96, 192))}        # blue


@lru_cache(maxsize=None)
def _master() -> np.ndarray:
    return np.asarray(Image.open(MASTER).convert("RGBA")).astype(float)


def draw(color, size: int = 192) -> Image.Image:
    """The logo on a transparent square, its red turned into `color`."""
    src = _master()
    g = src[..., 1]
    t = np.clip((src[..., 0] - g) / (RED[0] - RED[1]), 0, 1)       # how red a pixel is: 1 in the block, 0 in white and black
    out = src.copy()
    for i in range(3):
        out[..., i] = g + t * (color[i] - g)
    return Image.fromarray(out.round().astype("uint8"), "RGBA").resize((size, size), Image.LANCZOS)


def main() -> None:
    if "preview" in sys.argv:
        sheet = Image.new("RGBA", (192 * len(SITES) + 20, 212), (255, 255, 255, 255))
        for i, (color, _) in enumerate(SITES.values()):
            sheet.alpha_composite(draw(color), (10 + i * 192, 10))
        sheet.save(Path(__file__).with_name("logo_preview.png"))
        return
    for site, (color, sizes) in SITES.items():
        for s in sizes:
            draw(color, s).save(GUI / site / "static" / f"blockhead-{s}.png", optimize=True)
        print(site, sizes)


if __name__ == "__main__":
    main()

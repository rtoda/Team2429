"""The Sim Playground: simulators the team built (a single, standalone HTML page each, often a Claude artifact), kept with a note on what
each one is, for everyone signed in to try.

It is a shelf like the manuals (manuals.py does the storing, in its own folder, <DATA_DIR>/sims), with one difference that matters: a
simulator is a page that runs its own script.  So it is never shown as part of this site.  It is sent with a sandbox policy that gives it an
origin of its own: it can run, draw and load its libraries, but it cannot read anyone's sign-in, the portal's pages or the team sites' data,
and it cannot send anything to them as the person looking at it.  (One thing a sandbox takes away as well: the page's browser storage.  A
simulator that saves settings with localStorage may not remember them.)
"""
from __future__ import annotations

import html
import re
from pathlib import Path

SIM_TYPES = {"html": ("text/html; charset=utf-8", True, "Simulator"), "htm": ("text/html; charset=utf-8", True, "Simulator")}
SIM_NOTE_NEEDED = "add a short note: what the simulator shows, and how to use it"

# A CSP "sandbox" without allow-same-origin: the page runs in an opaque origin of its own (no cookies, no same-site requests to us).
SANDBOX = ("sandbox allow-scripts allow-forms allow-modals allow-popups allow-popups-to-escape-sandbox allow-pointer-lock "
           "allow-downloads")

EXPORT_README = """Team2429 Sim Playground: an export made {when}

files/<id>/<name>   every simulator, as uploaded (open one in a browser to run it)
meta/<id>.json      its note, its title, who added it, when, size and checksum
index.json          all the .json files in one list, to read

To rebuild the playground: unpack this zip into the sims folder of the portal's data folder (on the server, /data/sims in the container),
so that files/ and meta/ land next to each other.  Nothing needs restarting.  Keep the zip somewhere other than the server.
"""


def looks_like_html(head: bytes) -> bool:
    """The start of the file is text with an HTML tag in it (not a renamed program, picture or zip)."""
    if b"\x00" in head:
        return False
    try:
        text = head.decode("utf-8")
    except UnicodeDecodeError as e:
        if e.start < len(head) - 4:                         # only a character cut off at the end of what was read is all right
            return False
        text = head[:e.start].decode("utf-8")
    text = text.lstrip("﻿").lower()
    return bool(re.search(r"<(!doctype html|html|head|body|script|canvas|svg|div|style|meta|title)\b", text))


def title_of(path: Path) -> str:
    """The page's <title>, as people should see it (or "" when it has none)."""
    try:
        text = path.read_bytes()[:200_000].decode("utf-8", "replace")
    except OSError:
        return ""
    m = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", m.group(1)))).strip() if m else ""
    return re.sub(r"[\x00-\x1f\x7f]", "", t)[:120]

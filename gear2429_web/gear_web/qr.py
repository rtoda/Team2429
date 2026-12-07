"""QR codes for the labels, as SVG (segno: pure Python, no image library), so a label prints sharp at any size."""
from __future__ import annotations

import io

import segno


def svg(data: str) -> bytes:
    """Medium error correction: a label that is scratched or half-covered by a lid still scans."""
    buf = io.BytesIO()
    segno.make(data, error="m", micro=False).save(buf, kind="svg", scale=4, border=2, xmldecl=False, dark="#000", light="#fff")
    return buf.getvalue()

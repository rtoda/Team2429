"""Reading what was bought off a stored invoice or receipt: its text (PDF text, or OCR for photos and scans), then the line items.

    read(path, mime, redact)  ->  {text, how, safe_text, hits, data}   how = "pdf text" | "ocr"
    text_of(path, mime)  ->  (text, how)
    parse(text, vendor)  ->  {vendor, date, order_no, total, subtotal, lines: [{sku, description, qty, unit_price, total}], check}

The vendors the team buys from most have their own readers (WCP, REV, AndyMark, McMaster-Carr, DigiKey, Amazon, Ace Hardware, and
Shopify-style order e-mails such as Carbide 3D); anything else goes through a general reader that keeps only lines whose
quantity × price matches their total.  `check` is "" when the lines add up to the document's subtotal, otherwise a short note: the
page then asks someone to look at it.  Everything stays editable; this only saves the typing.

OCR is RapidOCR (ONNX models bundled in the wheel, runs on the CPU, nothing leaves the NAS), loaded the first time it is needed.

Privacy: read(..., redact=True) also finds phone numbers and street addresses (with their city / state / ZIP lines) and returns the
file with them covered by solid black boxes (`data`; None when there was nothing to cover), and the text with them removed
(`safe_text`).  Names are left alone.  Photos are saved again without their EXIF (so no GPS location); PDFs are rebuilt from page
images with the boxes burned in, because a box drawn over PDF text leaves the text underneath.
"""
from __future__ import annotations

import re
import threading
from datetime import date, datetime
from pathlib import Path

MONEY = r"\$?\s?(-?[\d,]*\d\.\d{2})"
_ocr = None
_ocr_lock = threading.Lock()
OCR_THREADS = 2


# ---------------------------------------------------------------------------------------------------------------- privacy
# Phone numbers: (818) 555-0142, 818-555-0142, 818.555.0142, +18185550123, 8185550147, and a 1 + 10-digit number such as a store
# rewards number (which is a phone number).  The area code starts 2-9 (so maker part numbers like 0701075002 are left alone), the
# separators must match (so an Amazon order 111-1234567-… is not a phone), and no digit may touch either end.
PHONE = re.compile(r"(?<![\d-])(?:\+?1[\s.-]?)?(?:\([2-9]\d{2}\)\s?\d{3}[\s.-]?\d{4}|[2-9]\d{2}([\s.-])\d{3}\1\d{4}|[2-9]\d{9})(?![\d-])")
# A street address: house number, street name, street type, and a unit after it.  The longer street types may be glued on (OCR
# reads "1234 MAPLEAVE"); the two-letter ones need a space before them, or "2:04 PM Card" would be a street ending in "rd".
STREET = re.compile(r"(?<![\w.])\d{2,6}\s?(?:[NSEW]\.?\s)?[A-Za-z][A-Za-z .']{0,30}?(?:\s(?:St|Dr|Rd|Ln|Ct|Pl)|\s?(?:Avenue|Ave|Street|"
                    r"Boulevard|Blvd|Drive|Road|Way|Lane|Court|Place|Highway|Hwy|Parkway|Pkwy|Circle|Cir|Terrace|Ter))\b\.?"
                    r"(?:,?\s?(?:#|Apt|Suite|Ste|Unit|Room)\.?\s?[\w-]+)?", re.I)
POBOX = re.compile(r"\bP\.?\s?O\.?\s?Box\s?\d+", re.I)
# City, ST 91214(-1225): the state in capitals (or spelled out for California), five digits and nothing more.
CITY = re.compile(r"(?<![\w])[A-Za-z][A-Za-z .']{1,30}?,?\s?(?:[A-Z]{2}|California)\s?\d{5}(?:-\d{4})?(?![\d])")
PRIVATE = (PHONE, STREET, POBOX, CITY)


def private_spans(s: str) -> list[tuple[int, int]]:
    """Where in this line a phone number or an address is (merged, in order)."""
    spans = sorted((m.start(), m.end()) for pat in PRIVATE for m in pat.finditer(s))
    out: list[list[int]] = []
    for a, b in spans:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def scrub(text: str) -> str:
    """The text with phone numbers and addresses replaced by [removed]."""
    out = []
    for line in text.splitlines():
        for a, b in reversed(private_spans(line)):
            line = line[:a] + "[removed]" + line[b:]
        out.append(line)
    return "\n".join(out)


# ---------------------------------------------------------------------------------------------------------------- text
def text_of(path: Path, mime: str = "") -> tuple[str, str]:
    r = read(path, mime, redact=False)
    return r["text"], r["how"]


def read(path: Path, mime: str = "", redact: bool = True) -> dict:
    """The document's text and how it was read; with redact, also the file with phone numbers and addresses blacked out.
    A PDF with (almost) no text in it is a scan: its pages are OCR'd."""
    suffix = path.suffix.lower()
    out = {"text": "", "how": "unsupported", "safe_text": "", "hits": 0, "data": None}
    if suffix == ".pdf" or "pdf" in mime:
        import pdfplumber
        import pypdfium2
        with pdfplumber.open(str(path)) as pdf:
            pages = pdf.pages[:20]
            text = "\n".join((p.extract_text() or "") for p in pages)
            scanned = len(re.sub(r"\s", "", text)) < 40
            boxes = [] if scanned or not redact else [_pdf_boxes(p) for p in pages]
            sizes = [(float(p.width), float(p.height)) for p in pages]
        doc = pypdfium2.PdfDocument(str(path))
        if scanned:
            imgs = [doc[i].render(scale=2.0).to_pil().convert("RGB") for i in range(min(len(doc), 10))]
            read_pages = [_ocr_image(im) for im in imgs]
            out.update(text="\n".join(t for t, _ in read_pages), how="ocr")
            boxes = [b for _, b in read_pages]
            scale = [1.0] * len(imgs)
        else:
            out.update(text=text, how="pdf text")
            dpi = 170
            if redact and any(boxes):
                imgs = [doc[i].render(scale=dpi / 72).to_pil().convert("RGB") for i in range(len(sizes))]
            scale = [dpi / 72] * len(sizes)
        hits = sum(len(b) for b in boxes) if redact else 0
        if hits:
            from PIL import ImageDraw
            for im, bs, k in zip(imgs, boxes, scale):
                d = ImageDraw.Draw(im)
                for poly in bs:
                    _cover(d, poly, k, 2)
            import io
            buf = io.BytesIO()
            imgs[0].save(buf, "PDF", save_all=True, append_images=imgs[1:], resolution=170 if not scanned else 144)
            out["data"] = buf.getvalue()
        out["hits"] = hits
    elif suffix in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff") or (mime.startswith("image/") and "hei" not in mime):
        from PIL import Image, ImageDraw, ImageOps
        im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        text, boxes = _ocr_image(im)
        out.update(text=text, how="ocr")
        if redact and boxes:
            d = ImageDraw.Draw(im)
            pad = max(2, im.width // 400)
            for poly in boxes:
                _cover(d, poly, 1.0, pad)
            import io
            buf = io.BytesIO()
            if suffix == ".png" or mime == "image/png":
                im.save(buf, "PNG")
            else:
                im.save(buf, "JPEG", quality=88)                 # saved again: no EXIF, so no GPS location either
            out["data"], out["hits"] = buf.getvalue(), len(boxes)
    out["safe_text"] = scrub(out["text"])
    return out


def _cover(draw, poly, k: float, pad: float) -> None:
    """Fill a four-corner box (scaled by k), grown by pad pixels outward from its middle, in solid black."""
    pts = [(x * k, y * k) for x, y in poly]
    cx, cy = sum(x for x, _ in pts) / 4, sum(y for _, y in pts) / 4
    draw.polygon([(x + (pad if x >= cx else -pad), y + (pad if y >= cy else -pad)) for x, y in pts], fill="black")


def _pdf_boxes(page) -> list:
    """The boxes (PDF points, from the top left) around each phone number and address on a text PDF page."""
    found = []
    for ln in page.extract_text_lines(return_chars=True):
        spans = private_spans(ln["text"])
        if not spans:
            continue
        chars = [c for c in ln["chars"] if c["text"].strip()]
        where, k = {}, 0                         # position in the line's text -> its character on the page
        for i, ch in enumerate(ln["text"]):
            if ch.strip() and k < len(chars):
                where[i] = chars[k]
                k += 1
        for a, b in spans:
            cs = sorted((where[i] for i in range(a, b) if i in where), key=lambda c: c["x0"])
            runs: list[list[dict]] = []                 # a line can join two columns: one box per run of characters
            for c in cs:
                if runs and c["x0"] - runs[-1][-1]["x1"] < 2 * (c["bottom"] - c["top"]):
                    runs[-1].append(c)
                else:
                    runs.append([c])
            for r in runs:
                x0, y0, x1, y1 = min(c["x0"] for c in r), min(c["top"] for c in r), max(c["x1"] for c in r), max(c["bottom"] for c in r)
                found.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    return found


def _ocr_image(im) -> tuple[str, list]:
    """OCR one picture: its text put back into lines (boxes whose centres are within half a text height share a line, left to
    right), and the boxes (in this picture's pixels) around each phone number and address it found."""
    global _ocr
    import numpy as np
    k = 1.0
    small = im
    if max(im.size) > 2000:                                  # phone photos: big enough to read, small enough to be quick
        k = 2000 / max(im.size)
        small = im.resize((int(im.width * k), int(im.height * k)))
    with _ocr_lock:
        if _ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            n = OCR_THREADS                          # one thread per CPU core by default: each one holds its own working memory
            _ocr = RapidOCR(det_intra_op_num_threads=n, cls_intra_op_num_threads=n, rec_intra_op_num_threads=n,
                            det_inter_op_num_threads=1, cls_inter_op_num_threads=1, rec_inter_op_num_threads=1)
        res, _ = _ocr(np.asarray(small))
    boxes, private, zip_cut = [], [], []
    for box, txt, _conf in res or []:
        txt = txt.replace("（", "(").replace("）", ")")
        xs, ys = [p[0] / k for p in box], [p[1] / k for p in box]
        boxes.append(((min(ys) + max(ys)) / 2, max(ys) - min(ys), min(xs), txt))
        # cover only that part of the box, by its share of the characters, following the box's own slant (a photo is never
        # quite straight: a rectangle around a tilted box would also cover the line above or below)
        (x0, y0), (x1, y1), (x2, y2), (x3, y3) = [(px / k, py / k) for px, py in box]      # top left, top right, bottom right, bottom left
        for a, b in private_spans(txt):
            if txt[b:b + 1] == "-":                         # "LA CRESCENTA, CA 91214-": the last four ZIP digits went to the next line
                zip_cut.append((max(y2, y3), max(y2, y3) - min(y0, y1)))
            fa, fb = a / len(txt), b / len(txt)
            top = lambda f: (x0 + (x1 - x0) * f, y0 + (y1 - y0) * f)
            bot = lambda f: (x3 + (x2 - x3) * f, y3 + (y2 - y3) * f)
            private.append([top(fa), top(fb), bot(fb), bot(fa)])
    for box, txt, _conf in (res or []) if zip_cut else []:
        top = min(py for _, py in box) / k
        if re.fullmatch(r"\d{4}", txt.strip()) and any(0 <= top - bottom < 2.5 * h for bottom, h in zip_cut):
            private.append([(px / k, py / k) for px, py in box])
    boxes.sort()
    lines, cur, cy, ch = [], [], None, 0.0
    for y, h, x, txt in boxes:
        if cur and abs(y - cy) > max(ch, h) * 0.5:
            lines.append(" ".join(t for _, t in sorted(cur)))
            cur = []
        if not cur:
            cy, ch = y, h
        cur.append((x, txt))
    if cur:
        lines.append(" ".join(t for _, t in sorted(cur)))
    return "\n".join(lines), private


# ---------------------------------------------------------------------------------------------------------------- helpers
def _num(s) -> float:
    try:
        return float(str(s).replace(",", "").replace("$", "").strip())
    except ValueError:
        return 0.0


DATE_LABELS = r"(order placed|order date|invoice date|created on|date)"


def _date(text: str) -> str:
    """The purchase date as YYYY-MM-DD: the first date after a label (Order placed, ORDER DATE, Invoice Date…), else the first date
    in the document that reads as one."""
    text = re.sub(r"0(?=ct(?:ober)?\s?\d)", "O", text)            # OCR reads October as 0ctober
    for m in re.finditer(DATE_LABELS, text, re.I):
        d = _first_date(text[m.end():m.end() + 90])
        if d:
            return d
    return _first_date(text)


def _first_date(text: str) -> str:
    pats = [(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", "mdy4"), (r"\b(\d{4})-(\d{2})-(\d{2})\b", "ymd"),
            (r"\b(\d{1,2})-([A-Za-z]{3})-(\d{4})\b", "dMy"),
            (r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? ?(\d{1,2}), ?(\d{4})\b", "Mdy"),
            (r"\b(\d{1,2})/(\d{1,2})/(\d{2})\b", "mdy2"),
            (r"(\d{2})/(\d{2})/(\d{2})(?=\d{2}:\d{2})", "mdy2")]          # till receipts: 04/07/2608:06:09
    found = []
    for pat, kind in pats:
        for m in re.finditer(pat, text):
            try:
                a, b, c = m.groups()
                if kind == "mdy4":
                    d = date(int(c), int(a), int(b))
                elif kind == "ymd":
                    d = date(int(a), int(b), int(c))
                elif kind == "dMy":
                    d = datetime.strptime(f"{a} {b} {c}", "%d %b %Y").date()
                elif kind == "Mdy":
                    d = datetime.strptime(f"{a[:3]} {b} {c}", "%b %d %Y").date()
                else:
                    d = date(2000 + int(c), int(a), int(b))
            except ValueError:
                continue
            if 2015 <= d.year <= 2040:
                found.append((m.start(), d))
    return min(found)[1].isoformat() if found else ""


def _money_after(text: str, *labels: str) -> float:
    """The amount after the first of these labels that is found (they are in order of preference; the last line with it wins).
    A label starting with * may be anywhere in its line (WCP prints "Package #1 … SUB TOTAL : $ 121.91"); the others start it."""
    lines = [s.strip() for s in text.splitlines()]
    for lab in labels:
        anywhere = lab.startswith("*")
        pat = re.compile((r"\b" if anywhere else r"^") + lab.lstrip("*") + r"\s*:?", re.I)
        best = None
        for s in lines:
            m = pat.search(s)
            if m:
                amounts = re.findall(MONEY, s[m.end():])
                if amounts:
                    best = _num(amounts[0])
        if best is not None:
            return best
    return 0.0


def _line(sku="", description="", qty=1, unit_price=0.0, total=None) -> dict:
    qty = int(qty) if float(qty).is_integer() else float(qty)
    unit_price = round(float(unit_price), 4)
    total = round(float(total if total is not None else qty * unit_price), 2)
    return {"sku": sku.strip(), "description": re.sub(r"\s+", " ", description).strip(" -|,"), "qty": qty, "unit_price": unit_price,
            "total": total}


VENDORS = [("WCP", r"wcproducts|westcoast products|west coast products"), ("REV Robotics", r"revrobotics|rev robotics"),
           ("AndyMark", r"andymark"), ("McMaster-Carr", r"mcmaster"), ("DigiKey", r"digikey|digi-key"), ("Amazon", r"amazon\.com"),
           ("Ace Hardware", r"ace hardware|acehardware|ace store"), ("Home Depot", r"home ?depot"), ("Carbide 3D", r"carbide ?3d"),
           ("CTR Electronics", r"ctr electronics|ctr-electronics"), ("ThriftyBot", r"thriftybot"), ("VEXpro", r"vex ?robotics|vexpro"),
           ("Swyft Robotics", r"swyft"), ("Harbor Freight", r"harbor freight"), ("Lowe's", r"lowe'?s"), ("Grainger", r"grainger")]


def vendor_of(text: str) -> str:
    low = text.lower()
    hits = [(m.start(), name) for name, pat in VENDORS for m in [re.search(pat, low)] if m]
    return min(hits)[1] if hits else ""


# ---------------------------------------------------------------------------------------------------------------- readers
def _wcp_rev(text: str) -> list[dict]:
    """WCP and REV invoices: ITEM  SKU  QTY  $ UNIT  $ TOTAL on one line."""
    out = []
    for s in text.splitlines():
        m = re.match(r"^(.+?)\s+((?:WCP|REV|am)-[\w-]+)\s+(\d+)\s+\$\s?([\d,]+\.\d{2})\s+\$\s?([\d,]+\.\d{2})\s*$", s.strip())
        if m:
            out.append(_line(m[2], m[1], int(m[3]), _num(m[4]), _num(m[5])))
    return out


def _mcmaster(text: str) -> list[dict]:
    """McMaster-Carr: "1 7804K145 description… ordered shipped balance price total", the description running onto the next lines."""
    out, cur = [], None
    for s in text.splitlines():
        s = s.strip()
        m = re.match(r"^(\d{1,3})\s+(\d{2,6}[A-Z]\d{1,6})\s+(.*?)\s+(\d+)\s+(\d+)\s+(\d+)\s+([\d,]+\.\d{2,4})\s+([\d,]+\.\d{2})$", s)
        if m:
            cur = _line(m[2], m[3], int(m[4]), _num(m[7]), _num(m[8]))
            out.append(cur)
        elif cur and s and not re.match(r"^(Merchandise|Sales Tax|Shipping|Total|Payment|Balance|Packing|Federal)\b", s):
            cur["description"] = re.sub(r"\s+", " ", cur["description"] + " " + re.sub(r"\s*\b(Each|Pack|Per|Foot|Feet|Box)\b(\s+\b(Each|Pack|Per|Foot|Feet|Box)\b)*\s*$", "", s)).strip()
        else:
            cur = None
    return out


def _digikey(text: str) -> list[dict]:
    """DigiKey: "1 100 0 100 PART: WM11955-ND DESC: … 0.35800 35.80 T" with the maker's part on the MFG line below."""
    out = []
    for s in text.splitlines():
        s = s.strip()
        m = re.match(r"^\d+\s+(\d+)\s+\d+\s+(\d+)\s+PART:\s*(\S+)\s+DESC:\s*(.*?)\s+([\d,]*\.\d+)\s+([\d,]+\.\d{2})(\s+T)?$", s)
        if m:
            out.append(_line(m[3], m[4], int(m[2]), _num(m[5]), _num(m[6])))
        elif out and s.startswith("MFG") and ":" in s:
            out[-1]["description"] += f" ({s.split(':', 1)[1].strip()})"
    return out


def _andymark(text: str) -> list[dict]:
    """AndyMark: "Name 2 ea $19.90 Item Total: $39.80", the am- number on a following line (sometimes split across two)."""
    out, seen = [], set()
    lines = text.splitlines()
    for i, s in enumerate(lines):
        m = re.match(r"^(.+?)\s+(\d+)(?:\s+ea)?\s+\$([\d,]+\.\d{2})\s+Item Total:\s*\$([\d,]+\.\d{2})", s.strip())
        if not m or (m[1], m[2], m[4]) in seen:              # the page break repeats the line
            continue
        seen.add((m[1], m[2], m[4]))
        after = " ".join(lines[i + 1:i + 4])
        sku = re.search(r"\b(am-\s?[\w]+)", after)
        out.append(_line(re.sub(r"\s", "", sku[1]) if sku else "", m[1], int(m[2]), _num(m[3]), _num(m[4])))
    return out


def _amazon(text: str) -> list[dict]:
    """Amazon's order details page: each item's title, then "Sold by", an optional quantity line, then its price (each)."""
    out = []
    lines = [s.strip() for s in text.splitlines()]
    stops = re.compile(r"^(Arriving|Delivered|Your package|Return or replace|Back to top|Supplied by|Sold by|Order|Ship to|Payment|"
                       r"United States|Grand Total|Estimated tax|collected|Item\(s\)|Shipping|Total|Save|Search Amazon|\$|\d+%|\d+:\d+)", re.I)
    for i, s in enumerate(lines):
        if not s.lower().startswith("sold by"):
            continue
        k = i - 1
        title = []
        while k >= 0 and lines[k] and not stops.match(lines[k]) and len(title) < 4:
            title.insert(0, lines[k])
            k -= 1
        qty, price = 1, None
        for t in lines[i + 1:i + 6]:
            if re.fullmatch(r"\d{1,3}", t):
                qty = int(t)
            m = re.fullmatch(MONEY, t)
            if m:
                price = _num(m[1])
                break
        if title and price is not None:
            out.append(_line("", " ".join(title), qty, price))
    return out


def _ace(text: str) -> list[dict]:
    """Ace Hardware till receipts: "NAME 2@3.59 7.18tx" or "NAME 2.99tx", a UPC line under each.  A name printed again with no price
    is one more of the same (the till prints repeats that way)."""
    out = []
    started = False
    for s in text.splitlines():
        s = s.strip()
        if re.search(r"rewards|normal sale", s, re.I):
            started = True
            continue
        if re.match(r"^SUB\s?TOTAL", s, re.I):
            break
        if not started or not s or re.fullmatch(r"[\d()\s]+", s):
            continue
        m = re.match(r"^(.+?)(\d+)\s?@\s?([\d,]*\.\d{2})\s+([\d,]*\.\d{2})\s?[tf]?x?$", s, re.I)
        if m and _num(m[3]):
            # "#42@3.59 7.18" is "#4" then "2@3.59" with the space lost: the quantity is the total over the price
            qty = max(1, round(_num(m[4]) / _num(m[3])))
            name = m[1] + (m[2][:-len(str(qty))] if m[2].endswith(str(qty)) else m[2])
            out.append(_line("", name, qty, _num(m[3]), _num(m[4])))
            continue
        m = re.match(r"^(.+?)\s+([\d,]*\.\d{2})\s?[tf]?x?$", s, re.I)
        if m:
            out.append(_line("", m[1], 1, _num(m[2])))
            continue
        if out and re.sub(r"\W", "", s).upper() == re.sub(r"\W", "", out[-1]["description"]).upper():
            out[-1]["qty"] += 1
            out[-1]["total"] = round(out[-1]["qty"] * out[-1]["unit_price"], 2)
    merged: list[dict] = []                                    # the same item scanned four times: one line of 4
    for ln in out:
        if merged and merged[-1]["description"] == ln["description"] and merged[-1]["unit_price"] == ln["unit_price"]:
            merged[-1]["qty"] += ln["qty"]
            merged[-1]["total"] = round(merged[-1]["total"] + ln["total"], 2)
        else:
            merged.append(ln)
    return merged


def _shopify(text: str) -> list[dict]:
    """Order e-mails like Carbide 3D's: "1x Shapeoko Maintenance Kit - Shapeoko 3 for $70.00 each"."""
    out = []
    for s in text.splitlines():
        m = re.match(r"^\s*(\d+)\s?[x×]\s+(.+?)\s+for\s+\$([\d,]+\.\d{2})\s+each", s, re.I)
        if m:
            out.append(_line("", m[2], int(m[1]), _num(m[3])))
    return out


SKU = r"((?:WCP|REV|am)-[\w-]+|\d{2,6}[A-Z]\d{1,6}|[A-Z0-9]{2,}-[A-Z0-9-]{2,})"


def _general(text: str) -> list[dict]:
    """Anything else: a line ending "qty  price  total" (dollar signs optional) whose numbers agree, with a part number if one is
    in it."""
    out = []
    for s in text.splitlines():
        s = s.strip()
        m = re.match(r"^(.+?)\s+(\d{1,4})(?:\s+(?:ea|each|pcs|pc))?\s+\$?\s?([\d,]*\d\.\d{2,4})\s+\$?\s?([\d,]*\d\.\d{2})\s*[A-Z]?$", s)
        if not m:
            continue
        qty, unit, tot = int(m[2]), _num(m[3]), _num(m[4])
        if qty <= 0 or abs(qty * unit - tot) > max(0.02, tot * 0.01):
            continue
        desc = m[1]
        sk = re.search(SKU, desc)
        if sk:
            desc = (desc[:sk.start()] + desc[sk.end():]).strip()
        out.append(_line(sk[1] if sk else "", desc, qty, unit, tot))
    return out


READERS = {"WCP": _wcp_rev, "REV Robotics": _wcp_rev, "McMaster-Carr": _mcmaster, "DigiKey": _digikey, "AndyMark": _andymark,
           "Amazon": _amazon, "Ace Hardware": _ace, "Carbide 3D": _shopify}


def parse(text: str, vendor: str = "") -> dict:
    found = vendor_of(text)
    vendor = found or vendor
    reader = READERS.get(vendor)
    lines = reader(text) if reader else []
    if not lines:
        lines = _shopify(text) or _general(text)
    lines = [ln for ln in lines if ln["description"] or ln["sku"]]
    total = _money_after(text, "Total charged to credit card", "Final Total", "Grand Total", "TOTAL")
    subtotal = _money_after(text, "Sales Amount", "Merchandise", "*SUB TOTAL", "SUBTOTAL", r"*Item\(s\) Subtotal", "Subtotal")
    order_no = ""
    for pat in (r"ORDER NO[^\n]*\n\s*(#\s?[\d-]+)", r"Order\s*#\s*:?\s*([\w-]{5,})", r"Invoice\s*#?\s*:?\s*([A-Z]?\d{5,})",
                r"Purchase Order\s+(\w+)"):
        m = re.search(pat, text, re.I)
        if m:
            order_no = m[1].replace(" ", "").lstrip("#")
            break
    got = round(sum(ln["total"] for ln in lines), 2)
    check = ""
    if not lines:
        check = "no items found: add them by hand"
    elif subtotal and abs(got - subtotal) > 0.05 and abs(got - (subtotal - _money_after(text, "*DISCOUNT"))) > 0.05:
        # (WCP counts free items at full price in its SUB TOTAL and takes them off again as a DISCOUNT)
        check = f"items add up to ${got:.2f}, the document says ${subtotal:.2f}: check them"
    return {"vendor": vendor, "date": _date(text), "order_no": order_no, "total": total, "subtotal": subtotal, "lines": lines,
            "check": check}


# ---------------------------------------------------------------------------------------------------------------- separate process
# The website runs the reading in a child process (python -m gear_web.extract), one document at a time: OCR can need several hundred
# MB for a big photo, and if the container's memory limit kills something, it should be this child (that one document fails),
# never the website.
_SECRET_ENV = re.compile(r"KEY|CODE|SECRET|TOKEN|PASSWORD|EMAILS|CF_ACCESS", re.I)      # TEAM_CODE, ADMIN_CODE, ROSTER_KEY, ADMIN_EMAILS ...


def read_in_child(path: Path, mime: str, redact: bool, work: Path, timeout: int = 300) -> dict:
    import json
    import os
    import subprocess
    import sys
    import uuid
    work.mkdir(parents=True, exist_ok=True)
    out = work / f"read_{uuid.uuid4().hex}"
    # the reader opens files people uploaded with big native libraries (PDF, image, OCR): it gets none of the site's secrets
    env = {k: v for k, v in os.environ.items() if not _SECRET_ENV.search(k)}
    env = {**env, "OMP_NUM_THREADS": str(OCR_THREADS), "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    try:
        r = subprocess.run([sys.executable, "-m", "gear_web.extract", str(path), mime, "1" if redact else "0", str(out)],
                           cwd=str(Path(__file__).resolve().parent.parent), env=env, capture_output=True, timeout=timeout)
        if r.returncode != 0:
            why = "it ran out of memory" if r.returncode in (-9, 137) else f"the reader failed ({r.returncode})"
            raise RuntimeError(f"{why}: {r.stderr.decode(errors='replace').strip().splitlines()[-1:] or ''}")
        got = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
        data = out.with_suffix(".data")
        got["data"] = data.read_bytes() if data.exists() else None
        return got
    finally:
        for f in (out.with_suffix(".json"), out.with_suffix(".data")):
            f.unlink(missing_ok=True)


if __name__ == "__main__":
    import json
    import sys
    path, mime, redact, out = sys.argv[1], sys.argv[2], sys.argv[3] == "1", Path(sys.argv[4])
    got = read(Path(path), mime, redact)
    if got["data"]:
        out.with_suffix(".data").write_bytes(got["data"])
    out.with_suffix(".json").write_text(json.dumps({k: v for k, v in got.items() if k != "data"}), encoding="utf-8")

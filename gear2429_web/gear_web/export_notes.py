"""The explanations that go into the mentor's "Export everything" zip: README.md for a person opening the zip, and CLAUDE.md for
whoever (a developer, or an AI coding assistant) rebuilds or extends the app from this export.  The table and column lists are
read from the live database at export time, with the descriptions below merged in, so they never fall behind the real schema; a
column with no description is listed as such, which is the hint to add one here."""
from __future__ import annotations

TABLES: dict[str, tuple[str, dict[str, str]]] = {
    "meta": ("Small settings and one-time markers, as JSON values.", {
        "key": "budget = {season, amount}; tree = the WCP category tree was built; catalog_bcg / catalog_ttb_am = that bundled catalog was loaded; "
               "check_days = how often bins must be checked",
        "value": "JSON"}),
    "categories": ("The category tree, following WCP's store: major category > group > type (parent_id). Bins and parts are filed "
                   "under a type.", {
        "id": "", "name": "unique, case-insensitive", "color": "the bin lid / label band colour", "sort": "display order",
        "kind": "part | tool", "track": "count (how many are left) | level (plenty / low / out: fasteners, tape)",
        "parent_id": "the group or major category above it; NULL for a major category"}),
    "crates": ("Travel crates: what bins ride in to an event.", {"id": "", "code": "C-001…, printed on its label", "name": "", "notes": ""}),
    "bins": ("A physical bin on a shelf.", {
        "id": "", "uid": "permanent random id in the QR label (/x/<uid>): survives renaming and re-coding",
        "code": "B-001…, what people say and what is printed", "name": "", "category_id": "the type it holds",
        "crate_id": "the crate it travels in", "spot": "shelf spot in the shop", "travels": "1 = goes to events", "notes": "",
        "updated": "unix time of the last change to its printed text", "label_printed": "unix time the label was last printed "
        "(label is stale when updated > label_printed)", "checked_at": "unix time of the last inventory check", "checked_by": ""}),
    "items": ("The catalog: every part and tool, stocked or not (the bundled WCP, REV, AndyMark and ThriftyBot catalogs start with nothing in stock).", {
        "id": "", "name": "", "kind": "part | tool", "track": "count | level (see categories.track)",
        "sku": "vendor part number (WCP-1754, REV-21-3024, am-1234, McMaster 7804K145…)", "vendor": "", "url": "",
        "category_id": "", "unit": "ea, ft, pack…", "unit_cost": "catalog price each (USD)",
        "reorder_at": "warn when total + on order falls below this", "pit_min": "how many to bring to an event", "notes": "",
        "archived": "1 = hidden from lists, kept for history", "created": "unix time", "updated": "unix time",
        "family": "catalog family (HTD 5mm pulley…)", "part": "pulley | belt | sprocket | chain | gear …",
        "profile": "pitch / tooth profile (HTD 5mm, 20DP, #25 chain…)", "teeth": "", "width": "9mm, 15mm, 1/2\"…",
        "bore": "1/2\" hex, MAXSpline, 8mm key…", "material": ""}),
    "stock": ("How many of each item each bin holds (count items), or its level 0-2 (level items). The truth for 'what we have'.", {
        "item_id": "", "bin_id": "", "qty": "count, or 2 = plenty, 1 = low, 0 = out"}),
    "moves": ("Every stock change, newest last: the history and who did it. Never edited.", {
        "id": "", "ts": "unix time", "who": "the name typed in Settings", "item_id": "", "bin_id": "",
        "delta": "change (+/-)", "qty_after": "what the bin held after", "reason": "take | return | add | count | receive | move | "
        "install | lost | check", "note": "", "ref": "order / trip it came from"}),
    "audits": ("Inventory checks of a bin.", {"id": "", "bin_id": "", "ts": "unix time", "who": "", "ok": "1 = everything matched",
                                              "changes": "JSON list of {item, was, now}", "note": ""}),
    "robots": ("Robots, for 'what is on which robot'.", {"id": "", "name": "", "season": "", "notes": "", "active": "1 = in use"}),
    "bom": ("Bill of materials: parts on a robot.", {"robot_id": "", "item_id": "", "qty": "", "subsystem": ""}),
    "orders": ("Orders to a vendor, made by the mentor from wishes.", {
        "id": "", "vendor": "", "status": "requested > approved > ordered > shipped > received, or cancelled",
        "requested_by": "", "robot_id": "", "reason": "", "order_no": "the vendor's order number", "tracking": "",
        "shipping": "USD", "tax": "USD", "created": "unix time", "updated": "unix time",
        "history": "JSON list of {ts, who, what}: every status change"}),
    "order_lines": ("The lines of an order.", {"id": "", "order_id": "", "item_id": "catalog item, if known", "description": "",
                                                "sku": "", "url": "", "qty": "", "unit_price": "USD", "received": "how many arrived"}),
    "wishes": ("The wish list: what students need. A wish becomes an order line when the mentor orders it.", {
        "id": "", "created": "unix time", "who": "who typed it", "needed_by": "who needs it", "purpose": "what it is for",
        "description": "", "sku": "", "vendor": "", "url": "", "qty": "", "unit_price": "USD", "lead_days": "vendor lead time",
        "need_date": "YYYY-MM-DD; order-by date = need_date - lead_days", "priority": "low | normal | high",
        "item_id": "catalog item, if picked from it", "order_id": "set once it is on an order", "dropped": "1 = no longer needed",
        "notes": "", "updated": "unix time"}),
    "documents": ("Stored invoices and receipts (files in docs/, named by `stored`). A receipt with no order and an amount counts as "
                  "money spent in the budget.", {
        "id": "", "ts": "unix time uploaded", "who": "who uploaded it", "order_id": "the order it belongs to, or NULL (a store run)",
        "kind": "invoice | receipt | quote | packing slip | other", "vendor": "", "doc_date": "YYYY-MM-DD (read from the file "
        "when left blank)", "amount": "total paid, USD", "title": "what it is", "filename": "the uploaded file's name",
        "stored": "file name inside docs/ (id + safe name)", "mime": "", "size": "bytes", "notes": "",
        "buyer": "who bought it (defaults to the uploader)", "order_no": "the vendor's order / invoice number, read from the file",
        "read_status": "'' not read | queued | done | check (items do not add up to the subtotal) | none (no items found) | "
                       "failed | edited (corrected by hand; never overwritten by a new reading)",
        "read_note": "why it needs checking or failed", "read_how": "pdf text | ocr", "read_at": "unix time",
        "read_text": "the text as read, with phone numbers and addresses removed (used when the file is read again)",
        "redacted": "how many places were blacked out in the stored file; NULL = not looked at yet"}),
    "purchases": ("Purchased items: the lines read off each document (or corrected by the mentor). 'Wish list > Purchased items'.", {
        "id": "", "doc_id": "the document", "line": "order on the document", "sku": "", "description": "", "qty": "",
        "unit_price": "USD", "total": "USD", "item_id": "the catalog item with this exact part number, if any"}),
    "trips": ("Events: packing the pit and bringing it back.", {"id": "", "name": "", "status": "packing > away > unpacking > closed",
                                                               "created": "unix time", "left_at": "", "back_at": ""}),
    "trip_bins": ("Bins on a trip: scanned in when packed, scanned back when home.", {
        "trip_id": "", "bin_id": "", "packed_at": "", "packed_by": "", "back_at": "", "back_by": ""}),
    "trip_items": ("Tools and loose items on a trip.", {
        "trip_id": "", "item_id": "", "packed_at": "", "packed_by": "", "back_at": "", "back_by": ""}),
}


def schema_md(store) -> str:
    """Every table and column as it is in the database right now, with what each means."""
    out = []
    tables = [r["name"] for r in store._all("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    for t in tables:
        purpose, cols = TABLES.get(t, ("(not described in export_notes.py)", {}))
        n = store._one(f"SELECT COUNT(*) AS n FROM {t}")["n"]
        out.append(f"### {t}  ({n} rows)\n\n{purpose}\n\n| column | type | meaning |\n|---|---|---|")
        fks = {r["from"]: f"→ {r['table']}.{r['to']}" for r in store._all(f"PRAGMA foreign_key_list({t})")}
        for c in store._all(f"PRAGMA table_info({t})"):
            meaning = cols.get(c["name"], "(not described)")
            extra = " ".join(x for x in ("primary key" if c["pk"] else "", fks.get(c["name"], "")) if x)
            out.append(f"| {c['name']} | {c['type'] or ''} | {' — '.join(x for x in (extra, meaning) if x)} |")
        out.append("")
    return "\n".join(out)


def readme(stamp: str, counts: dict, docs: int, source_files: int) -> str:
    return f"""# Gear2429 export, {stamp}

Everything in Gear2429 (https://gear.frc2429.org), the team's parts / tools / orders app, as it was on {stamp}.

## What is in this zip

| File | What it is | Open it with |
|---|---|---|
| `gear.db` | **The whole database**, a consistent copy of the live SQLite file. The easiest way to restore. | DB Browser for SQLite, `sqlite3`, Python |
| `skills.db` | **Skill2429's database**: the skill trees, every sign-off, and the team's list of people (the roster every team site reads its names from). | DB Browser for SQLite, `sqlite3`, Python |
| `gear2429.json` | The same data as JSON: `tables` → one list of rows per table. | any text editor, Python, a script |
| `inventory.csv` | What is in every bin right now: bin, part number, vendor, name, quantity, value. | Excel, Google Sheets |
| `items.csv` | The catalog, one row per part and bin it is in. Re-importable (Settings → import). | Excel |
| `orders.csv` | Every order line with its order's vendor, status, shipping and tax. | Excel |
| `wishlist.csv` | The wish list, including wishes already ordered or dropped. | Excel |
| `purchased_items.csv` | Every line read off the invoices and receipts: date, vendor, part number, quantity, price, who bought it. | Excel |
| `docs/` | The invoices and receipts themselves ({docs} files). File names start with the document's id (`documents.stored`). Phone numbers and street addresses in them were blacked out on upload. | a PDF viewer, an image viewer |
| `source/` | The app's code at the time of this export ({source_files} files, no passwords or codes). | a code editor |
| `CLAUDE.md` | For whoever rebuilds or extends the app: the data model, every table and column, how things work and why. | a text editor |

Rows: {", ".join(f"{k} {v}" for k, v in counts.items())}.

## Restoring

1. **Same app, new machine:** put `gear.db`, `skills.db` and the `docs/` folder into the data folder (`DATA_PATH` in `.env`, on the NAS
   `/path/to/scope/gear`), start the app (`docker compose up -d --build` in `source/`, after making a `.env` from `.env.example`).
   The QR labels keep working: they hold each bin's permanent `uid`, not its code.
2. **Somewhere else (a spreadsheet, another app):** the CSVs are the readable copies; `gear2429.json` has everything, including
   history (`moves`, `orders.history`) that the CSVs leave out.

Dates are YYYY-MM-DD; other times are unix seconds (UTC). Money is US dollars.
"""


def claude_md(store, stamp: str) -> str:
    return f"""# CLAUDE.md: Gear2429 (exported {stamp})

Notes for whoever (a developer, or an AI coding assistant) rebuilds, ports or extends this app from this export. `README.md` says
what each file in the zip is; this file says how the app works and why it is built this way. The schema section below was
generated from the live database at export time.

## What the app is

Team 2429's parts and tools inventory and purchasing app, for the shop and the competition pit, used on iPhones. Its job is to
stop duplicate orders on a tight budget: whenever someone types a wish or a new part, it shows what is already in stock, on order
or wished for.

- **Stack:** one FastAPI app (`source/gear_web/app.py`, routes), one SQLite file (`store.py`, all SQL), one static vanilla-JS
  single page (`source/static/app.js`, hash routes like `#bin/B-012`, `#wish/bought`). No build step, no framework, no ORM.
- **Runs in Docker** on the team server, behind a Cloudflare tunnel (gear.frc2429.org → port 8020). Settings in `.env`
  (see `.env.example`); `config.py` reads them.
- **Tests:** `python -m pytest tests -q` (FastAPI TestClient, a temporary database each).

## Who can do what (no accounts)

Two shared codes instead of user accounts, sent as headers on every request: `X-Gear-Code` (TEAM_CODE for students, ADMIN_CODE
for mentors) and `X-Gear-Who` (the name each person types once in Settings, URL-encoded). Every change is signed with that name
(`moves.who`, `orders.history`). The page hides mentor-only parts with `body.admin` / `.admin-only`; the server checks again
(`need(request, "admin")`), so hiding is never the only guard. Stored files open through signed links (`/f/<id>/<hmac>/<name>`,
key in `data/.link_secret`) so a phone can open a PDF in a new tab without headers.

## How the main things work

- **Stock** is `stock(item_id, bin_id, qty)`; every change goes through `Store.adjust()`, which writes a `moves` row. Never update
  `stock` directly or the history breaks.
- **Count vs level:** items in `track='count'` categories have numbers; `track='level'` items (fasteners, tape) are only
  plenty / low / out (2 / 1 / 0), because nobody counts screws.
- **Categories** follow WCP's store tree (major > group > type). Two bundled catalogs (`gear_web/seed/catalog_bcg.json`: 741 WCP
  and REV parts; `catalog_ttb_am.json`: 487 AndyMark and ThriftyBot parts, from each store's public Shopify feed `/products.json`,
  one catalog part per product option) each load once, with nothing stocked; `meta.catalog_<key>` records that.
- **Adding to a bin:** type a part number and a quantity (`POST /api/bins/<code>/add`). `Store.find_sku()` forgives dashes, case,
  the vendor prefix and leading zeros (1754 = WCP-1754, 21-3024 = REV-21-3024), but only an exact match is added; partial
  numbers only offer choices, so a typo never stocks the wrong part.
- **QR labels** hold `/x/<bins.uid>`, a permanent random id, so renaming or re-coding a bin never breaks a printed label. Labels
  print on paper, or as black-and-white PNGs for a Brother PT-D600 on 24 mm tape (drawn in the browser, `tapeImages()` in app.js,
  360 dpi with the dpi written into the PNG).
- **Wish → order → received:** students add wishes; the mentor ticks wishes from one vendor and makes an order; statuses go
  requested > approved > ordered > shipped > received; "It arrived…" puts each line into a bin (stock + moves).
- **Budget:** spent = orders ordered / shipped / received + receipts with no order (`documents` with order_id NULL and an amount).
- **Reading invoices and receipts** (`gear_web/extract.py`): a background thread reads each uploaded document in a child process
  (`python -m gear_web.extract`), so running out of memory kills only that child. PDF text via pdfplumber; photos and scans via
  RapidOCR (ONNX on the CPU, nothing leaves the server, ~0.5 GB peak for a big photo). Per-vendor readers (WCP, REV, AndyMark,
  McMaster, DigiKey, Amazon, Ace Hardware, Shopify e-mails) plus a general one; the items must add up to the document's subtotal
  or it is marked `check`. Results go to `purchases`; hand corrections set `read_status='edited'` and are never overwritten.
- **Privacy:** phone numbers and street addresses (with city / state / ZIP) are blacked out in the stored file while it is read.
  Photos are re-saved (no EXIF / GPS); PDFs are rebuilt from page images, because a box over PDF text leaves the text underneath.
  The original is not kept. Names are kept.

## Lessons that cost time (keep them)

- Cloudflare caches static files: the page links `app.js?v=<hash>` and the API answers `no-cache`; an open page polls
  `/api/config.build` and offers a reload after an update.
- The container needs memory for OCR: 256 MB was enough for the website and killed the app in a loop once OCR ran. Keep OCR in a
  child process and cap its threads (onnxruntime starts one per CPU core by default, each with its own memory).
- OCR of till receipts glues things together (`1234 MAPLEAVE`, `#42@3.59` = size #4, qty 2 @ $3.59, dates stuck to other digits):
  readers derive quantity from total / price and look for dates after labels such as "Order placed" / "ORDER DATE" first.
- Phone-number patterns must not eat order numbers (111-1234567-…) or maker part numbers (0701075002): separators must match,
  the area code starts 2-9, and no digit may touch either end.

## Data model (generated {stamp})

{schema_md(store)}
"""

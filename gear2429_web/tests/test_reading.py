"""Reading the items off invoices and receipts: each vendor's reader on text laid out as their documents are (made-up orders),
and an uploaded PDF going through the background reader into Purchased items, corrections, and reading again."""
import io
import time

import pytest
from conftest import ADMIN

from gear_web import extract

WCP = """WestCoast Products & Design
LLC
INVOICE SHIP TO BILL TO
ORDER NO 1 Main Street 1 Main Street
#26-11111 Glendale, CA 91214 Glendale, CA 91214
ORDER DATE
+15550000000 +15550000000
07-19-2026 03:46 PM
ITEM SKU QTY UNIT PRICE TOTAL
30t Aluminum Plate Sprocket (#25 Chain, SplineXL Bore) WCP-0965 2 $ 4.99 $ 9.98
65t x 9mm Wide Timing Belt (HTD 5mm) WCP-0618 1 $ 5.99 $ 5.99
WCP Sticker WCP-2217 2 $ 0.00 $ 0.00
Package #1 8 x 6 x 4 8x6x4 (1.136 lb) SUB TOTAL : $ 19.95
DISCOUNT : - $ 3.98
SHIPPING : $ 14.00
TOTAL : $ 29.97
please email support@wcproducts.com"""

MCMASTER = """Receipt
la.sales@mcmaster.com
Invoice 11111111
Invoice Date 3/24/26
Line Product Ordered Shipped Balance Price Total
1 7804K145 Corrosion-Resistant 440C Stainless Steel Ball 2 2 0 9.43 18.86
Bearing, Flanged, Shielded, Trade #128-2Z, for 8 Each Each
mm Shaft Diameter
2 90630A115 High-Strength Steel Nylon-Insert Locknut, Grade 1 1 0 4.13 4.13
8, 5/16"-18 Thread Size, Packs of 20 Pack Per Pack
Merchandise 22.99
Total $35.18
McMaster-Carr Supply Company"""

ACE = """ACE
The helpful place.
Ace Store #10000
Normal Sale
Ace Rewards number:10000000000
CLCHNZINC PLTD #42@3.59 7.18tx
719961414626(5060319)
BOLTU5/16X1-3/4X 2.99tx
039208210324(051609)
BOLTU5/16X1-3/4X 2.99tx
039208210324(051609)
CORNER BRACE FLAT4 7.59tx
082901137979(5291547)
CORNER BRACE FLAT4
082901137979(5291547)
SUBTOTAL 28.34
TAX 9.75% 2.76
TOTAL 31.10
Thank you for shopping at
ACE Hardware
01510069183790804/07/2608:06:09"""

AMAZON = """10/2/26, 7:04 AM Order Details
Order placed October 1, 2026 Order # 111-0000000-0000000
Alex Smith Divvy 0000 Item(s) Subtotal: $19.98
Grand Total: $22.18
Arriving tomorrow
2Pack Bungee Cargo net, Heavy Duty
Sold by: Some Seller
2
Supplied by: Other
$9.99
Back to top
© 1996-2026, Amazon.com, Inc. or its affiliates"""


def test_each_vendors_reader():
    r = extract.parse(WCP)
    assert (r["vendor"], r["date"], r["order_no"], r["total"], r["check"]) == ("WCP", "2026-07-19", "26-11111", 29.97, "")
    assert [(x["sku"], x["qty"], x["unit_price"], x["total"]) for x in r["lines"]] == [
        ("WCP-0965", 2, 4.99, 9.98), ("WCP-0618", 1, 5.99, 5.99), ("WCP-2217", 2, 0.0, 0.0)]

    r = extract.parse(MCMASTER)
    assert (r["vendor"], r["date"], r["check"]) == ("McMaster-Carr", "2026-03-24", "")
    assert [(x["sku"], x["qty"], x["total"]) for x in r["lines"]] == [("7804K145", 2, 18.86), ("90630A115", 1, 4.13)]
    assert r["lines"][0]["description"].endswith("for 8 mm Shaft Diameter")       # the description runs over three lines

    r = extract.parse(ACE)
    assert (r["vendor"], r["date"], r["total"], r["check"]) == ("Ace Hardware", "2026-04-07", 31.10, "")
    assert [(x["description"], x["qty"], x["total"]) for x in r["lines"]] == [
        ("CLCHNZINC PLTD #4", 2, 7.18), ("BOLTU5/16X1-3/4X", 2, 5.98), ("CORNER BRACE FLAT4", 2, 15.18)]

    r = extract.parse(AMAZON)
    assert (r["vendor"], r["date"], r["order_no"], r["check"]) == ("Amazon", "2026-10-01", "111-0000000-0000000", "")
    assert [(x["description"], x["qty"], x["unit_price"]) for x in r["lines"]] == [("2Pack Bungee Cargo net, Heavy Duty", 2, 9.99)]


def test_numbers_that_do_not_add_up_are_flagged():
    r = extract.parse(WCP.replace("SUB TOTAL : $ 19.95", "SUB TOTAL : $ 99.00"))
    assert "check" in r["check"]
    assert extract.parse("hello\nnothing to see")["check"].startswith("no items")


def _pdf(text: str) -> bytes:
    canvas = pytest.importorskip("reportlab.pdfgen.canvas")
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for line in text.splitlines():
        c.drawString(30, y, line)
        y -= 14
    c.save()
    return buf.getvalue()


def _wait(client):
    for _ in range(100):
        if not client.get("/api/docs/reading").json()["waiting"]:
            return
        time.sleep(0.1)
    raise AssertionError("the reader did not finish")


def test_an_upload_is_read_into_purchased_items(client):
    up = client.post("/api/docs", files={"file": ("invoice-26-11111.pdf", _pdf(WCP), "application/pdf")}, data={"kind": "invoice"},
                     headers=ADMIN).json()
    _wait(client)
    doc = client.get(f"/api/docs/{up['id']}/lines").json()
    assert doc["doc"]["read_status"] == "done"
    assert (doc["doc"]["vendor"], doc["doc"]["doc_date"], doc["doc"]["amount"], doc["doc"]["order_no"]) == ("WCP", "2026-07-19", 29.97, "26-11111")
    assert doc["doc"]["buyer"] == "Coach R"
    rows = client.get("/api/purchases", params={"q": "sprocket"}).json()
    assert [(r["sku"], r["qty"], r["vendor"], r["date"], r["buyer"]) for r in rows] == [("WCP-0965", 2, "WCP", "2026-07-19", "Coach R")]
    assert client.get("/api/docs", params={"q": "WCP-0618"}).json()[0]["id"] == up["id"]     # documents are found by what is on them
    assert "WCP-0965" in client.get("/api/export/purchases.csv").text

    # the mentor corrects it; a later "read everything again" leaves the correction alone
    assert client.put(f"/api/docs/{up['id']}/lines", json={"lines": [{"sku": "WCP-0965", "description": "sprocket", "qty": 3, "unit_price": 4.99}]},
                      ).status_code == 403
    fixed = client.put(f"/api/docs/{up['id']}/lines", json={"lines": [{"sku": "WCP-0965", "description": "sprocket", "qty": 3, "unit_price": 4.99}],
                                                         "buyer": "Ana R"}, headers=ADMIN).json()
    assert fixed["doc"]["read_status"] == "edited" and [(x["qty"], x["total"]) for x in fixed["lines"]] == [(3, 14.97)]
    client.post("/api/docs/read-all", json={"again": True}, headers=ADMIN)
    _wait(client)
    assert [(r["qty"], r["buyer"]) for r in client.get("/api/purchases").json()] == [(3, "Ana R")]

    # deleting the document takes its items with it
    client.delete(f"/api/docs/{up['id']}", headers=ADMIN)
    assert client.get("/api/purchases").json() == []


def test_phone_numbers_and_addresses_are_found():
    found = lambda s: [s[a:b] for a, b in extract.private_spans(s)]
    assert found("Alex Smith 1234 Maple Avenue") == ["1234 Maple Avenue"]                  # the name stays
    assert found("Springfield, CA 90000-1234 United States") == ["Springfield, CA 90000-1234"]
    assert found("Phone(818)555-0142") == ["(818)555-0142"]
    assert found("+18185550123 +18185550123") == ["+18185550123", "+18185550123"]
    assert found("1234 MAPLEAVE") == ["1234 MAPLEAVE"]                                       # OCR glues the street type on
    assert found("4463 Oak Grove Dr") == ["4463 Oak Grove Dr"]
    # never: order numbers, maker part numbers, prices, dates, part names, a time before "Card"
    for s in ("Order # 111-1234567-7654321", "MFG : Molex / 0701075002", "WCP-0965 2 $ 4.99 $ 9.98", "07-19-2026 03:46 PM",
              "30t Aluminum Plate Sprocket", "Corrosion-Resistant 440C Stainless Steel Ball", "25 Aug 2026 2:04 PM Card was declined",
              "Tracking#: 123456789012", "Invoice 12345678", "719961414626(5060319)"):
        assert found(s) == [], s


def test_an_uploaded_pdf_is_blacked_out_and_still_read(client, tmp_path):
    pdfplumber = pytest.importorskip("pdfplumber")
    up = client.post("/api/docs", files={"file": ("invoice.pdf", _pdf(WCP), "application/pdf")}, data={"kind": "invoice"}, headers=ADMIN).json()
    _wait(client)
    d = client.get(f"/api/docs/{up['id']}/lines").json()["doc"]
    assert d["redacted"] >= 4 and d["read_status"] == "done" and "read_text" not in d
    f = tmp_path / "stored.pdf"
    f.write_bytes(client.get(d["link"]).content)
    with pdfplumber.open(str(f)) as pdf:                 # the stored PDF is pictures of its pages now: no text left to find
        assert not (pdf.pages[0].extract_text() or "").strip()
    # reading it again uses the text kept from before, so the items are still there
    client.post(f"/api/docs/{up['id']}/read", headers=ADMIN)
    _wait(client)
    assert [x["sku"] for x in client.get(f"/api/docs/{up['id']}/lines").json()["lines"]] == ["WCP-0965", "WCP-0618", "WCP-2217"]


def test_a_receipt_photo_is_blacked_out(client):
    pytest.importorskip("rapidocr_onnxruntime")
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (900, 420), "white")
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("arial.ttf", 34)
    except OSError:
        font = ImageFont.load_default(size=34)
    for i, s in enumerate(["ACE HARDWARE", "4100 Main Street", "Springfield, CA 90000", "Phone (818) 555-0142", "CABLE TIE 1.99"]):
        d.text((40, 30 + i * 75), s, fill="black", font=font)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    up = client.post("/api/docs", files={"file": ("receipt.jpg", buf.getvalue(), "image/jpeg")}, headers=ADMIN).json()
    _wait(client)
    d = client.get(f"/api/docs/{up['id']}/lines").json()["doc"]
    assert d["redacted"] >= 3
    out = Image.open(io.BytesIO(client.get(d["link"]).content)).convert("L")
    dark = lambda y0, y1: sum(1 for x in range(45, 290) for y in range(y0, y1) if out.getpixel((x, y)) < 60) / (245 * (y1 - y0))
    assert dark(110, 140) > 0.8 and dark(185, 215) > 0.8                # the street and the city are solid black
    assert dark(30, 60) < 0.4 and dark(330, 360) < 0.4                  # the store name and the item are not

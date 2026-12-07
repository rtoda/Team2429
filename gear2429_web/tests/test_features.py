"""Tools, level-only stock, labels that survive relabelling, rearranging bins, inventory checks, the wish list, documents, packing tools."""
from conftest import ADMIN, TEAM


def cat(client, name):
    return next(c["id"] for c in client.get("/api/categories").json() if c["name"] == name)


def test_tools_and_fasteners_take_their_kind_from_the_category(client):
    b = client.post("/api/bins", json={"name": "Drawer 1"}).json()["code"]
    drill = client.post("/api/items", json={"name": "Cordless drill", "category_id": cat(client, "Hand Tools"), "bin": b, "qty": 2, "pit_min": 1}).json()["id"]
    screws = client.post("/api/items", json={"name": "10-32 x 1/2 BHCS", "category_id": cat(client, "Hardware & Fasteners"), "bin": b}).json()["id"]
    d, sc = client.get(f"/api/items/{drill}").json(), client.get(f"/api/items/{screws}").json()
    assert (d["kind"], d["track"], d["total"]) == ("tool", "count", 2)
    assert (sc["kind"], sc["track"], sc["level"], sc["low"]) == ("part", "level", "plenty", False), "screws are not counted"
    assert [i["name"] for i in client.get("/api/items?kind=tool").json()] == ["Cordless drill"]
    client.post("/api/stock", json={"item_id": screws, "bin": b, "set": 1, "reason": "count"})
    sc = client.get(f"/api/items/{screws}").json()
    assert sc["level"] == "low" and sc["low"], "running low on screws shows on the front page"
    assert client.get("/api/summary").json()["tools"] == 1


def test_a_label_keeps_working_when_the_bin_is_renamed(client):
    r = client.post("/api/bins", json={"name": "Bearings"}).json()
    code, uid = r["code"], r["uid"]
    assert client.get(f"/qr/bin/{uid}.svg").status_code == 200
    assert client.get("/api/bins").json()[0]["label_stale"], "never printed"
    client.post("/api/labels/printed", json={"bins": [code]})
    assert not client.get("/api/bins").json()[0]["label_stale"]
    client.patch(f"/api/bins/{code}", json={"code": "BRG-1", "name": "Bearings, 1/2 hex"})
    assert client.get("/api/bins").json()[0]["label_stale"], "the printed text is out of date"
    r = client.get(f"/x/{uid}", follow_redirects=False)
    assert r.headers["location"] == "/#bin/BRG-1", "the old label's QR opens the renamed bin"
    assert client.get(f"/api/bins/{uid}").json()["code"] == "BRG-1"
    assert client.get("/x/zzzzzzzz", follow_redirects=False).headers["location"] == "/#gone/zzzzzzzz"


def test_rearranging_bins(client, stocked):
    b1, b2, iid = stocked["b1"], stocked["b2"], stocked["item"]
    other = client.post("/api/items", json={"name": "Shaft collar", "bin": b1, "qty": 6, "confirm": True}).json()["id"]
    assert client.post("/api/stock/move", json={"from": b1, "to": b2, "items": [{"item_id": iid, "qty": 20}, {"item_id": other, "qty": 2}]}).status_code == 200
    assert {c["name"]: c["qty"] for c in client.get(f"/api/bins/{b1}").json()["contents"]} == {"Shaft collar": 4}
    assert client.post(f"/api/bins/{b1}/merge", json={"into": b2}).status_code == 403, "merging deletes a bin: the mentor's call"
    merged = client.post(f"/api/bins/{b1}/merge", json={"into": b2}, headers=ADMIN).json()
    assert {c["name"]: c["qty"] for c in merged["contents"]} == {"Flanged bearing 1/2 hex": 20, "Shaft collar": 6}
    assert client.get(f"/api/bins/{b1}").status_code == 404


def test_an_inventory_check_confirms_or_corrects(client, stocked):
    b1, iid = stocked["b1"], stocked["item"]
    r = client.post(f"/api/bins/{b1}/check", json={"found": [{"item_id": iid, "qty": 20}]}).json()
    assert r == {"ok": True, "changes": []}
    st = client.get("/api/checks").json()
    assert st["done"] == 1 and st["total"] == 2 and st["bins"][0]["code"] == stocked["b2"], "never-checked bins first"
    extra = client.post("/api/items", json={"name": "Hex shaft 1/2 x 6in", "confirm": True}).json()["id"]
    r = client.post(f"/api/bins/{b1}/check", json={"found": [{"item_id": iid, "qty": 17}, {"item_id": extra, "qty": 2}],
                                                    "note": "found shafts in here"}, headers={**TEAM, "X-Gear-Who": "Sam"}).json()
    assert not r["ok"] and {(c["name"], c["was"], c["now"]) for c in r["changes"]} == {("Flanged bearing 1/2 hex", 20, 17), ("Hex shaft 1/2 x 6in", 0, 2)}
    b = client.get(f"/api/bins/{b1}").json()
    assert b["checked_by"] == "Sam" and b["audits"][0]["changes"] and b["moves"][0]["reason"] == "check"
    r = client.post(f"/api/bins/{b1}/check", json={"found": [{"item_id": extra, "qty": 2}]}).json()
    assert r["changes"][0] == {"item_id": iid, "name": "Flanged bearing 1/2 hex", "was": 17, "now": 0}, "not seen = missing"
    assert client.put("/api/checks", json={"days": 30}, headers=ADMIN).json()["days"] == 30


def test_the_wish_list_becomes_an_order(client, stocked):
    w1 = client.post("/api/wishes", json={"description": "Kraken X60", "purpose": "2027 swerve", "qty": 4, "sku": "WCP-0940", "vendor": "WCP",
                                          "unit_price": 200, "lead_days": 21, "need_date": "2027-01-10", "priority": "high"}).json()["id"]
    w2 = client.post("/api/wishes", json={"description": "Flanged bearing 1/2 hex", "qty": 10, "vendor": "WCP", "item_id": stocked["item"],
                                          "purpose": "spares"}, headers={**TEAM, "X-Gear-Who": "Sam"}).json()["id"]
    ws = {w["id"]: w for w in client.get("/api/wishes").json()}
    assert ws[w1]["order_by"] == "2026-12-20" and ws[w1]["total"] == 800 and ws[w1]["state"] == "wish" and not ws[w1]["ordered"]
    assert ws[w2]["needed_by"] == "Sam", "who needs it defaults to who wrote it"
    sim = client.get("/api/similar", params={"name": "kraken x60 motor"}).json()
    assert sim["wishes"][0]["id"] == w1, "a second student asking for the same thing sees the wish"
    assert client.get("/api/budget").json()["wished"] == 825.0
    assert client.post("/api/wishes/order", json={"ids": [w1, w2]}).status_code == 403, "ordering is the mentor's step"
    oid = client.post("/api/wishes/order", json={"ids": [w1, w2]}, headers=ADMIN).json()["id"]
    o = client.get(f"/api/orders/{oid}").json()
    assert o["vendor"] == "WCP" and len(o["items"]) == 2 and o["reason"] == "2027 swerve; spares" and len(o["wishes"]) == 2
    assert client.post("/api/wishes/order", json={"ids": [w1]}, headers=ADMIN).status_code == 400, "already on an order"
    for st in ("approved", "ordered"):
        client.post(f"/api/orders/{oid}/status", json={"status": st}, headers=ADMIN)
    w = client.get("/api/wishes").json()
    assert all(x["state"] == "ordered" and x["ordered"] for x in w), "the wish list shows the order was placed"
    oid2 = client.post("/api/orders", json={"vendor": "REV", "lines": [{"description": "x", "qty": 1}]}).json()["id"]
    w3 = client.post("/api/wishes", json={"description": "Spark Flex", "vendor": "REV"}).json()["id"]
    client.post("/api/wishes/order", json={"ids": [w3]}, headers=ADMIN)
    w3_order = [x for x in client.get("/api/wishes").json() if x["id"] == w3][0]["order_id"]
    client.post(f"/api/orders/{w3_order}/status", json={"status": "cancelled"}, headers=ADMIN)
    assert [x for x in client.get("/api/wishes").json() if x["id"] == w3][0]["state"] == "wish", "a cancelled order puts it back"
    assert client.delete(f"/api/wishes/{w2}").status_code == 403, "someone else's wish"
    assert oid2


def test_invoices_and_receipts_are_kept_and_found(client, stocked, app):
    oid = client.post("/api/orders", json={"vendor": "WCP", "lines": [{"item_id": stocked["item"], "qty": 4}]}).json()["id"]
    pdf = b"%PDF-1.4\n% an invoice\n"
    d = client.post("/api/docs", files={"file": ("WCP invoice 123.pdf", pdf, "application/pdf")},
                    data={"kind": "invoice", "vendor": "WCP", "doc_date": "2026-10-02", "amount": "10.00", "order_id": str(oid)}).json()
    assert d["order_id"] == oid and d["link"].startswith(f"/f/{d['id']}/")
    from fastapi.testclient import TestClient
    stranger = TestClient(app)                                       # no code: the signed link is enough to open it
    r = stranger.get(d["link"])
    assert r.status_code == 200 and r.content == pdf and r.headers["content-type"] == "application/pdf"
    assert stranger.get(d["link"].replace(d["link"].split("/")[3], "0" * 20)).status_code == 404
    assert stranger.get("/api/docs").status_code == 403
    client.post("/api/docs", files={"file": ("receipt.jpg", b"\xff\xd8\xff fake jpeg", "image/jpeg")},
                data={"kind": "receipt", "vendor": "Home Depot", "amount": "23.40", "title": "zip ties and tape"})
    assert client.post("/api/docs", files={"file": ("x.exe", b"MZ", "application/x-msdownload")}).status_code == 415
    assert [x["vendor"] for x in client.get("/api/docs?q=depot").json()] == ["Home Depot"]
    assert [x["kind"] for x in client.get("/api/docs?year=2026&kind=invoice").json()] == ["invoice"]
    assert client.get(f"/api/orders/{oid}").json()["documents"][0]["title"] == ""
    b = client.get("/api/budget").json()
    assert b["receipts"] == 23.4 and b["spent"] == 23.4, "a receipt with no order is money spent; the invoice belongs to an order not yet placed"
    assert client.delete(f"/api/docs/{d['id']}").status_code == 403
    assert client.delete(f"/api/docs/{d['id']}", headers=ADMIN).status_code == 200


def test_tools_are_packed_on_their_own(client, stocked):
    wall = client.post("/api/bins", json={"name": "Tool wall"}).json()["code"]          # stays in the shop
    drill = client.post("/api/items", json={"name": "Cordless drill", "category_id": cat(client, "Hand Tools"), "bin": wall, "qty": 2,
                                            "pit_min": 1}).json()["id"]
    t = client.post("/api/trips", json={"name": "2026 CAGLE"}).json()
    row = next(i for i in t["items"] if i["id"] == drill)
    assert row["short"] == 1 and row["kind"] == "tool" and row["where_now"] == wall
    t = client.post(f"/api/trips/{t['id']}/item", json={"item_id": drill}).json()
    assert next(i for i in t["items"] if i["id"] == drill)["packed_by"] == "Alex"
    client.post(f"/api/trips/{t['id']}/status", json={"status": "away"})
    client.post(f"/api/trips/{t['id']}/status", json={"status": "unpacking"})
    t = client.post(f"/api/trips/{t['id']}/item", json={"item_id": drill}).json()
    assert next(i for i in t["items"] if i["id"] == drill)["back_at"]

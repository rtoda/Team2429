from conftest import ADMIN, TEAM


def test_codes_and_names_guard_everything(client):
    assert client.get("/api/config").status_code == 200                       # the page needs this before any code is typed
    assert client.get("/api/items", headers={"X-Gear-Code": ""}).status_code == 403
    assert client.get("/api/items", headers={"X-Gear-Code": "nope"}).status_code == 403
    assert client.get("/api/items").status_code == 200
    r = client.post("/api/bins", json={}, headers={**TEAM, "X-Gear-Who": ""})
    assert r.status_code == 400 and "name" in r.json()["detail"], "every change says who made it"
    assert client.put("/api/budget", json={"amount": 5000}).status_code == 403, "students do not set the budget"
    assert client.put("/api/budget", json={"amount": 5000}, headers=ADMIN).json()["amount"] == 5000
    for _ in range(10):
        client.get("/api/items", headers={"X-Gear-Code": "guess"})
    assert client.get("/api/items", headers={"X-Gear-Code": "team"}).status_code == 429, "guessing is throttled"


def test_bins_get_codes_and_the_categories_come_seeded(client):
    assert len(client.get("/api/categories").json()) >= 10
    assert client.post("/api/bins", json={"name": "a"}).json()["code"] == "B-001"
    assert client.post("/api/bins", json={"name": "b"}).json()["code"] == "B-002"
    assert client.post("/api/bins", json={"code": "B-002"}).status_code == 409
    assert client.post("/api/bins", json={"code": "bad code!"}).status_code == 400
    assert client.get("/api/next-code?kind=bin").json()["code"] == "B-003"


def test_stock_moves_are_logged_and_never_go_negative(client, stocked):
    b1, b2, iid = stocked["b1"], stocked["b2"], stocked["item"]
    assert client.post("/api/stock", json={"item_id": iid, "bin": b1, "delta": -3, "reason": "take"}).json()["qty"] == 17
    r = client.post("/api/stock", json={"item_id": iid, "bin": b1, "delta": -50})
    assert r.status_code == 400 and "only holds 17" in r.json()["detail"]
    assert client.post("/api/stock", json={"item_id": iid, "bin": b1, "set": 15, "reason": "count"}).json()["qty"] == 15
    assert client.post("/api/stock/move", json={"item_id": iid, "from": b1, "to": b2, "qty": 5}).status_code == 200
    it = client.get(f"/api/items/{iid}").json()
    assert it["total"] == 15 and {s["code"]: s["qty"] for s in it["stock"]} == {b1: 10, b2: 5}
    reasons = [m["reason"] for m in it["moves"]]
    assert reasons[:4] == ["move", "move", "count", "take"] and it["moves"][0]["who"] == "Alex"
    assert it["low"], "15 in stock + 0 on order is below the reorder point of 30"
    assert [i["id"] for i in client.get("/api/items?low=1").json()] == [iid]
    assert client.get(f"/api/bins/{b2}").json()["contents"][0]["qty"] == 5
    assert client.delete(f"/api/bins/{b2}", headers=ADMIN).status_code == 400, "a bin with parts in it is not deleted"


def test_the_catalog_refuses_a_second_copy_of_a_part(client, stocked):
    r = client.post("/api/items", json={"name": "Bearing, flanged 1/2in hex", "sku": "wcp-0034"})
    assert r.status_code == 409 and r.json()["items"][0]["id"] == stocked["item"] and r.json()["items"][0]["why"] == "same part number"
    r = client.post("/api/items", json={"name": "Flanged bearing 1/2 hex", "sku": ""})
    assert r.status_code == 409 and r.json()["items"][0]["total"] == 20, "it says how many are already in stock, and where"
    assert client.post("/api/items", json={"name": "Flanged bearing 1/2 hex (thin)", "confirm": True}).status_code == 200


def test_requests_warn_before_a_duplicate_order(client, stocked):
    iid = stocked["item"]
    oid = client.post("/api/orders", json={"vendor": "WCP", "reason": "spares", "lines": [{"item_id": iid, "qty": 20}]}).json()["id"]
    sim = client.get("/api/similar", params={"name": "flanged bearing 1/2 hex"}).json()["items"][0]
    assert sim["total"] == 20 and sim["on_order"] == 20 and sim["orders"][0]["requested_by"] == "Alex"
    r = client.post("/api/orders", json={"vendor": "WCP", "lines": [{"item_id": iid, "qty": 10}]}, headers={**TEAM, "X-Gear-Who": "Sam"})
    assert r.status_code == 409 and f"order #{oid}" in r.json()["detail"] and "Alex" in r.json()["detail"]
    assert client.post("/api/orders", json={"vendor": "WCP", "confirm": True, "lines": [{"item_id": iid, "qty": 10}]}).status_code == 200
    # a part not in the catalog yet: matched by its part number on other requests
    client.post("/api/orders", json={"vendor": "REV", "lines": [{"description": "SPARK MAX", "sku": "REV-11-2158", "qty": 2, "unit_price": 90}]})
    r = client.post("/api/orders", json={"vendor": "REV", "lines": [{"description": "Spark Max controller", "sku": "rev-11-2158", "qty": 1}]})
    assert r.status_code == 409
    assert client.get("/api/similar", params={"name": "spark max"}).json()["lines"][0]["qty"] == 2
    assert client.get(f"/api/items/{iid}").json()["on_order"] == 30


def test_order_flow_who_may_do_what_and_receiving(client, stocked):
    iid, b1 = stocked["item"], stocked["b1"]
    oid = client.post("/api/orders", json={"vendor": "WCP", "lines": [{"item_id": iid, "qty": 10},
                                                                     {"description": "Kraken X60", "sku": "WCP-0940", "qty": 2, "unit_price": 200}]}).json()["id"]
    assert client.get(f"/api/orders/{oid}").json()["total"] == 425.0, "the catalog price fills in (10 × 2.50 + 2 × 200)"
    assert client.post(f"/api/orders/{oid}/status", json={"status": "approved"}).status_code == 403, "students request, the mentor approves"
    assert client.post(f"/api/orders/{oid}/receive", json={"lines": [{"line_id": 1, "qty": 1, "bin": b1}]}).status_code == 400
    client.put("/api/budget", json={"season": "2026-27", "amount": 1000}, headers=ADMIN)
    client.post(f"/api/orders/{oid}/status", json={"status": "approved"}, headers=ADMIN)
    assert client.get("/api/budget").json()["approved"] == 425.0
    client.patch(f"/api/orders/{oid}", json={"order_no": "WCP-123", "shipping": 15}, headers=ADMIN)
    client.post(f"/api/orders/{oid}/status", json={"status": "ordered"}, headers=ADMIN)
    client.patch(f"/api/orders/{oid}", json={"tracking": "1Z999"})                       # anyone can paste the tracking number
    b = client.get("/api/budget").json()
    assert b["spent"] == 440.0 and b["left"] == 560.0 and b["by_vendor"][0]["vendor"] == "WCP"
    lines = client.get(f"/api/orders/{oid}").json()["items"]
    o = client.post(f"/api/orders/{oid}/receive", json={"lines": [{"line_id": lines[0]["id"], "qty": 10, "bin": b1}]}).json()
    assert o["status"] == "ordered", "the motors have not come yet"
    assert client.get(f"/api/items/{iid}").json()["total"] == 30
    r = client.post(f"/api/orders/{oid}/receive", json={"lines": [{"line_id": lines[1]["id"], "qty": 3, "bin": b1}]})
    assert r.status_code == 400 and "only 2" in r.json()["detail"]
    o = client.post(f"/api/orders/{oid}/receive", json={"lines": [{"line_id": lines[1]["id"], "qty": 2, "bin": b1}]}).json()
    assert o["status"] == "received"
    kraken = [i for i in client.get("/api/items?q=kraken").json()]
    assert kraken and kraken[0]["total"] == 2 and kraken[0]["sku"] == "WCP-0940" and kraken[0]["unit_cost"] == 200, \
        "a line that was not in the catalog becomes an item when it arrives"
    assert client.get(f"/api/items/{iid}").json()["on_order"] == 0
    assert [h["what"] for h in o["history"]][0] == "requested"


def test_the_requester_can_withdraw_but_not_someone_elses(client, stocked):
    oid = client.post("/api/orders", json={"vendor": "WCP", "lines": [{"item_id": stocked["item"], "qty": 1}]}).json()["id"]
    assert client.post(f"/api/orders/{oid}/status", json={"status": "cancelled"}, headers={**TEAM, "X-Gear-Who": "Sam"}).status_code == 403
    assert client.post(f"/api/orders/{oid}/status", json={"status": "cancelled"}).json()["status"] == "cancelled"


def test_robots_say_what_they_use(client, stocked):
    rid = client.post("/api/robots", json={"name": "2026 comp (SystemCore)", "season": "2026"}).json()["id"]
    r = client.post(f"/api/robots/{rid}/bom", json={"item_id": stocked["item"], "qty": 16, "subsystem": "drivetrain"}).json()
    assert r["bom"][0]["used"] == 16 and r["bom"][0]["subsystem"] == "drivetrain"
    it = client.get(f"/api/items/{stocked['item']}").json()
    assert it["on_robots"] == 16 and it["robots"][0]["name"] == "2026 comp (SystemCore)"
    client.patch(f"/api/robots/{rid}", json={"active": False})
    assert client.get(f"/api/items/{stocked['item']}").json()["on_robots"] == 0, "a retired robot no longer counts"
    assert client.get("/api/robots").json()[0]["value"] == 40.0


def test_packing_for_an_event_and_coming_back(client, stocked):
    b1, b2, iid = stocked["b1"], stocked["b2"], stocked["item"]
    t = client.post("/api/trips", json={"name": "2026 CAGLE"}).json()
    assert [b["code"] for b in t["bins"]] == [b1] and t["bins"][0]["crate"] == "C-001", "the travelling bins, by crate"
    assert t["items"] == [], "20 in a packed bin, the pit needs 10"
    client.post("/api/stock", json={"item_id": iid, "bin": b1, "set": 4, "reason": "count"})
    t = client.get(f"/api/trips/{t['id']}").json()
    assert t["items"][0]["in_bins"] == 4 and t["items"][0]["short"] == 6, "refill (or pack 6 more) before leaving"
    assert client.post("/api/trips", json={"name": "another"}).status_code == 400, "one trip at a time"
    t = client.post(f"/api/trips/{t['id']}/scan", json={"bin": b1}).json()
    t = client.post(f"/api/trips/{t['id']}/scan", json={"bin": b2}).json()           # not on the list: it travels this time
    assert all(b["packed_at"] for b in t["bins"]) and len(t["bins"]) == 2
    client.post(f"/api/trips/{t['id']}/status", json={"status": "away"})
    assert client.get(f"/api/bins/{b1}").json()["away"] == "2026 CAGLE"
    r = client.post(f"/api/trips/{t['id']}/scan", json={"bin": b1})
    assert r.status_code == 400, "at the event, scanning is not packing"
    client.post(f"/api/trips/{t['id']}/status", json={"status": "unpacking"})
    t = client.post(f"/api/trips/{t['id']}/scan", json={"bin": b1}).json()
    assert [b["code"] for b in t["bins"] if not b["back_at"]] == [b2], "what has not come back"
    assert client.get(f"/api/bins/{b1}").json()["away"] is None
    client.post(f"/api/trips/{t['id']}/status", json={"status": "closed"})
    assert client.get("/api/trips").json()["active"] is None


def test_qr_labels_and_short_links(client, stocked):
    uid = client.get(f"/api/bins/{stocked['b1']}").json()["uid"]
    r = client.get(f"/qr/bin/{uid}.svg", headers={"X-Gear-Code": ""})
    assert r.status_code == 200 and r.text.lstrip().startswith("<svg"), "labels print without a code (they only hold a link)"
    r = client.get(f"/b/{stocked['b1'].lower()}", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == f"/#bin/{stocked['b1']}"
    assert client.get("/qr/bin/..%2Fx.svg").status_code == 404
    assert client.get("/").text.count("?v=") == 3


def test_csv_import_and_export(client, stocked):
    csv_text = ("name,sku,vendor,category,bin,qty,unit_cost,reorder_at\n"
                "10-32 x 1/2 BHCS,91255A242,McMaster,Hardware & Fasteners,B-020,100,0.12,50\n"
                "Flanged bearing 1/2 hex,WCP-0034,WCP,,B-020,5,,\n"
                ",,,,,,,\n")
    assert client.post("/api/import/items", json={"csv": csv_text}).status_code == 403
    r = client.post("/api/import/items", json={"csv": csv_text}, headers=ADMIN).json()
    assert r["new_items"] == 1 and r["existing_items"] == 1 and r["stocked"] == 2 and r["problems"] == ["line 4: no name"]
    b20 = client.get("/api/bins/B-020").json()
    assert b20["pieces"] == 5, "only counted parts add up: the screws are level-only (a Hardware & Fasteners category)"
    assert [c["level"] for c in b20["contents"] if c["track"] == "level"] == ["plenty"]
    r = client.post("/api/import/items", json={"csv": "name,category,bin,qty\nZip ties,Consumables (tape, ties),B-021,5\n"}, headers=ADMIN).json()
    assert r["new_items"] == 0 and "quotes" in r["problems"][0], "an unquoted comma is reported, not a crash"
    out = client.get("/api/export/items.csv").text
    assert "91255A242" in out and "B-020" in out
    client.post("/api/orders", json={"vendor": "WCP", "lines": [{"item_id": stocked["item"], "qty": 4}]})
    assert "WCP-0034" in client.get("/api/export/orders.csv").text


def test_summary_for_the_front_page(client, stocked):
    s = client.get("/api/summary").json()
    assert s["items"] == 1 and s["tools"] == 0 and s["value"] == 50.0 and s["low"][0]["id"] == stocked["item"]
    assert s["checks"] == {"done": 0, "total": 2, "days": 60}
    assert s["recent"][0]["who"] == "Alex" and s["trip"] is None


def test_a_mentor_deletes_a_wrong_part(client, stocked):
    from conftest import ADMIN
    iid = stocked["item"]
    wid = client.post("/api/wishes", json={"description": "Flanged bearing", "item_id": iid, "qty": 2}).json()["id"]
    assert client.delete(f"/api/items/{iid}").status_code == 403, "students do not delete parts"
    assert client.delete(f"/api/items/{iid}", headers=ADMIN).status_code == 200
    assert client.get(f"/api/items/{iid}").status_code == 404
    b = client.get(f"/api/bins/{stocked['b1']}").json()
    assert b["contents"] == [] and all(m["item_id"] != iid for m in client.get(f"/api/bins/{stocked['b1']}").json().get("moves", []))
    w = [x for x in client.get("/api/wishes").json() if x["id"] == wid][0]
    assert (w["item_id"], w["description"]) == (None, "Flanged bearing"), "the wish stays, with its own text"
    assert client.delete(f"/api/items/{iid}", headers=ADMIN).status_code == 404


def test_a_part_that_was_ordered_is_archived_not_deleted(client, stocked):
    from conftest import ADMIN
    iid = stocked["item"]
    wid = client.post("/api/wishes", json={"description": "Flanged bearing", "item_id": iid, "qty": 2, "vendor": "WCP"}).json()["id"]
    r = client.post("/api/wishes/order", json={"ids": [wid]}, headers=ADMIN)
    assert r.status_code == 200, r.text
    r = client.delete(f"/api/items/{iid}", headers=ADMIN)
    assert r.status_code == 400 and "archive it instead" in r.json()["detail"]
    assert client.get(f"/api/items/{iid}").status_code == 200


def test_everyone_prints_labels(client, stocked):
    """Labels are for every team member, not only mentors: the menu shows them and a student's print is recorded."""
    page = client.get("/").text
    assert '<a href="#labels">Labels</a>' in page and 'class="admin-only">Labels' not in page
    assert client.post("/api/labels/printed", json={"bins": [stocked["b1"]]}).status_code == 200
    assert not client.get(f"/api/bins/{stocked['b1']}").json()["label_stale"]


def test_the_portal_fetches_the_export_with_the_backup_key(tmp_path):
    """Download everything (the portal): Gear's whole export, with BACKUP_KEY over the private network, never through Cloudflare."""
    import io
    import zipfile

    from fastapi.testclient import TestClient

    from gear_web.app import create_app
    from gear_web.config import Settings
    key = "b" * 32
    c = TestClient(create_app(Settings(data_dir=tmp_path / "d", team_code="team", admin_code="mentor", seed_catalog=False, backup_key=key)))
    r = c.get("/api/export/all.zip", headers={"X-Backup-Key": key})
    assert r.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert {"gear.db", "skills.db", "pit.db", "make.db", "README.md", "CLAUDE.md"} <= set(names)
    assert "source/gear_web/backup.py" in names and not any(n.endswith(".env") or "/vendors/" in n for n in names)
    assert c.get("/api/export/all.zip", headers={"X-Backup-Key": key, "Cf-Connecting-IP": "203.0.113.9"}).status_code == 403
    assert c.get("/api/export/all.zip", headers={"X-Backup-Key": "x" * 32}).status_code == 403
    assert c.get("/api/items", headers={"X-Backup-Key": key}).status_code == 403, "the key opens the export, nothing else"

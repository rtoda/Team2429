import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gear_web.app import create_app  # noqa: E402
from gear_web.config import Settings  # noqa: E402

TEAM = {"X-Gear-Code": "team", "X-Gear-Who": "Alex"}
ADMIN = {"X-Gear-Code": "mentor", "X-Gear-Who": "Coach%20R"}        # names travel URL-encoded


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(data_dir=tmp_path / "data", team_code="team", admin_code="mentor", seed_catalog=False))


@pytest.fixture
def client(app):
    from fastapi.testclient import TestClient
    return TestClient(app, headers=TEAM)                 # a student's phone


@pytest.fixture
def stocked(client):
    """Two bins (one travels, in crate C-001), and a bearing with 20 in B-001."""
    cats = {c["name"]: c["id"] for c in client.get("/api/categories").json()}
    client.post("/api/crates", json={"name": "Pit cart"})
    b1 = client.post("/api/bins", json={"name": "Bearings", "category_id": cats["Hex Bore Gears"], "travels": True, "crate": "C-001"}).json()["code"]
    b2 = client.post("/api/bins", json={"name": "Bearings overflow", "category_id": cats["Hex Bore Gears"]}).json()["code"]
    iid = client.post("/api/items", json={"name": "Flanged bearing 1/2 hex", "sku": "WCP-0034", "vendor": "WCP", "unit_cost": 2.5,
                                          "category_id": cats["Hex Bore Gears"], "reorder_at": 30, "pit_min": 10,
                                          "bin": b1, "qty": 20}).json()["id"]
    return {"cats": cats, "b1": b1, "b2": b2, "item": iid}

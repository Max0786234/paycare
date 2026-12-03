"""Procurement master-data endpoints (vendors, POs, PO detail, goods receipts). The goods-receipts
list once failed with an ambiguous join (HTTP 500 shown as an empty table); every endpoint is covered."""

import pytest
from fastapi.testclient import TestClient

from paycare.db.session import get_session
from paycare.main import create_app
from tests.wf_support import setup_world, submit, teardown_world


@pytest.fixture
def api(engine):
    sf, _ = setup_world(engine)
    app = create_app(start_worker=False)

    def session_override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = session_override
    yield TestClient(app), sf
    teardown_world(engine)


def test_goods_receipts_list_returns_every_grn_with_po_and_vendor(api):
    client, _ = api
    r = client.get("/api/procurement/goods-receipts")
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 49  # seeded GRNs
    grn = next(x for x in rows if x["grn_number"] == "GRN-2026-0201")
    assert grn["po_number"] == "PO-2026-0101" and grn["vendor_name"] == "TechWorld Pvt. Ltd."
    assert grn["qty_received"] == "20.000" and grn["qty_rejected"] == "0.000"
    dates = [x["received_date"] for x in rows]
    assert dates == sorted(dates, reverse=True)


def test_vendor_and_po_lists_and_po_detail(api):
    client, sf = api
    assert client.get("/api/procurement/vendors").status_code == 200
    pos = client.get("/api/procurement/purchase-orders?q=PO-2026-0101").json()
    assert [p["po_number"] for p in pos] == ["PO-2026-0101"]
    submit(sf, "H1")
    po = client.get("/api/procurement/purchase-orders/PO-2026-0101").json()
    assert [g["grn_number"] for g in po["goods_receipts"]] == ["GRN-2026-0201"]
    line1 = po["lines"][0]
    assert line1["qty_received"] == "10.000" and line1["qty_reserved"] == "10.000" and line1["qty_available"] == "0.000"
    assert po["invoices"][0]["internal_ref"].startswith("PC-2026-")

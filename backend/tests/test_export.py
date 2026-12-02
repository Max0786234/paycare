"""CSV export of approved invoices: content, who may export, audit trail, CSV-injection guard."""

import csv
import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paycare.db import models as m
from paycare.db.session import get_session
from paycare.main import create_app
from paycare.workflow.export import COLUMNS, _cell
from tests.wf_support import setup_world, submit, teardown_world

URL = "/api/exports/approved-invoices.csv"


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


def role(r):
    return {"X-Demo-Role": r}


def rows(resp):
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]
    return list(csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig"))))


def test_only_approved_invoices_are_exported_with_who_approved(api):
    client, sf = api
    h1 = submit(sf, "H1")
    submit(sf, "X2")  # review required: must not appear
    assert rows(client.get(URL, headers=role("finance_manager"))) == []

    assert client.post(f"/api/invoices/{h1}/approve", json={"comment": "Matches PO and GRN."},
                       headers=role("finance_manager")).status_code == 200
    resp = client.get(URL, headers=role("ap_executive"))
    out = rows(resp)
    assert resp.headers["x-row-count"] == "1"
    assert list(out[0].keys()) == COLUMNS and len(out) == 1
    r = out[0]
    with sf() as db:
        inv = db.get(m.Invoice, h1)
        assert r["paycare_ref"] == inv.internal_ref
        assert r["total"] == f"{inv.total:.2f}" and r["invoice_number"] == "TW/2026-27/0458"
    assert r["vendor_code"] == "V001" and r["po_number"] == "PO-2026-0101"
    assert r["currency"] == "INR"  # not printed on H1: taken from the matched PO
    assert r["approved_by"] == "Anita Desai" and r["approved_role"] == "finance_manager"
    assert r["approval_comment"] == "Matches PO and GRN." and r["policy_version"] == "1"
    assert r["payment_due_date"]  # invoice date + vendor payment terms


@pytest.mark.parametrize("r", ["procurement", "admin"])
def test_roles_without_payment_duties_cannot_export(api, r):
    client, _ = api
    resp = client.get(URL, headers=role(r))
    assert resp.status_code == 403


def test_every_export_is_audited_and_changes_nothing(api):
    client, sf = api
    h1 = submit(sf, "H1")
    client.post(f"/api/invoices/{h1}/approve", json={}, headers=role("finance_manager"))
    client.get(URL, headers=role("ap_executive"))
    client.get(URL, headers=role("ap_executive"))
    with sf() as db:
        logs = db.scalars(select(m.AuditLog).where(m.AuditLog.action == "approved_invoices_exported")).all()
        assert len(logs) == 2 and logs[0].after["rows"] == 1 and logs[0].actor_label == "user:Priya Nair"
        assert db.get(m.Invoice, h1).status == "APPROVED"  # read-only: export never changes state


def test_text_that_a_spreadsheet_would_execute_is_neutralised():
    assert _cell("=HYPERLINK(\"http://x\")") == "'=HYPERLINK(\"http://x\")"
    assert _cell("+91 cmd") == "'+91 cmd" and _cell("@SUM(A1)") == "'@SUM(A1)" and _cell("-1+1") == "'-1+1"
    assert _cell("TechWorld Pvt. Ltd.") == "TechWorld Pvt. Ltd." and _cell(None) == ""

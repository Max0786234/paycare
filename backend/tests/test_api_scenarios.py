"""API-level scenario test (docs §7): every manifest step is executed through the HTTP endpoints
exactly as the UI does (sample submit → worker → approve/reject/policy change/reprocess), and the
outcomes must match the ground-truth expectations. Extraction uses the test-only oracle client.

Without Tesseract (local Windows), scanned fields cannot be cross-checked, so a scan expected to be
approved is instead expected to stop at review with CRITICAL_FIELD_UNVERIFIED — the safe behaviour.
"""

import json

import pytest
from fastapi.testclient import TestClient

from paycare.config import REPO_ROOT
from paycare.db.session import get_session
from paycare.docintel import ocr
from paycare.main import create_app
from tests.wf_support import drain, setup_world, teardown_world

MANIFEST = json.loads((REPO_ROOT / "data" / "scenarios" / "manifest.json").read_text(encoding="utf-8"))


def truth(inv_id):
    return json.loads((REPO_ROOT / "data" / "ground_truth" / f"{inv_id}.json").read_text(encoding="utf-8"))


@pytest.fixture
def api(engine):
    sf, factory = setup_world(engine)
    app = create_app(start_worker=False)

    def session_override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = session_override
    yield TestClient(app), sf
    teardown_world(engine)


def as_role(role):
    return {"X-Demo-Role": role}


def flagged(client, run_id):
    run = client.get(f"/api/runs/{run_id}").json()
    return run, {c["code"] for s in run["steps"] for c in s["checks"] if c["status"] in ("FAIL", "WARN")}


@pytest.mark.parametrize("scenario", MANIFEST["scenarios"], ids=[s["key"] for s in MANIFEST["scenarios"]])
def test_scenario_through_http(api, scenario):
    client, sf = api
    ids = {}
    for step in scenario["steps"]:
        action, inv = step["action"], step.get("invoice")
        if action == "submit":
            r = client.post(f"/api/demo/samples/{inv}/submit", headers=as_role("ap_executive"))
            assert r.status_code == 200, r.text
            ids[inv] = r.json()["invoice_id"]
            drain(sf)
            detail = client.get(f"/api/invoices/{ids[inv]}").json()
            run, codes = flagged(client, detail["latest_run_id"])
            gt = truth(inv)
            exp = gt["expected"]
            want = exp["outcome"]
            if gt["scanned"] and want == "APPROVED_FOR_AUTHORISATION" and not ocr.tesseract_available():
                assert run["run"]["outcome"] == "REVIEW_REQUIRED" and "CRITICAL_FIELD_UNVERIFIED" in codes
                continue
            assert run["run"]["outcome"] == want, (inv, run["run"]["reasons"])
            missing = set(exp.get("must_flag", [])) - codes
            assert not missing, (inv, missing)
            if "routed_to" in exp:
                assert run["run"]["routed_to_role"] == exp["routed_to"]
            assert [s["status"] for s in run["steps"]].count("pending") == 0
        elif action in ("approve", "reject"):
            r = client.post(f"/api/invoices/{ids[inv]}/{action}", json={"comment": step["comment"]},
                            headers=as_role(step["role"]))
            assert r.status_code == 200, r.text
            assert r.json()["invoice"]["status"] == ("APPROVED" if action == "approve" else "REJECTED")
        elif action == "policy_change":
            r = client.post("/api/policy/versions", json={"changes": step["changes"], "note": step["note"]},
                            headers=as_role("admin"))
            assert r.status_code == 200, r.text
        elif action == "reprocess":
            r = client.post(f"/api/invoices/{ids[inv]}/reprocess", headers=as_role("ap_executive"))
            assert r.status_code == 200, r.text
            drain(sf)
            detail = client.get(f"/api/invoices/{ids[inv]}").json()
            assert len(detail["runs"]) == 2
            assert detail["runs"][0]["outcome"] == "REVIEW_REQUIRED"  # run 1 preserved
            assert detail["runs"][1]["outcome"] == step["expect_outcome"]
        elif action == "policy_restore":
            r = client.post("/api/policy/versions/1/activate", headers=as_role("admin"))
            assert r.status_code == 200, r.text


def test_role_permissions_over_http(api):
    client, sf = api
    iid = client.post("/api/demo/samples/H1/submit").json()["invoice_id"]
    drain(sf)
    r = client.post(f"/api/invoices/{iid}/approve", json={"comment": "ok"}, headers=as_role("ap_executive"))
    assert r.status_code == 403 and "limit" in r.json()["detail"]
    detail = client.get(f"/api/invoices/{iid}", headers=as_role("ap_executive")).json()
    assert detail["actions"]["approve"] is False and "limit" in detail["actions"]["approve_blocked_reason"]
    assert client.post("/api/policy/versions", json={"changes": {}}, headers=as_role("finance_manager")).status_code == 403
    assert client.post("/api/admin/reset", json={"confirm": "RESET"}, headers=as_role("ap_executive")).status_code == 403


def test_review_queue_dashboard_procurement_and_audit(api):
    client, sf = api
    for inv in ("H1", "E4a", "X1"):
        client.post(f"/api/demo/samples/{inv}/submit")
    drain(sf)
    q = client.get("/api/review-queue?tab=review").json()
    assert q["counts"] == {"authorisation": 1, "review": 1, "blocked": 1}
    assert q["items"][0]["issue_codes"] == ["PRICE_OVER_TOLERANCE"]
    dash = client.get("/api/dashboard").json()
    assert dash["kpis"]["processed"] == 3 and dash["kpis"]["touchless_count"] == 1
    assert {i["code"] for i in dash["top_issues"]} == {"PRICE_OVER_TOLERANCE", "VENDOR_BLOCKED"}
    po = client.get("/api/procurement/purchase-orders/PO-2026-0101").json()
    assert po["lines"][0]["qty_reserved"] == "10.000" and len(po["invoices"]) == 1
    actions = {a["action"] for a in client.get("/api/audit").json()["items"]}
    assert {"received", "run_started", "run_completed", "reset_and_seed"} <= actions


def test_upload_rejects_non_pdf_and_serves_document_and_crops(api):
    client, sf = api
    r = client.post("/api/invoices", files=[("files", ("note.txt", b"hello", "text/plain"))])
    assert r.json()["rejected"][0]["error"].endswith("not a PDF")
    pdf = (REPO_ROOT / "data" / "invoices" / "H1_techworld_happy.pdf").read_bytes()
    iid = client.post("/api/invoices", files=[("files", ("h1.pdf", pdf, "application/pdf"))]).json()["accepted"][0]["invoice_id"]
    drain(sf)
    assert client.get(f"/api/invoices/{iid}/document").content == pdf
    assert client.get(f"/api/invoices/{iid}/pages/1").headers["content-type"] == "image/png"
    run = client.get(f"/api/runs/{client.get(f'/api/invoices/{iid}').json()['latest_run_id']}").json()
    ev = next(e for e in run["evidence"] if e["field_path"] == "total")
    assert ev["level"] == "TEXT_LAYER_MATCH" and ev["has_crop"]
    assert client.get(f"/api/evidence/{ev['id']}/crop").content.startswith(b"\x89PNG")
    assert run["lines"][0]["match"]["po_line_no"] == 1


def test_sse_stream_reports_completed_run(api):
    client, sf = api
    iid = client.post("/api/demo/samples/X4/submit").json()["invoice_id"]
    drain(sf)
    from paycare.api import invoices as inv_api
    inv_api.session_factory = lambda: sf  # SSE uses its own sessions
    with client.stream("GET", f"/api/invoices/{iid}/events") as r:
        body = "".join(r.iter_text())
    assert "event: state" in body and "event: end" in body and "APPROVED_FOR_AUTHORISATION" in body

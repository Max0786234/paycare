"""Manual GST-portal verification: rule outcomes, accountability (only Procurement records), append-only
corrections, verification requests from AP / Finance (docs §6)."""

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError

from paycare.db import models as m
from paycare.db.session import get_session
from paycare.main import create_app
from paycare.policy import DEFAULT_POLICY, Policy
from paycare.rules.engine import evaluate, uniform_verification
from paycare.rules.repository import InMemoryRepository
from paycare.rules.scenario_runner import load_truth
from paycare.rules.types import GstinVerificationRecord
from tests.wf_support import drain, setup_world, submit, teardown_world

TODAY = date(2026, 12, 3)


# --- rules (in-memory) --------------------------------------------------------------------
def evaluate_h1(record=None, policy=DEFAULT_POLICY):
    inv, _, _ = load_truth("H1")
    repo = InMemoryRepository.from_seed()
    v1 = next(v for v in repo.vendors() if v.code == "V001")
    if record:
        repo.gstin_verifications[v1.gstin] = GstinVerificationRecord(v1.gstin, *record)
    res = evaluate(inv, uniform_verification(inv, "TEXT_LAYER_MATCH"), repo, policy, invoice_id=1, today=TODAY)
    check = next(c for c in res.checks if c.code == "GST_REGISTRATION")
    status = next(s for s in res.stages if s.key == "vendor").output["gst_registration"]
    return res, check, status


def at(days_ago: int) -> datetime:
    return datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc) - timedelta(days=days_ago)


def test_not_verified_is_a_note_and_changes_nothing():
    res, check, status = evaluate_h1()
    assert check.status == "SKIP" and "not verified" in check.message and status == "NOT_VERIFIED"
    assert res.decision.outcome == "APPROVED_FOR_AUTHORISATION"


def test_active_with_matching_legal_name_passes():
    res, check, status = evaluate_h1(("ACTIVE", "TECHWORLD PRIVATE LIMITED", "Rahul Mehta", at(2)))
    assert check.status == "PASS" and "manually verified on the GST portal by Rahul Mehta" in check.message
    assert status == "MANUAL_ACTIVE" and res.decision.outcome == "APPROVED_FOR_AUTHORISATION"


def test_active_with_different_legal_name_needs_review():
    res, check, status = evaluate_h1(("ACTIVE", "Some Other Traders", "Rahul Mehta", at(2)))
    assert check.status == "FAIL" and "does not match" in check.message
    assert res.decision.outcome == "REVIEW_REQUIRED"


@pytest.mark.parametrize("result", ["CANCELLED", "SUSPENDED", "NOT_FOUND"])
def test_bad_registration_needs_review(result):
    res, check, status = evaluate_h1((result, None, "Rahul Mehta", at(1)))
    assert check.status == "FAIL" and status == f"MANUAL_{result}" and res.decision.outcome == "REVIEW_REQUIRED"


def test_admin_can_make_bad_registration_blocking():
    strict = Policy(severity_overrides={"GST_REGISTRATION": "block"})
    res, _, _ = evaluate_h1(("CANCELLED", None, "Rahul Mehta", at(1)), strict)
    assert res.decision.outcome == "BLOCKED"


def test_severity_cannot_be_lowered_below_review():
    with pytest.raises(ValueError):
        Policy(severity_overrides={"GST_REGISTRATION": "info"})


def test_check_older_than_policy_window_no_longer_counts():
    res, check, status = evaluate_h1(("CANCELLED", None, "Rahul Mehta", at(91)))
    assert check.status == "SKIP" and "older than the 90-day limit" in check.message and status == "NOT_VERIFIED"
    res2, check2, _ = evaluate_h1(("CANCELLED", None, "Rahul Mehta", at(91)), Policy(gst_verification_max_age_days=120))
    assert check2.status == "FAIL"


# --- workflow + API (database) ---------------------------------------------------------------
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


def vendor_id(sf, code="V001"):
    with sf() as db:
        return db.scalar(select(m.Vendor.id).where(m.Vendor.vendor_code == code))


def test_only_procurement_can_record(api):
    client, sf = api
    vid = vendor_id(sf)
    body = {"result": "ACTIVE", "legal_name_seen": "TECHWORLD PRIVATE LIMITED"}
    for r in ("ap_executive", "finance_manager", "admin"):
        resp = client.post(f"/api/vendors/{vid}/gst-verifications", json=body, headers=role(r))
        assert resp.status_code == 403 and "Only Procurement" in resp.json()["detail"]
    resp = client.post(f"/api/vendors/{vid}/gst-verifications", json=body, headers=role("procurement"))
    assert resp.status_code == 200
    h = resp.json()["history"]
    assert len(h) == 1 and h[0]["checked_by"] == {"name": "Rahul Mehta", "role": "procurement"}
    assert h[0]["source"] == "GST portal (manual check)"


def test_active_requires_the_legal_name(api):
    client, sf = api
    resp = client.post(f"/api/vendors/{vendor_id(sf)}/gst-verifications", json={"result": "ACTIVE"},
                       headers=role("procurement"))
    assert resp.status_code == 400 and "legal name" in resp.json()["detail"]


def test_recorded_check_flows_into_the_next_run(api):
    client, sf = api
    iid = submit(sf, "H1")
    assert client.get(f"/api/invoices/{iid}").json()["invoice"]["gst_registration_status"] == "NOT_VERIFIED"
    client.post(f"/api/vendors/{vendor_id(sf)}/gst-verifications",
                json={"result": "ACTIVE", "legal_name_seen": "TechWorld Private Limited"}, headers=role("procurement"))
    client.post(f"/api/invoices/{iid}/reprocess", headers=role("ap_executive"))
    drain(sf)
    detail = client.get(f"/api/invoices/{iid}").json()
    assert detail["invoice"]["gst_registration_status"] == "MANUAL_ACTIVE"
    assert len(detail["runs"]) == 2 and detail["runs"][1]["outcome"] == "APPROVED_FOR_AUTHORISATION"
    run = client.get(f"/api/runs/{detail['latest_run_id']}").json()
    check = next(c for s in run["steps"] for c in s["checks"] if c["code"] == "GST_REGISTRATION")
    assert check["status"] == "PASS" and "Rahul Mehta" in check["message"]


def test_correction_is_a_new_record_and_latest_applies(api):
    client, sf = api
    vid = vendor_id(sf)
    first = client.post(f"/api/vendors/{vid}/gst-verifications",
                        json={"result": "ACTIVE", "legal_name_seen": "TechWorld Pvt Ltd"}, headers=role("procurement"))
    first_id = first.json()["history"][0]["id"]
    no_note = client.post(f"/api/vendors/{vid}/gst-verifications",
                          json={"result": "NOT_FOUND", "corrects_id": first_id}, headers=role("procurement"))
    assert no_note.status_code == 400 and "Explain" in no_note.json()["detail"]
    fixed = client.post(f"/api/vendors/{vid}/gst-verifications",
                        json={"result": "NOT_FOUND", "corrects_id": first_id, "note": "Mistyped earlier; portal says no record"},
                        headers=role("procurement")).json()
    assert [h["result"] for h in fixed["history"]] == ["NOT_FOUND", "ACTIVE"]  # both kept, newest first
    assert fixed["history"][0]["corrects_id"] == first_id and fixed["summary"]["latest"]["result"] == "NOT_FOUND"
    iid = submit(sf, "H1")
    assert client.get(f"/api/invoices/{iid}").json()["invoice"]["gst_registration_status"] == "MANUAL_NOT_FOUND"


def test_records_are_append_only(api):
    client, sf = api
    client.post(f"/api/vendors/{vendor_id(sf)}/gst-verifications",
                json={"result": "ACTIVE", "legal_name_seen": "TechWorld Pvt Ltd"}, headers=role("procurement"))
    with sf() as db, pytest.raises(DBAPIError, match="append-only"):
        db.execute(update(m.GstinVerification).values(result="CANCELLED"))
        db.flush()


def test_request_goes_to_procurement_survives_reprocess_and_is_resolved_by_recording(api):
    client, sf = api
    iid = submit(sf, "H1")
    ap = client.get(f"/api/invoices/{iid}", headers=role("ap_executive")).json()["gst"]
    assert ap["can_request"] and not ap["can_record"]
    assert client.post(f"/api/invoices/{iid}/gst-verification-request", json={}, headers=role("procurement")).status_code == 403
    r = client.post(f"/api/invoices/{iid}/gst-verification-request", json={"note": "New vendor, please check"},
                    headers=role("ap_executive")).json()
    assert r["assigned_role"] == "procurement"
    again = client.post(f"/api/invoices/{iid}/gst-verification-request", json={}, headers=role("finance_manager")).json()
    assert again["review_item_id"] == r["review_item_id"]  # idempotent while open
    client.post(f"/api/invoices/{iid}/reprocess", headers=role("ap_executive"))
    drain(sf)
    q = client.get("/api/review-queue?tab=authorisation", headers=role("procurement")).json()
    row = next(i for i in q["items"] if i["id"] == iid)
    assert row["gst_verification_requested"] and row["review_item"]["category"] == "AUTHORISATION"
    proc = client.get(f"/api/invoices/{iid}", headers=role("procurement")).json()["gst"]
    assert proc["can_record"] and proc["request_open"]
    client.post(f"/api/vendors/{vendor_id(sf)}/gst-verifications",
                json={"result": "NOT_FOUND", "note": "Demo GSTIN is fictional"}, headers=role("procurement"))
    with sf() as db:
        item = db.get(m.ReviewItem, r["review_item_id"])
        assert item.status == "resolved" and "NOT_FOUND" in item.resolution_note
    assert not client.get(f"/api/invoices/{iid}", headers=role("ap_executive")).json()["gst"]["request_open"]
    actions = {a["action"] for a in client.get("/api/audit").json()["items"]}
    assert {"gst_verification_requested", "gstin_verified_on_portal"} <= actions

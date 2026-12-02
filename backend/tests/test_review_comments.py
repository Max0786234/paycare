"""Comments on review items: who may comment, append-only, closed items frozen, visible in detail and queue."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from paycare.db import models as m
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


def role(r):
    return {"X-Demo-Role": r}


def open_item(client, iid):
    return next(i for i in client.get(f"/api/invoices/{iid}").json()["review_items"] if i["status"] == "open")


def test_comment_thread_between_ap_and_procurement(api):
    client, sf = api
    iid = submit(sf, "X7")  # no goods receipt -> review
    item = open_item(client, iid)
    r = client.post(f"/api/review-items/{item['id']}/comments", json={"body": "Has the delivery been received?"},
                    headers=role("ap_executive"))
    assert r.status_code == 200
    client.post(f"/api/review-items/{item['id']}/comments", json={"body": "  Warehouse confirms: arriving Friday.  "},
                headers=role("procurement"))
    comments = open_item(client, iid)["comments"]
    assert [(c["user"]["name"], c["body"]) for c in comments] == [
        ("Priya Nair", "Has the delivery been received?"), ("Rahul Mehta", "Warehouse confirms: arriving Friday.")]
    queue = client.get("/api/review-queue?tab=review", headers=role("ap_executive")).json()["items"]
    assert next(q for q in queue if q["id"] == iid)["comment_count"] == 2
    with sf() as db:
        assert db.scalar(select(m.AuditLog).where(m.AuditLog.action == "review_comment_added").limit(1)) is not None


def test_admin_cannot_comment_and_empty_or_long_comments_are_refused(api):
    client, sf = api
    item = open_item(client, submit(sf, "X7"))
    url = f"/api/review-items/{item['id']}/comments"
    assert client.post(url, json={"body": "hi"}, headers=role("admin")).status_code == 403
    assert client.post(url, json={"body": "   "}, headers=role("ap_executive")).status_code == 400
    assert client.post(url, json={"body": "x" * 2001}, headers=role("ap_executive")).status_code == 400
    assert client.post("/api/review-items/999999/comments", json={"body": "hi"}, headers=role("ap_executive")).status_code == 404


def test_closed_items_take_no_new_comments(api):
    client, sf = api
    iid = submit(sf, "X7")
    item = open_item(client, iid)
    assert client.post(f"/api/invoices/{iid}/reject", json={"comment": "No GRN; vendor to re-bill."},
                       headers=role("ap_executive")).status_code == 200
    r = client.post(f"/api/review-items/{item['id']}/comments", json={"body": "late note"}, headers=role("ap_executive"))
    assert r.status_code == 409


def test_comments_are_append_only_in_the_database(api):
    client, sf = api
    item = open_item(client, submit(sf, "X7"))
    client.post(f"/api/review-items/{item['id']}/comments", json={"body": "original"}, headers=role("ap_executive"))
    for stmt in ("UPDATE review_comments SET body = 'changed'", "DELETE FROM review_comments"):
        with sf() as db, pytest.raises(DBAPIError):
            db.execute(text(stmt))
            db.commit()

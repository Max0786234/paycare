import pytest
from fastapi.testclient import TestClient

from paycare.db.session import get_session
from paycare.main import create_app


@pytest.fixture
def client(db):
    app = create_app(start_worker=False)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def test_health_reports_db_and_schema_revision(client):
    body = client.get("/api/health").json()
    assert body == {"status": "ok", "database": True, "schema_revision": "0002", "error": None}


def test_meta_lists_ten_stages_gst_disclaimer_and_capabilities(client):
    body = client.get("/api/meta").json()
    assert len(body["stages"]) == 10
    assert body["stages"][0]["key"] == "intake" and body["stages"][-1]["key"] == "decision"
    assert "not verified" in body["gst_registration_note"]
    assert set(body["capabilities"]) >= {"llm_configured", "ocr_available"}


def test_active_policy_without_db_row_uses_builtin_default(client):
    body = client.get("/api/policy/active").json()
    assert body["source"] == "built-in default" and body["version"] is None


def test_active_policy_read_from_db(client, graph):
    body = client.get("/api/policy/active").json()
    assert body["source"] == "database" and body["version"] == 1

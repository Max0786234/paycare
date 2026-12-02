from alembic import command
from sqlalchemy import create_engine, inspect, text

from tests.conftest import alembic_config

EXPECTED_TABLES = {
    "company", "users", "vendors", "vendor_aliases", "purchase_orders", "po_lines",
    "goods_receipts", "grn_lines", "documents", "document_pages", "invoices", "invoice_lines",
    "policy_versions", "jobs", "processing_runs", "processing_steps", "extractions",
    "field_evidence", "line_matches", "check_results", "field_corrections",
    "po_line_reservations", "review_items", "review_comments", "approvals", "audit_log",
    "environment_resets", "gstin_verifications", "uom_conversions",
}


def test_all_tables_and_view_exist(engine):
    insp = inspect(engine)
    assert EXPECTED_TABLES <= set(insp.get_table_names())
    assert "po_line_position" in insp.get_view_names()


def test_schema_at_head(engine):
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0004"


def test_downgrade_and_reupgrade_roundtrip(engine, db_url):
    """Migrations must be reversible; runs last-ish but leaves the DB at head."""
    cfg = alembic_config(db_url)
    command.downgrade(cfg, "base")
    assert "invoices" not in inspect(create_engine(db_url)).get_table_names()
    command.upgrade(cfg, "head")
    assert EXPECTED_TABLES <= set(inspect(create_engine(db_url)).get_table_names())

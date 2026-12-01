"""Test fixtures.

The test database is rebuilt from the Alembic migrations (not from metadata.create_all), so
the triggers, view and constraints under test are exactly what production gets.
Each test runs inside a transaction that is rolled back afterwards.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from paycare.config import get_settings
from paycare.db import models as m
from paycare.policy import DEFAULT_POLICY

BACKEND_DIR = Path(__file__).resolve().parents[1]


def alembic_config(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["url"] = url
    return cfg


def reset_schema(url: str) -> None:
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    engine.dispose()


@pytest.fixture(scope="session")
def db_url() -> str:
    return get_settings().test_database_url


@pytest.fixture(scope="session")
def engine(db_url: str):
    reset_schema(db_url)
    command.upgrade(alembic_config(db_url), "head")
    eng = create_engine(db_url)
    yield eng
    eng.dispose()


@pytest.fixture
def db(engine) -> Iterator[Session]:
    conn = engine.connect()
    trans = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        trans.rollback()
        conn.close()


# ---------------------------------------------------------------------------
# Minimal object graph builder
# ---------------------------------------------------------------------------
class Graph:
    def __init__(self, db: Session):
        self.db = db
        self.policy = m.PolicyVersion(
            version=1, config=DEFAULT_POLICY.model_dump(mode="json"), is_active=True
        )
        self.vendor = m.Vendor(
            vendor_code="V001",
            legal_name="TechWorld Pvt. Ltd.",
            normalized_name="techworld",
            gstin="29ABCDE1234F1Z5",
            state_code="29",
        )
        db.add_all([self.policy, self.vendor])
        db.flush()
        self.po = m.PurchaseOrder(
            po_number="PO-1001",
            vendor_id=self.vendor.id,
            po_date=date(2026, 10, 1),
            requires_grn=True,
            subtotal=Decimal("500000.00"),
            tax_total=Decimal("90000.00"),
            total=Decimal("590000.00"),
        )
        db.add(self.po)
        db.flush()
        self.po_line = m.POLine(
            po_id=self.po.id,
            line_no=1,
            description="Dell Latitude 5440 laptop",
            qty_ordered=Decimal("10"),
            unit_price=Decimal("50000.00"),
            tax_rate=Decimal("18.00"),
        )
        self.document = m.Document(
            sha256="a" * 64, filename="inv.pdf", mime_type="application/pdf", size_bytes=10,
            source="upload", content=b"%PDF",
        )
        db.add_all([self.po_line, self.document])
        db.flush()
        self._invoice_seq = 0

    def invoice(self) -> m.Invoice:
        self._invoice_seq += 1
        inv = m.Invoice(internal_ref=f"PC-TEST-{self._invoice_seq:04d}", document_id=self.document.id)
        self.db.add(inv)
        self.db.flush()
        return inv

    def run(self, invoice: m.Invoice, run_no: int = 1, status: str = "running", **kw) -> m.ProcessingRun:
        r = m.ProcessingRun(
            invoice_id=invoice.id, run_no=run_no, trigger="upload",
            policy_version_id=self.policy.id, status=status, **kw,
        )
        self.db.add(r)
        self.db.flush()
        return r

    def invoice_line(self, invoice: m.Invoice, run: m.ProcessingRun, qty: str = "6") -> m.InvoiceLine:
        line = m.InvoiceLine(
            invoice_id=invoice.id, run_id=run.id, line_no=1, description="Laptop",
            qty=Decimal(qty), unit_price=Decimal("50000.00"),
        )
        self.db.add(line)
        self.db.flush()
        return line

    def grn(self, number: str, qty: str) -> m.GoodsReceipt:
        g = m.GoodsReceipt(grn_number=number, po_id=self.po.id, received_date=date(2026, 10, 10))
        self.db.add(g)
        self.db.flush()
        self.db.add(m.GRNLine(grn_id=g.id, po_line_id=self.po_line.id, qty_received=Decimal(qty)))
        self.db.flush()
        return g

    def reserve(self, invoice: m.Invoice, run: m.ProcessingRun, line: m.InvoiceLine, qty: str) -> m.POLineReservation:
        r = m.POLineReservation(
            po_line_id=self.po_line.id, invoice_id=invoice.id, invoice_line_id=line.id,
            run_id=run.id, qty=Decimal(qty), amount=Decimal(qty) * Decimal("50000"),
        )
        self.db.add(r)
        self.db.flush()
        return r


@pytest.fixture
def graph(db: Session) -> Graph:
    return Graph(db)

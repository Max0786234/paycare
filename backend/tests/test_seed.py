from decimal import Decimal

from sqlalchemy import func, select, text

from paycare.db import models as m
from paycare.domain.gst import validate_gstin
from paycare.policy import Policy
from paycare.seed import data
from paycare.seed.loader import reset_and_seed


def pos(db, po_number):
    return db.execute(text(
        "SELECT p.* FROM po_line_position p JOIN purchase_orders po ON po.id = p.po_id "
        "WHERE po.po_number = :n ORDER BY p.line_no"), {"n": po_number}).mappings().all()


def test_seed_counts_and_idempotency(db):
    first = reset_and_seed(db)
    second = reset_and_seed(db)
    assert first == second
    assert first["vendors"] == 25 and first["purchase_orders"] == 63 and first["users"] == 4
    assert db.scalar(select(func.count()).select_from(m.Vendor)) == 25
    assert db.scalar(select(func.count()).select_from(m.PurchaseOrder)) == 63
    # resets are logged and survive later resets
    assert db.scalar(select(func.count()).select_from(m.EnvironmentReset)) >= 2


def test_seed_is_deterministic():
    assert data.vendor_gstins() == data.vendor_gstins()
    a, b = data.background_pos(), data.background_pos()
    assert [(p.po_number, p.vendor_code, [(l.item_code, l.qty, l.unit_price) for l in p.lines]) for p in a] == \
           [(p.po_number, p.vendor_code, [(l.item_code, l.qty, l.unit_price) for l in p.lines]) for p in b]


def test_all_seeded_gstins_are_well_formed_and_match_state(db):
    reset_and_seed(db)
    company = db.scalars(select(m.Company)).one()
    assert validate_gstin(company.gstin).checksum_valid and company.gstin[:2] == "29"
    for v in db.scalars(select(m.Vendor)):
        r = validate_gstin(v.gstin)
        assert r.checksum_valid, v.vendor_code
        assert r.state_code == v.state_code


def test_baseline_policy_and_users(db):
    reset_and_seed(db)
    p = db.scalars(select(m.PolicyVersion).where(m.PolicyVersion.is_active)).one()
    assert p.version == 1 and "auto_authorise_below" not in p.config
    Policy.model_validate(p.config)
    roles = {u.role for u in db.scalars(select(m.User))}
    assert roles == {"ap_executive", "procurement", "finance_manager", "admin"}


def test_scenario_po_positions(db):
    reset_and_seed(db)
    # edge 1: 10 ordered, 6 + 4 received over two GRNs
    (line,) = pos(db, "PO-2026-0102")
    assert (line["qty_ordered"], line["qty_received"], line["qty_available"]) == (Decimal(10), Decimal(10), Decimal(10))
    assert db.scalar(text("SELECT count(*) FROM goods_receipts g JOIN purchase_orders p ON p.id=g.po_id "
                          "WHERE p.po_number='PO-2026-0102'")) == 2
    # services PO: two-way, no GRN needed
    (svc,) = pos(db, "PO-2026-0107")
    assert svc["requires_grn"] is False and svc["qty_available"] == Decimal(3)
    # goods PO with no receipt yet
    (ups,) = pos(db, "PO-2026-0113")
    assert ups["requires_grn"] is True and ups["qty_received"] == 0
    # mixed PO: service line inherits no-GRN, goods line needs GRN
    amc, toner = pos(db, "PO-2026-0117")
    assert amc["requires_grn"] is False and toner["requires_grn"] is True


def test_po_inference_landscape_for_edge_case_2(db):
    """Sharma (V003) must have exactly three open POs, only one with chairs + desks."""
    reset_and_seed(db)
    rows = db.execute(text(
        "SELECT po.po_number, array_agg(pl.item_code ORDER BY pl.line_no) items FROM purchase_orders po "
        "JOIN vendors v ON v.id = po.vendor_id JOIN po_lines pl ON pl.po_id = po.id "
        "WHERE v.vendor_code = 'V003' AND po.status = 'open' GROUP BY po.po_number ORDER BY 1")).all()
    assert [r.po_number for r in rows] == ["PO-2026-0103", "PO-2026-0111", "PO-2026-0112"]
    with_chairs = [r.po_number for r in rows if "CHR-ERG" in r.items and "DSK-1460" in r.items]
    assert with_chairs == ["PO-2026-0103"]


def test_closed_and_blocked_fixtures(db):
    reset_and_seed(db)
    assert db.scalar(select(m.PurchaseOrder.status).where(m.PurchaseOrder.po_number == "PO-2026-0110")) == "closed"
    assert db.scalar(select(m.Vendor.status).where(m.Vendor.vendor_code == "V020")) == "blocked"
    assert db.scalar(select(func.count()).select_from(m.Vendor).where(m.Vendor.vendor_code == "X999")) == 0


def test_unit_conversions_are_seeded_and_read_by_the_sql_repository(db):
    from paycare.workflow.repo_sql import SqlRepository

    reset_and_seed(db)
    rules = {(r.item_code, r.from_uom, r.to_uom, r.factor) for r in SqlRepository(db).uom_conversions("PPR-A4")}
    assert ("PPR-A4", "BOX", "REAM", Decimal("5")) in rules
    assert (None, "DOZ", "EA", Decimal("12")) in rules  # general rule applies to every item
    assert not any(r[0] == "PEN-BLU" for r in rules)  # another item's rule does not

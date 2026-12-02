"""Load the deterministic synthetic world into the database.

`reset_and_seed` is the "Reset demo environment" operation: it TRUNCATEs transactional and
master tables (TRUNCATE bypasses the row-level immutability triggers by design), reloads the
baseline, and records the reset in `environment_resets`, which is never truncated.
"""

from __future__ import annotations

import random
import time

from psycopg import errors as pg_errors
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from paycare.db import models as m
from paycare.domain.gst import STATE_CODES
from paycare.domain.normalize import normalize_name
from paycare.policy import DEFAULT_POLICY
from paycare.seed import data

# Everything except environment_resets and alembic_version.
_TRUNCATE_TABLES = [
    "audit_log", "approvals", "review_comments", "review_items", "po_line_reservations",
    "field_corrections", "check_results", "line_matches", "field_evidence", "extractions",
    "invoice_lines", "processing_steps", "jobs", "processing_runs", "invoices", "document_pages",
    "documents", "policy_versions", "grn_lines", "goods_receipts", "po_lines", "purchase_orders",
    "gstin_verifications", "uom_conversions", "vendor_aliases", "vendors", "users", "company",
]

_STREETS = ["MG Road", "Industrial Area Phase II", "Ring Road", "Station Road", "Commercial Street",
            "Sector 18", "Anna Salai", "Linking Road", "Park Street", "Hitech City Road"]


def vendor_address(spec: data.VendorSpec) -> str:
    rng = random.Random(f"{data.RNG_SEED}-{spec.code}")
    pin = {"29": "5600", "07": "1100", "27": "4000", "33": "6000", "36": "5000", "09": "2013",
           "32": "6820", "06": "1220", "24": "3800", "19": "7000"}.get(spec.state_code, "5600")
    return (f"No. {rng.randint(3, 220)}, {rng.choice(_STREETS)}, {spec.city}, "
            f"{STATE_CODES[spec.state_code]} {pin}{rng.randint(10, 99)}")


class ResetBusy(Exception):
    """The reset kept colliding with concurrent activity; the caller should try again shortly."""


def _is_lock_conflict(exc: OperationalError) -> bool:
    return isinstance(getattr(exc, "orig", None), (pg_errors.DeadlockDetected, pg_errors.LockNotAvailable))


def reset_with_retry(db: Session, actor_label: str = "system:seed", note: str | None = None,
                     attempts: int = 4, sleep=time.sleep) -> dict:
    """Reset + commit, retrying if the multi-table TRUNCATE deadlocks with the worker's reads.

    Postgres aborts the deadlock victim cleanly, so retrying the whole transaction is safe. Seen on
    Azure (2026-12-03): TRUNCATE waited for a table the worker was reading while the worker waited
    for a table already locked by the TRUNCATE.
    """
    for attempt in range(1, attempts + 1):
        try:
            summary = reset_and_seed(db, actor_label=actor_label, note=note)
            db.commit()
            return summary
        except OperationalError as exc:
            db.rollback()
            if not _is_lock_conflict(exc):
                raise
            if attempt == attempts:
                raise ResetBusy(f"Reset collided with background activity {attempts} times") from exc
            sleep(0.5 * attempt)
    raise AssertionError("unreachable")


def reset_and_seed(db: Session, actor_label: str = "system:seed", note: str | None = None) -> dict:
    db.execute(text(f"TRUNCATE {', '.join(_TRUNCATE_TABLES)} RESTART IDENTITY CASCADE"))

    db.add(m.Company(legal_name=data.COMPANY["legal_name"], gstin=data.COMPANY["gstin"],
                     state_code=data.COMPANY["state_code"], address=data.COMPANY["address"]))
    db.add_all(m.User(**u) for u in data.USERS)
    db.add(m.PolicyVersion(version=1, config=DEFAULT_POLICY.model_dump(mode="json"), is_active=True,
                           note="Baseline policy"))
    db.add_all(m.UomConversion(**c) for c in data.UOM_CONVERSIONS)

    gstins = data.vendor_gstins()
    vendors: dict[str, m.Vendor] = {}
    for spec in data.VENDORS:
        v = m.Vendor(
            vendor_code=spec.code, legal_name=spec.legal_name, normalized_name=normalize_name(spec.legal_name),
            gstin=gstins[spec.code], state_code=spec.state_code, address=vendor_address(spec),
            email=f"accounts@{normalize_name(spec.legal_name).replace(' ', '')}.example",
            status=spec.status, payment_terms_days=spec.terms,
        )
        v.aliases = [m.VendorAlias(alias=a, normalized_alias=normalize_name(a)) for a in spec.aliases]
        vendors[spec.code] = v
        db.add(v)
    db.flush()

    n_lines = n_grns = 0
    for spec in data.all_pos():
        sub, tax, total = spec.totals()
        po = m.PurchaseOrder(
            po_number=spec.po_number, vendor_id=vendors[spec.vendor_code].id, po_date=spec.po_date,
            status=spec.status, requires_grn=spec.requires_grn, subtotal=sub, tax_total=tax, total=total,
            notes=spec.notes,
        )
        po.lines = [
            m.POLine(line_no=ln.line_no, item_code=ln.item_code, description=ln.item.description,
                     hsn_sac=ln.item.hsn_sac, uom=ln.item.uom, qty_ordered=ln.qty,
                     unit_price=ln.unit_price, tax_rate=ln.item.rate,
                     requires_grn=False if ln.item.service else None)
            for ln in spec.lines
        ]
        db.add(po)
        db.flush()
        n_lines += len(po.lines)
        by_no = {pl.line_no: pl for pl in po.lines}
        for g in spec.grns:
            grn = m.GoodsReceipt(grn_number=g.grn_number, po_id=po.id, received_date=g.received_date,
                                 received_by="Stores — Bengaluru")
            grn.lines = [m.GRNLine(po_line_id=by_no[ln_no].id, qty_received=qty,
                                   qty_rejected=g.rejected_by_line.get(ln_no, 0))
                         for ln_no, qty in g.qty_by_line.items()]
            db.add(grn)
            n_grns += 1

    db.add(m.EnvironmentReset(actor_label=actor_label, seed_version=data.SEED_VERSION, note=note))
    db.add(m.AuditLog(actor_label=actor_label, entity_type="environment", action="reset_and_seed",
                      after={"seed_version": data.SEED_VERSION}))
    db.flush()
    return {"seed_version": data.SEED_VERSION, "vendors": len(vendors), "purchase_orders": len(data.all_pos()),
            "po_lines": n_lines, "goods_receipts": n_grns, "users": len(data.USERS)}

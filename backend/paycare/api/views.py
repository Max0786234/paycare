"""Read models shared by routers (JSON-ready dicts; Decimals as strings)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from paycare.api.deps import ser
from paycare.db import models as m
from paycare.workflow.review import approval_limit
from paycare.workflow.stages import PIPELINE_STAGES, STAGE_LABELS, TERMINAL_INVOICE_STATUSES


def _dt(v):
    return v.isoformat() if v else None


def invoice_row(inv: m.Invoice, doc: m.Document | None, vendor: m.Vendor | None, run: m.ProcessingRun | None) -> dict:
    return {
        "id": inv.id, "internal_ref": inv.internal_ref, "status": inv.status,
        "filename": doc.filename if doc else None, "source": doc.source if doc else None,
        "scanned": (doc.has_text_layer is False) if doc else None,
        "vendor_name": vendor.legal_name if vendor else inv.vendor_name_raw, "vendor_code": vendor.vendor_code if vendor else None,
        "invoice_number": inv.invoice_number, "invoice_date": ser(inv.invoice_date), "total": ser(inv.total),
        "currency": inv.currency, "received_at": _dt(doc.received_at if doc else inv.created_at),
        "latest_run_id": inv.latest_run_id, "outcome": run.outcome if run else None,
        "run_status": run.status if run else None, "routed_to": run.routed_to_role if run else None,
        "headline": ((run.invoice_snapshot or {}).get("decision") or {}).get("headline") if run else None,
        "primary_reason": (run.reasons or [None])[0] if run and run.outcome != "APPROVED_FOR_AUTHORISATION" else None,
    }


def step_dict(s: m.ProcessingStep, checks: list[m.CheckResult]) -> dict:
    dur = int((s.finished_at - s.started_at).total_seconds() * 1000) if s.finished_at and s.started_at else None
    return {"id": s.id, "seq": s.seq, "stage_key": s.stage_key, "label": STAGE_LABELS.get(s.stage_key, s.stage_key),
            "status": s.status, "input_summary": s.input_summary, "output": s.output, "warnings": s.warnings,
            "error": s.error, "started_at": _dt(s.started_at), "finished_at": _dt(s.finished_at), "duration_ms": dur,
            "checks": [check_dict(c) for c in checks]}


def check_dict(c: m.CheckResult) -> dict:
    return {"id": c.id, "code": c.check_code, "status": c.status, "severity": c.severity, "message": c.message,
            "expected": c.expected, "actual": c.actual, "variance": c.variance, "field_path": c.field_path,
            "evidence": c.evidence}


def run_steps(db: Session, run_id: int, with_checks: bool = True) -> list[dict]:
    steps = db.scalars(select(m.ProcessingStep).where(m.ProcessingStep.run_id == run_id).order_by(m.ProcessingStep.seq)).all()
    checks: dict[int, list[m.CheckResult]] = {}
    if with_checks:
        for c in db.scalars(select(m.CheckResult).where(m.CheckResult.run_id == run_id).order_by(m.CheckResult.id)):
            checks.setdefault(c.step_id, []).append(c)
    done = {s.stage_key for s in steps}
    out = [step_dict(s, checks.get(s.id, [])) for s in steps]
    out += [{"seq": i + 1, "stage_key": k, "label": label, "status": "pending", "checks": []}
            for i, (k, label) in enumerate(PIPELINE_STAGES) if k not in done]
    return sorted(out, key=lambda s: s["seq"])


def run_summary(r: m.ProcessingRun, policy_version: int | None = None) -> dict:
    snap = r.invoice_snapshot or {}
    return {"id": r.id, "run_no": r.run_no, "trigger": r.trigger, "status": r.status, "outcome": r.outcome,
            "reasons": r.reasons or [], "recommended_action": r.recommended_action, "routed_to_role": r.routed_to_role,
            "headline": (snap.get("decision") or {}).get("headline"), "notes": (snap.get("decision") or {}).get("notes", []),
            "error": r.error, "started_at": _dt(r.started_at), "finished_at": _dt(r.finished_at),
            "duration_ms": int((r.finished_at - r.started_at).total_seconds() * 1000) if r.finished_at and r.started_at else None,
            "policy_version": policy_version, "vendor_code": snap.get("vendor_code"), "po_number": snap.get("po_number"),
            "po_match": snap.get("po_match")}


def run_detail(db: Session, run: m.ProcessingRun) -> dict:
    pv = db.get(m.PolicyVersion, run.policy_version_id)
    ext = db.scalars(select(m.Extraction).where(m.Extraction.run_id == run.id)).first()
    evidence = []
    if ext:
        for e in db.scalars(select(m.FieldEvidence).where(m.FieldEvidence.extraction_id == ext.id).order_by(m.FieldEvidence.id)):
            evidence.append({"id": e.id, "field_path": e.field_path, "value": e.value, "level": e.verification_level,
                             "page_no": e.page_no, "bbox": e.bbox, "primary_read": e.primary_read,
                             "secondary_read": e.secondary_read, "notes": e.notes, "has_crop": e.crop_png is not None})
    lines = []
    matches = {lm.invoice_line_id: lm for lm in db.scalars(select(m.LineMatch).where(m.LineMatch.run_id == run.id))}
    for ln in db.scalars(select(m.InvoiceLine).where(m.InvoiceLine.run_id == run.id).order_by(m.InvoiceLine.line_no)):
        lm = matches.get(ln.id)
        pos = None
        po_line = None
        if lm and lm.po_line_id:
            po_line = db.get(m.POLine, lm.po_line_id)
            p = db.execute(text("SELECT * FROM po_line_position WHERE po_line_id = :id"), {"id": lm.po_line_id}).mappings().one()
            pos = {k: ser(v) for k, v in p.items() if k.startswith("qty") or k == "requires_grn"}
        lines.append({
            "line_no": ln.line_no, "description": ln.description, "item_code": ln.item_code, "qty": ser(ln.qty),
            "uom": ln.uom, "unit_price": ser(ln.unit_price), "taxable_value": ser(ln.taxable_value),
            "tax_rate": ser(ln.tax_rate), "line_total": ser(ln.line_total),
            "match": None if not lm else {"method": lm.method, "score": ser(lm.score), "po_line_no": po_line.line_no if po_line else None,
                                          "po_description": po_line.description if po_line else None,
                                          "po_unit_price": ser(po_line.unit_price) if po_line else None,
                                          "po_qty": ser(po_line.qty_ordered) if po_line else None,
                                          "price_variance_pct": ser(lm.price_variance_pct),
                                          "qty_variance": ser(lm.qty_variance),
                                          "po_uom": po_line.uom if po_line else None,
                                          "compared_qty": (lm.evidence or {}).get("compared_qty")},
            "current_position": pos,
        })
    return {"run": run_summary(run, pv.version if pv else None), "steps": run_steps(db, run.id), "evidence": evidence,
            "lines": lines, "canonical": (run.invoice_snapshot or {}).get("canonical"),
            "extraction": None if not ext else {"method": ext.method, "model": ext.model_id, "provider": ext.provider,
                                                "from_cache": ext.from_cache, "prompt_version": ext.prompt_version,
                                                "latency_ms": ext.latency_ms}}


def allowed_actions(db: Session, inv: m.Invoice, user: m.User) -> dict:
    limit = approval_limit(db, user)
    open_states = ("AWAITING_AUTHORISATION", "NEEDS_REVIEW", "BLOCKED")
    reviewer = user.role in ("ap_executive", "procurement", "finance_manager")
    can_approve = (inv.status == "AWAITING_AUTHORISATION" or (inv.status == "NEEDS_REVIEW" and user.role == "finance_manager")) \
        and limit is not None and inv.total is not None and inv.total <= limit
    why_not = None
    if inv.status in ("AWAITING_AUTHORISATION", "NEEDS_REVIEW") and not can_approve:
        if inv.status == "NEEDS_REVIEW" and user.role != "finance_manager":
            why_not = "Resolve the open issues first (a Finance Manager may override with justification)."
        elif limit is None:
            why_not = f"{user.role.replace('_', ' ').title()} has no approval authority."
        elif inv.total is not None and inv.total > limit:
            why_not = f"Amount exceeds your limit of INR {limit:,.0f}."
        elif inv.status == "NEEDS_REVIEW":
            why_not = "Open issues: only a Finance Manager may override, with justification."
    return {"approve": can_approve, "approve_requires_justification": inv.status == "NEEDS_REVIEW",
            "approve_blocked_reason": why_not, "approval_limit": ser(limit),
            "reject": reviewer and inv.status in open_states, "escalate": inv.status in open_states,
            "request_info": inv.status in open_states, "correct": reviewer and inv.status in open_states,
            "reprocess": inv.status not in TERMINAL_INVOICE_STATUSES and inv.status not in ("RECEIVED", "PROCESSING")}


def age_hours(ts: datetime | None) -> float | None:
    if ts is None:
        return None
    return round((datetime.now(timezone.utc) - ts).total_seconds() / 3600, 1)

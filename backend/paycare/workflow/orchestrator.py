"""Run one processing attempt for an invoice: stages 1–10, every step persisted as it happens.

Guarantees
- Every attempt is a NEW processing_run; nothing from an earlier run is modified (DB-enforced).
- Each stage is written as a 'running' step first (live view) and finalised once.
- Stages 4–10 (rules) run in ONE transaction holding pg_advisory_xact_lock(po_id), so concurrent
  invoices against the same PO are serialised and reservations are consistent (docs §5.4).
- Any exception fails the run visibly and routes the invoice to human review (never silent).
"""

from __future__ import annotations

import json
import traceback
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from paycare.db import models as m
from paycare.docintel.analyze import analyze_pdf
from paycare.docintel.evidence import FieldEvidence, kind_of, verification_map
from paycare.docintel.extract import ExtractionOutcome, RawInvoice, cache_key, extract, to_canonical
from paycare.docintel.parse import clean_str, parse_amount, parse_date
from paycare.docintel.pipeline import run_evidence
from paycare.domain.canonical import CanonicalInvoice
from paycare.domain.normalize import normalize_invoice_number
from paycare.policy import Policy
from paycare.rules import decision as decision_mod
from paycare.rules.common import mk
from paycare.rules.engine import evaluate
from paycare.rules.types import Check, EngineResult
from paycare.workflow import extractors
from paycare.workflow.audit import audit
from paycare.workflow.repo_sql import SqlRepository
from paycare.workflow.stages import OUTCOME_TO_STATUS, STAGE_LABELS, STAGE_SEQ, TERMINAL_INVOICE_STATUSES

SYSTEM = "system:worker"
# Serialises stages 4–10 per PO (released at commit). A module constant so the concurrency test can
# prove the race exists without it.
PO_LOCK_SQL = "SELECT pg_advisory_xact_lock(:k)"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _json(obj) -> object:
    return json.loads(json.dumps(obj, default=str))


class ProcessingError(Exception):
    def __init__(self, stage: str, message: str):
        super().__init__(message)
        self.stage = stage


class Steps:
    """Writes processing_steps rows in their own short transactions (visible to the live view)."""

    def __init__(self, sf: sessionmaker, run_id: int):
        self.sf, self.run_id = sf, run_id
        self.open: dict[str, int] = {}

    def start(self, key: str, input_summary: dict | None = None) -> None:
        with self.sf() as db, db.begin():
            s = m.ProcessingStep(run_id=self.run_id, seq=STAGE_SEQ[key], stage_key=key, status="running",
                                 input_summary=_json(input_summary or {}))
            db.add(s)
            db.flush()
            self.open[key] = s.id

    def finish(self, key: str, status: str, output: dict | None = None, evidence: dict | None = None,
               warnings: list | None = None, error: str | None = None, db: Session | None = None) -> int:
        def _do(sess: Session) -> int:
            s = sess.get(m.ProcessingStep, self.open.pop(key))
            s.status, s.output, s.evidence = status, _json(output or {}), _json(evidence) if evidence else None
            s.warnings, s.error, s.finished_at = _json(warnings) if warnings else None, error, _now()
            sess.flush()
            return s.id
        if db is not None:
            return _do(db)
        with self.sf() as sess, sess.begin():
            return _do(sess)

    def record(self, db: Session, key: str, status: str, output: dict, started: datetime) -> int:
        s = m.ProcessingStep(run_id=self.run_id, seq=STAGE_SEQ[key], stage_key=key, status=status,
                             output=_json(output), started_at=started, finished_at=_now())
        db.add(s)
        db.flush()
        return s.id

    def fail_open(self, error: str) -> None:
        for key in list(self.open):
            self.finish(key, "fail", error=error)


# ---------------------------------------------------------------------------
def start_run(sf: sessionmaker, job_id: int) -> tuple[int, int]:
    with sf() as db, db.begin():
        job = db.get(m.Job, job_id)
        invoice = db.get(m.Invoice, job.invoice_id)
        policy = db.scalars(select(m.PolicyVersion).where(m.PolicyVersion.is_active)).one()
        run_no = (db.scalar(select(func.max(m.ProcessingRun.run_no)).where(m.ProcessingRun.invoice_id == invoice.id)) or 0) + 1
        trigger = job.trigger if job.attempts <= 1 else "retry"
        run = m.ProcessingRun(invoice_id=invoice.id, run_no=run_no, trigger=trigger, job_id=job.id,
                              policy_version_id=policy.id, status="running", started_at=_now())
        db.add(run)
        db.flush()
        job.current_run_id = run.id
        if invoice.status not in TERMINAL_INVOICE_STATUSES:
            invoice.status = "PROCESSING"
        audit(db, SYSTEM, "invoice", invoice.id, "run_started", after={"run_no": run_no, "trigger": trigger,
                                                                         "policy_version": policy.version}, run_id=run.id)
        return run.id, invoice.id


def process_job(sf: sessionmaker, job_id: int, use_ocr: bool | None = None, today: date | None = None) -> int:
    run_id, invoice_id = start_run(sf, job_id)
    steps = Steps(sf, run_id)
    try:
        _execute(sf, steps, run_id, invoice_id, use_ocr, today or date.today())
        with sf() as db, db.begin():
            from paycare.workflow import jobs
            jobs.finish(db, db.get(m.Job, job_id), "succeeded")
    except Exception as exc:  # noqa: BLE001 — every failure is recorded and routed to a human
        stage = exc.stage if isinstance(exc, ProcessingError) else "unknown"
        message = str(exc) or exc.__class__.__name__
        steps.fail_open(message)
        _fail_run(sf, run_id, invoice_id, job_id, stage, message, traceback.format_exc(limit=4))
    return run_id


def _fail_run(sf, run_id, invoice_id, job_id, stage, message, tb) -> None:
    from paycare.workflow import jobs

    with sf() as db, db.begin():
        run = db.get(m.ProcessingRun, run_id)
        run.status, run.finished_at, run.error = "failed", _now(), f"[{stage}] {message}"
        inv = db.get(m.Invoice, invoice_id)
        if inv.status not in TERMINAL_INVOICE_STATUSES:
            inv.status = "NEEDS_REVIEW"
            inv.latest_run_id = run_id
            _supersede_review_items(db, invoice_id)
            db.add(m.ReviewItem(invoice_id=invoice_id, run_id=run_id, kind="exception", category="PROCESSING_ERROR",
                                priority="high", assigned_role="ap_executive",
                                resolution_note=None))
        jobs.finish(db, db.get(m.Job, job_id), "failed", f"[{stage}] {message}")
        audit(db, SYSTEM, "invoice", invoice_id, "run_failed", after={"stage": stage, "error": message, "trace": tb[-1500:]},
              run_id=run_id)


GST_REQUEST_CATEGORY = "GST_VERIFICATION_REQUEST"


def _supersede_review_items(db: Session, invoice_id: int) -> None:
    """A new decision replaces the previous decision's open items. GST-verification requests to
    Procurement are separate tasks and stay open until Procurement records a check."""
    for item in db.scalars(select(m.ReviewItem).where(m.ReviewItem.invoice_id == invoice_id,
                                                      m.ReviewItem.status.in_(("open", "info_requested")),
                                                      m.ReviewItem.category != GST_REQUEST_CATEGORY)):
        item.status = "superseded"


# ---------------------------------------------------------------------------
def _execute(sf: sessionmaker, steps: Steps, run_id: int, invoice_id: int, use_ocr, today: date) -> None:
    with sf() as db:
        inv = db.get(m.Invoice, invoice_id)
        doc = db.get(m.Document, inv.document_id)
        pdf, sha, filename, source = doc.content, doc.sha256, doc.filename, doc.source
        policy_row = db.get(m.PolicyVersion, db.get(m.ProcessingRun, run_id).policy_version_id)
        policy = Policy.model_validate(policy_row.config)

    # 1 — intake ------------------------------------------------------------------------
    steps.start("intake", {"filename": filename, "size_bytes": len(pdf), "source": source})
    with sf() as db:
        dup = db.execute(select(m.Invoice.id, m.Invoice.internal_ref, m.Invoice.status).join(m.Document)
                         .where(m.Document.sha256 == sha, m.Invoice.id < invoice_id,
                                m.Invoice.status.notin_(("REJECTED", "VOIDED")))
                         .order_by(m.Invoice.id)).first()
    if dup is not None:
        check = mk(policy, "DUPLICATE_EXACT_FILE", "FAIL",
                   f"This exact file (SHA-256 {sha[:12]}…) was already submitted as {dup.internal_ref} "
                   f"({dup.status.replace('_', ' ').lower()}). Not processed again.",
                   evidence={"original_invoice_id": dup.id, "original_ref": dup.internal_ref})
        _short_circuit(sf, steps, run_id, invoice_id, "intake", check, policy, {"sha256": sha, "duplicate_of": dup.internal_ref})
        return
    steps.finish("intake", "ok", {"sha256": sha, "duplicate_of": None, "summary": "Document stored; no identical file seen before."})

    # 2 — document analysis ---------------------------------------------------------------
    steps.start("document", {"pages_expected": None})
    analysis = analyze_pdf(pdf)
    if analysis.error:
        check = mk(policy, "DOCUMENT_UNREADABLE", "FAIL", f"The PDF could not be read: {analysis.error}.")
        _short_circuit(sf, steps, run_id, invoice_id, "document", check, policy, {"error": analysis.error})
        return
    with sf() as db, db.begin():
        d = db.get(m.Document, inv.document_id)
        d.page_count, d.has_text_layer = analysis.page_count, analysis.has_text_layer
        if not db.scalar(select(func.count()).select_from(m.DocumentPage).where(m.DocumentPage.document_id == d.id)):
            for p in analysis.pages:
                db.add(m.DocumentPage(document_id=d.id, page_no=p.page_no, has_text_layer=p.has_text_layer,
                                      width_pt=Decimal(str(round(p.width_pt, 2))), height_pt=Decimal(str(round(p.height_pt, 2))),
                                      image_png=p.png, image_dpi=p.dpi, text=p.text))
    steps.finish("document", "ok", {
        "pages": analysis.page_count, "method": analysis.method,
        "text_layer": analysis.has_text_layer, "characters": sum(len(p.text) for p in analysis.pages),
        "summary": ("Machine-readable PDF (text layer present) → text extraction." if analysis.method == "text"
                    else "Scanned / image-only PDF (no text layer) → vision extraction + independent OCR check."),
    })

    # 3 — extraction ------------------------------------------------------------------------
    model = extractors.configured_model(analysis.method)
    key = cache_key(sha, model or "unconfigured", analysis.method)
    steps.start("extraction", {"method": analysis.method, "model": model or None})
    extraction, from_cache = _extract_with_cache(sf, analysis, sha, key)
    corrections = _corrections(sf, invoice_id)
    canonical, corrected_paths = _apply_corrections(extraction.canonical, corrections)
    with sf() as db, db.begin():
        ex = m.Extraction(invoice_id=invoice_id, run_id=run_id, method=extraction.method, provider=extraction.provider,
                          model_id=extraction.model_id, prompt_version=extraction.prompt_version, cache_key=key,
                          from_cache=from_cache, raw_text="\n".join(p.text for p in analysis.pages)[:200_000],
                          raw_output=_json(extraction.raw | {"regions": extraction.regions}),
                          canonical=_json(extraction.canonical.model_dump(mode="json")),
                          latency_ms=extraction.latency_ms, usage=_json(extraction.usage))
        db.add(ex)
        db.flush()
        extraction_id = ex.id
    steps.finish("extraction", "ok" if not extraction.parse_notes else "warn", {
        "method": extraction.method, "model": extraction.model_id, "provider": extraction.provider,
        "from_cache": from_cache, "latency_ms": extraction.latency_ms, "attempts": extraction.attempts,
        "prompt_version": extraction.prompt_version, "parse_notes": extraction.parse_notes,
        "lines": len(canonical.lines), "human_corrections_applied": sorted(corrected_paths),
        "summary": (f"{'Reused cached' if from_cache else 'Transcribed by'} {extraction.model_id}: "
                    f"{len(canonical.lines)} line(s); values parsed deterministically."),
    }, evidence={"canonical": canonical.model_dump(mode="json")}, warnings=extraction.parse_notes or None)

    # 4 — evidence (locate values) -----------------------------------------------------------
    steps.start("evidence", {"method": analysis.method})
    try:
        evidence, ocr_used, _ = run_evidence(analysis, ExtractionOutcome(**{**extraction.__dict__, "canonical": canonical}),
                                             use_ocr, pdf)
    except Exception as exc:  # noqa: BLE001
        raise ProcessingError("evidence", f"Evidence location failed: {exc}") from exc
    for path in corrected_paths:
        ev = evidence.get(path)
        evidence[path] = FieldEvidence(path, _shown(canonical, path), "HUMAN_CONFIRMED",
                                       ev.page_no if ev else None, ev.bbox if ev else None,
                                       primary_read=ev.primary_read if ev else None,
                                       secondary_read=corrections[path]["new_value"],
                                       notes=f"Confirmed/corrected by {corrections[path]['user']}: "
                                             f"{corrections[path]['reason'] or 'no reason given'}",
                                       crop_png=ev.crop_png if ev else None)
    verification = verification_map(evidence)

    # 4–10 — rules under PO lock ------------------------------------------------------------
    with sf() as db, db.begin():
        repo = SqlRepository(db)
        result = evaluate(canonical, verification, repo, policy, invoice_id=invoice_id, today=today)
        if result.po is not None:
            db.execute(text(PO_LOCK_SQL), {"k": result.po.id})
            result = evaluate(canonical, verification, SqlRepository(db), policy, invoice_id=invoice_id, today=today)
        _persist(db, steps, run_id, invoice_id, extraction_id, canonical, evidence, verification, ocr_used, result)


def _shown(inv: CanonicalInvoice, path: str) -> str | None:
    from paycare.rules.evidence import get_path
    v = get_path(inv, path)
    return None if v is None else (v.isoformat() if isinstance(v, date) else str(v))


def _extract_with_cache(sf, analysis, sha: str, key: str) -> tuple[ExtractionOutcome, bool]:
    with sf() as db:
        cached = db.scalars(select(m.Extraction).where(m.Extraction.cache_key == key, m.Extraction.canonical.isnot(None))
                            .order_by(m.Extraction.id)).first()
        if cached is not None:
            raw = RawInvoice.model_validate(cached.raw_output)
            canonical, notes = to_canonical(raw)
            return ExtractionOutcome(cached.method, canonical, raw.model_dump(exclude={"regions"}), raw.regions or {},
                                     notes, cached.model_id or "", cached.provider or "", cached.prompt_version,
                                     cached.latency_ms or 0, cached.usage or {}), True
    try:
        client = extractors.get_factory()(analysis.method, sha)
        return extract(analysis, client), False
    except Exception as exc:  # LLMError, misconfiguration, provider failure
        raise ProcessingError("extraction", str(exc)) from exc


def _corrections(sf, invoice_id: int) -> dict[str, dict]:
    with sf() as db:
        rows = db.execute(select(m.FieldCorrection, m.User.name).join(m.User, m.User.id == m.FieldCorrection.user_id)
                          .where(m.FieldCorrection.invoice_id == invoice_id).order_by(m.FieldCorrection.id)).all()
    latest: dict[str, dict] = {}
    for fc, name in rows:
        latest[fc.field_path] = {"new_value": fc.new_value, "old_value": fc.old_value, "reason": fc.reason, "user": name}
    return latest


def _apply_corrections(inv: CanonicalInvoice, corrections: dict[str, dict]) -> tuple[CanonicalInvoice, set[str]]:
    if not corrections:
        return inv, set()
    data = inv.model_dump()
    applied = set()
    for path, c in corrections.items():
        raw = c["new_value"]
        kind = kind_of(path)
        if path == "invoice_date":
            value = parse_date(raw) or (date.fromisoformat(raw) if raw and len(raw) == 10 else None)
        elif kind == "amount":
            value = parse_amount(raw)
        else:
            value = clean_str(raw)
        if path.startswith("lines["):
            idx, leaf = int(path[6:path.index("]")]), path.split(".", 1)[1]
            if idx < len(data["lines"]):
                data["lines"][idx][leaf] = value
                applied.add(path)
        elif path in data:
            data[path] = value
            applied.add(path)
    return CanonicalInvoice.model_validate(data), applied


def _short_circuit(sf, steps: Steps, run_id: int, invoice_id: int, stage_key: str, check: Check, policy: Policy,
                   output: dict) -> None:
    """A stage found a condition that makes further processing meaningless (e.g. exact duplicate)."""
    d = decision_mod.decide(CanonicalInvoice(), [check], policy)
    with sf() as db, db.begin():
        step_id = steps.finish(stage_key, "fail", output | {"summary": check.message}, db=db)
        _persist_check(db, run_id, step_id, check, {})
        for key in [k for k in STAGE_SEQ if STAGE_SEQ[k] > STAGE_SEQ[stage_key] and k != "decision"]:
            steps.record(db, key, "skipped", {"summary": f"{STAGE_LABELS[key]} not run: an earlier stage stopped "
                                                         "processing."}, _now())
        steps.record(db, "decision", "fail" if d.outcome == "BLOCKED" else "warn", _decision_output(d), _now())
        _finish_run(db, run_id, invoice_id, d, None, None, {"short_circuit": stage_key})


def _decision_output(d) -> dict:
    return {"outcome": d.outcome, "headline": d.headline, "reasons": d.reasons, "notes": d.notes,
            "recommended_action": d.recommended_action, "routed_to_role": d.routed_to_role,
            "amount": str(d.amount) if d.amount is not None else None, "summary": d.headline}


def _persist_check(db: Session, run_id: int, step_id: int | None, c: Check, line_ids: dict[int, int]) -> None:
    db.add(m.CheckResult(run_id=run_id, step_id=step_id, check_code=c.code, status=c.status, severity=c.severity,
                         invoice_line_id=line_ids.get(c.line_no) if c.line_no else None, field_path=c.field_path,
                         expected=c.expected, actual=c.actual, variance=c.variance, message=c.message,
                         evidence=_json(c.evidence) if c.evidence else None))


def _persist(db: Session, steps: Steps, run_id: int, invoice_id: int, extraction_id: int, canonical: CanonicalInvoice,
             evidence: dict[str, FieldEvidence], verification: dict[str, str], ocr_used: bool, result: EngineResult) -> None:
    # field evidence
    for e in evidence.values():
        db.add(m.FieldEvidence(extraction_id=extraction_id, field_path=e.field_path, value=e.value, page_no=e.page_no,
                               bbox=e.bbox, source_snippet=e.source_snippet, crop_png=e.crop_png,
                               primary_read=e.primary_read, secondary_read=e.secondary_read,
                               verification_level=e.level, notes=e.notes))
    # invoice line snapshot for this run
    line_ids: dict[int, int] = {}
    for ln in canonical.lines:
        row = m.InvoiceLine(invoice_id=invoice_id, run_id=run_id, line_no=ln.line_no, description=ln.description,
                            item_code=ln.item_code, hsn_sac=ln.hsn_sac, qty=ln.qty, uom=ln.uom, unit_price=ln.unit_price,
                            discount=ln.discount, taxable_value=ln.taxable_value, tax_rate=ln.tax_rate,
                            cgst_amount=ln.cgst_amount, sgst_amount=ln.sgst_amount, igst_amount=ln.igst_amount,
                            line_total=ln.line_total)
        db.add(row)
        db.flush()
        line_ids[ln.line_no] = row.id
    for lm in result.line_matches:
        db.add(m.LineMatch(run_id=run_id, invoice_line_id=line_ids[lm.invoice_line_no], po_line_id=lm.po_line_id,
                           method=lm.method if lm.method in m.MATCH_METHODS else "fuzzy", score=lm.score,
                           # billed − available-to-invoice at decision time (positive = over-billed)
                           qty_variance=(lm.qty - lm.qty_available) if lm.qty is not None and lm.qty_available is not None else None,
                           price_variance_pct=lm.price_variance_pct,
                           evidence={"effective_unit_price": str(lm.effective_unit_price) if lm.effective_unit_price is not None else None,
                                     "po_unit_price": str(lm.po_unit_price) if lm.po_unit_price is not None else None,
                                     "po_line_no": lm.po_line_no,
                                     # quantity in the PO line's unit (differs from the printed qty after a UOM conversion)
                                     "compared_qty": str(lm.qty) if lm.qty is not None else None}))

    # steps 4..10 with their checks
    counts: dict[str, int] = {}
    for e in evidence.values():
        counts[e.level] = counts.get(e.level, 0) + 1
    for sr in result.stages:
        output = sr.output | {"summary": sr.summary}
        if sr.key == "evidence":
            output |= {"levels": counts, "ocr_used": ocr_used}
            step_id = steps.finish("evidence", sr.status, output, db=db)
        elif sr.key == "decision":
            step_id = steps.record(db, "decision", sr.status, _decision_output(result.decision), _now())
        else:
            step_id = steps.record(db, sr.key, sr.status, output, _now())
        for c in sr.checks:
            _persist_check(db, run_id, step_id, c, line_ids)

    # reservations (docs §5.3)
    d = result.decision
    reason = "blocked" if d.outcome == "BLOCKED" else "superseded"
    for r in db.scalars(select(m.POLineReservation).where(m.POLineReservation.invoice_id == invoice_id,
                                                         m.POLineReservation.state == "RESERVED")):
        r.state, r.release_reason = "RELEASED", reason
    for req in result.reservations:
        db.add(m.POLineReservation(po_line_id=req.po_line_id, invoice_id=invoice_id, invoice_line_id=line_ids[req.invoice_line_no],
                                   run_id=run_id, qty=req.qty, amount=req.amount, state="RESERVED"))
    db.flush()

    # invoice header (denormalised from this run)
    inv = db.get(m.Invoice, invoice_id)
    taxes = [v for v in (canonical.cgst_total, canonical.sgst_total, canonical.igst_total) if v is not None]
    inv.vendor_id = result.vendor.id if result.vendor else None
    inv.po_id = result.po.id if result.po else None
    inv.vendor_name_raw, inv.vendor_gstin_raw = canonical.vendor_name, canonical.vendor_gstin
    inv.po_reference_raw = (canonical.po_reference or canonical.reference_notes or "")[:60] or None
    inv.invoice_number = canonical.invoice_number
    inv.invoice_number_norm = normalize_invoice_number(canonical.invoice_number)
    inv.invoice_date, inv.currency = canonical.invoice_date, canonical.currency
    inv.subtotal, inv.tax_total, inv.total = canonical.subtotal, (sum(taxes) if taxes else None), canonical.total
    vendor_stage = next((s for s in result.stages if s.key == "vendor"), None)
    inv.gst_registration_status = (vendor_stage.output.get("gst_registration") if vendor_stage else None) or "NOT_VERIFIED"

    snapshot = {"canonical": canonical.model_dump(mode="json"), "verification": verification,
                "vendor_code": result.vendor.code if result.vendor else None,
                "po_number": result.po.po_number if result.po else None, "po_match": result.po_match,
                "decision": {"headline": d.headline, "notes": d.notes},
                "reservations": [{"po_line_id": r.po_line_id, "qty": str(r.qty)} for r in result.reservations]}
    _finish_run(db, run_id, invoice_id, d, result, snapshot, {})


def _finish_run(db: Session, run_id: int, invoice_id: int, d, result: EngineResult | None, snapshot: dict | None,
                extra: dict) -> None:
    run = db.get(m.ProcessingRun, run_id)
    run.status, run.outcome, run.finished_at = "completed", d.outcome, _now()
    run.reasons = d.reasons
    run.recommended_action, run.routed_to_role = d.recommended_action, d.routed_to_role
    run.invoice_snapshot = _json((snapshot or {"decision": {"headline": d.headline, "notes": d.notes}}) | extra)
    inv = db.get(m.Invoice, invoice_id)
    inv.latest_run_id = run_id
    before = inv.status
    if inv.status not in TERMINAL_INVOICE_STATUSES:
        inv.status = OUTCOME_TO_STATUS[d.outcome]
        _supersede_review_items(db, invoice_id)
        primary = None
        if result is not None:
            issues = [c for c in result.checks if c.is_issue and c.severity in ("block", "review")]
            primary = issues[0].code if issues else None
        db.add(m.ReviewItem(
            invoice_id=invoice_id, run_id=run_id,
            kind="authorisation" if d.outcome == "APPROVED_FOR_AUTHORISATION" else "exception",
            category="AUTHORISATION" if d.outcome == "APPROVED_FOR_AUTHORISATION" else (primary or d.outcome),
            priority="high" if d.outcome == "BLOCKED" or (d.amount or 0) > Decimal("500000") else "medium",
            assigned_role=d.routed_to_role))
    audit(db, SYSTEM, "invoice", invoice_id, "run_completed",
          before={"status": before}, after={"status": inv.status, "outcome": d.outcome, "run_no": run.run_no,
                                            "routed_to": d.routed_to_role}, run_id=run_id)
    db.flush()

"""In-memory workflow simulator implementing the invoice/reservation lifecycle of
docs/01-ARCHITECTURE.md §5.3 on top of InMemoryRepository.

Used to test the rules engine across multi-step scenarios (split invoices, duplicates,
reprocessing after a policy change). The database-backed workflow (Phase 5) must produce the
same outcomes; the API-level scenario test asserts that.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from paycare.domain.canonical import CanonicalInvoice
from paycare.domain.normalize import normalize_invoice_number
from paycare.policy import Policy
from paycare.rules.engine import evaluate
from paycare.rules.repository import InMemoryRepository, _Reservation
from paycare.rules.types import EngineResult, PriorInvoice

STATUS_FOR_OUTCOME = {"APPROVED_FOR_AUTHORISATION": "AWAITING_AUTHORISATION",
                      "REVIEW_REQUIRED": "NEEDS_REVIEW", "BLOCKED": "BLOCKED"}


@dataclass
class SimInvoice:
    invoice_id: int
    internal_ref: str
    canonical: CanonicalInvoice
    verification: dict[str, str]
    runs: list[EngineResult] = field(default_factory=list)
    status: str = "RECEIVED"


class Simulator:
    def __init__(self, policy: Policy, today: date = date(2026, 12, 1)):
        self.repo = InMemoryRepository.from_seed()
        self.policy = policy
        self.today = today
        self.invoices: dict[int, SimInvoice] = {}

    def submit(self, inv: CanonicalInvoice, verification: dict[str, str]) -> SimInvoice:
        iid = len(self.invoices) + 1
        sim = SimInvoice(iid, f"PC-SIM-{iid:04d}", inv, verification)
        self.invoices[iid] = sim
        self._run(sim)
        return sim

    def reprocess(self, invoice_id: int, policy: Policy | None = None) -> EngineResult:
        if policy is not None:
            self.policy = policy
        return self._run(self.invoices[invoice_id])

    def approve(self, invoice_id: int) -> None:
        sim = self.invoices[invoice_id]
        if sim.status != "AWAITING_AUTHORISATION" and sim.status != "NEEDS_REVIEW":
            raise ValueError(f"cannot approve invoice in status {sim.status}")
        for r in self._active(invoice_id):
            r.state = "CONSUMED"
        self._set_status(sim, "APPROVED")

    def reject(self, invoice_id: int) -> None:
        sim = self.invoices[invoice_id]
        for r in self._active(invoice_id):
            r.state, r.release_reason = "RELEASED", "rejected"
        self._set_status(sim, "REJECTED")

    # -- internals ---------------------------------------------------------------------
    def _active(self, invoice_id: int) -> list[_Reservation]:
        return [r for r in self.repo.reservations if r.invoice_id == invoice_id and r.state == "RESERVED"]

    def _run(self, sim: SimInvoice) -> EngineResult:
        result = evaluate(sim.canonical, sim.verification, self.repo, self.policy,
                          invoice_id=sim.invoice_id, today=self.today)
        # §5.3: release prior reservations of this invoice, then reserve per the new run
        reason = "blocked" if result.decision.outcome == "BLOCKED" else "superseded"
        for r in self._active(sim.invoice_id):
            r.state, r.release_reason = "RELEASED", reason
        for req in result.reservations:
            self.repo.reservations.append(_Reservation(req.po_line_id, sim.invoice_id, req.qty))
        sim.runs.append(result)
        self._set_status(sim, STATUS_FOR_OUTCOME[result.decision.outcome], vendor_id=result.vendor.id if result.vendor else None)
        return result

    def _set_status(self, sim: SimInvoice, status: str, vendor_id: int | None = None) -> None:
        sim.status = status
        prev = self.repo.invoices.get(sim.invoice_id)
        inv = sim.canonical
        self.repo.invoices[sim.invoice_id] = PriorInvoice(
            invoice_id=sim.invoice_id, internal_ref=sim.internal_ref,
            vendor_id=vendor_id if vendor_id is not None else (prev.vendor_id if prev else None),
            invoice_number=inv.invoice_number, invoice_number_norm=normalize_invoice_number(inv.invoice_number),
            invoice_date=inv.invoice_date, total=inv.total if inv.total is not None else inv.subtotal, status=status,
        )

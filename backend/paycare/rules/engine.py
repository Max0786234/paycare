"""Run rules stages 4–10 in order and produce an explainable decision."""

from __future__ import annotations

from datetime import date

from paycare.domain.canonical import CanonicalInvoice
from paycare.policy import Policy
from paycare.rules import decision as decision_mod
from paycare.rules import evidence, lines, po, tax, vendor
from paycare.rules.evidence import critical_paths, get_path
from paycare.rules.repository import Repository
from paycare.rules.types import EngineResult


def evaluate(inv: CanonicalInvoice, verification: dict[str, str], repo: Repository, policy: Policy, *,
             invoice_id: int | None = None, today: date | None = None) -> EngineResult:
    today = today or date.today()
    s_evidence = evidence.run(inv, verification, policy, today)
    s_vendor, v = vendor.run(inv, repo, policy, today)
    s_po, p, how = po.run(inv, repo, policy, v)
    s_lines, matches = lines.run_lines(inv, p, repo, policy, invoice_id)
    s_receipt = lines.run_receipt(inv, p, matches, repo, policy, invoice_id)
    s_tax = tax.run(inv, repo, policy, v, p, matches, invoice_id)
    stages = [s_evidence, s_vendor, s_po, s_lines, s_receipt, s_tax]
    d = decision_mod.decide(inv, [c for s in stages for c in s.checks], policy)
    stages.append(decision_mod.stage_result(d))
    return EngineResult(stages=stages, decision=d, vendor=v, po=p, po_match=how, line_matches=matches,
                        reservations=decision_mod.reservations_for(d.outcome, inv, matches))


def uniform_verification(inv: CanonicalInvoice, level: str) -> dict[str, str]:
    """Verification map assigning `level` to every critical field present (tests / fixtures)."""
    return {p: level for p in critical_paths(inv) if get_path(inv, p) is not None}

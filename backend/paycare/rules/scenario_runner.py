"""Execute the scenario manifest against the rules engine using ground-truth extractions.

`python -m paycare.rules.scenario_runner` prints each step's outcome vs the expectation.
Digital invoices get TEXT_LAYER_MATCH evidence; scans get CROSS_CHECKED (i.e. we assume the
document-intelligence layer verified the fields). Evidence failures are tested separately.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from decimal import Decimal

from paycare.config import REPO_ROOT
from paycare.domain.canonical import CanonicalInvoice
from paycare.policy import DEFAULT_POLICY, Policy
from paycare.rules.engine import uniform_verification
from paycare.rules.simulator import Simulator
from paycare.rules.types import EngineResult

DATA = REPO_ROOT / "data"


@dataclass
class StepOutcome:
    scenario: str
    step: dict
    invoice: str | None
    result: EngineResult | None
    expected: dict
    ok: bool
    problems: list[str]


def load_truth(inv_id: str) -> tuple[CanonicalInvoice, dict, bool]:
    rec = json.loads((DATA / "ground_truth" / f"{inv_id}.json").read_text(encoding="utf-8"))
    return CanonicalInvoice.model_validate(rec["invoice"]), rec["expected"], rec["scanned"]


def compare(result: EngineResult, expected: dict, outcome_override: str | None = None) -> list[str]:
    problems = []
    want = outcome_override or expected["outcome"]
    if result.decision.outcome != want:
        problems.append(f"outcome {result.decision.outcome} != expected {want}")
    flagged = result.flagged_codes()
    for code in expected.get("must_flag", []) if not outcome_override else []:
        if code not in flagged:
            problems.append(f"expected flag {code} missing")
    for code in expected.get("must_not_flag", []):
        if code in flagged:
            problems.append(f"unexpected flag {code}")
    if not outcome_override:
        if "vendor_code" in expected and (result.vendor is None or result.vendor.code != expected["vendor_code"]):
            problems.append(f"vendor {result.vendor.code if result.vendor else None} != {expected['vendor_code']}")
        if "po_number" in expected and (result.po is None or result.po.po_number != expected["po_number"]):
            problems.append(f"po {result.po.po_number if result.po else None} != {expected['po_number']}")
        if "po_match" in expected and result.po_match != expected["po_match"]:
            problems.append(f"po_match {result.po_match} != {expected['po_match']}")
        if "routed_to" in expected and result.decision.routed_to_role != expected["routed_to"]:
            problems.append(f"routed_to {result.decision.routed_to_role} != {expected['routed_to']}")
    return problems


def run_scenario(scenario: dict, base_policy: Policy = DEFAULT_POLICY) -> list[StepOutcome]:
    sim = Simulator(base_policy)
    ids: dict[str, int] = {}
    out: list[StepOutcome] = []
    for step in scenario["steps"]:
        action = step["action"]
        inv_key = step.get("invoice")
        if action == "submit":
            inv, expected, scanned = load_truth(inv_key)
            sim_inv = sim.submit(inv, uniform_verification(inv, "CROSS_CHECKED" if scanned else "TEXT_LAYER_MATCH"))
            ids[inv_key] = sim_inv.invoice_id
            res = sim_inv.runs[-1]
            problems = compare(res, expected)
            out.append(StepOutcome(scenario["key"], step, inv_key, res, expected, not problems, problems))
        elif action == "approve":
            sim.approve(ids[inv_key])
        elif action == "reject":
            sim.reject(ids[inv_key])
        elif action == "policy_change":
            cfg = sim.policy.model_dump(mode="json")
            for k, v in step["changes"].items():
                cfg[k] = {**cfg[k], **v} if isinstance(v, dict) else v
            sim.policy = Policy.model_validate(cfg)
        elif action == "policy_restore":
            sim.policy = base_policy
        elif action == "reprocess":
            res = sim.reprocess(ids[inv_key])
            _, expected, _ = load_truth(inv_key)
            problems = compare(res, expected, outcome_override=step["expect_outcome"])
            out.append(StepOutcome(scenario["key"], step, inv_key, res, expected, not problems, problems))
    return out


def main() -> int:
    manifest = json.loads((DATA / "scenarios" / "manifest.json").read_text(encoding="utf-8"))
    failures = 0
    for sc in manifest["scenarios"]:
        print(f"\n== {sc['key']}: {sc['title']}")
        for o in run_scenario(sc):
            d = o.result.decision
            flags = sorted(c.code for c in o.result.checks if c.is_issue)
            tag = "OK " if o.ok else "XX "
            print(f"  {tag}{o.step['action']:9} {o.invoice:4} -> {d.outcome:27} route={d.routed_to_role} flags={flags}")
            for p in o.problems:
                print(f"       ! {p}")
            failures += not o.ok
    print(f"\n{'ALL STEPS MATCH EXPECTATIONS' if not failures else f'{failures} STEP(S) DIFFER'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

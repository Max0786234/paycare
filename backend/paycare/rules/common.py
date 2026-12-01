from __future__ import annotations

from decimal import Decimal

from paycare.domain.money import format_inr
from paycare.policy import Policy
from paycare.rules.types import Check, CheckStatus, StageResult


def mk(policy: Policy, code: str, status: CheckStatus, message: str, **kw) -> Check:
    severity = policy.severity(code) if status in ("WARN", "FAIL") else "info"
    return Check(code=code, status=status, severity=severity, message=message, **kw)


def stage(key: str, label: str, checks: list[Check], summary: str, output: dict | None = None,
          skipped: bool = False) -> StageResult:
    if skipped:
        status = "skipped"
    elif any(c.is_issue and c.severity in ("review", "block") for c in checks):
        status = "fail"
    elif any(c.is_issue for c in checks):
        status = "warn"
    else:
        status = "ok"
    return StageResult(key=key, label=label, status=status, summary=summary, output=output or {}, checks=checks)


def inr(v: Decimal | None) -> str:
    return "—" if v is None else f"INR {format_inr(v)}"


def qty(v: Decimal | None) -> str:
    if v is None:
        return "—"
    return f"{v:.0f}" if v == v.to_integral_value() else f"{v.normalize()}"

"""Versioned policy changes. Versions are immutable (DB trigger); only activation moves."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paycare.db import models as m
from paycare.policy import Policy
from paycare.workflow.audit import audit
from paycare.workflow.review import ReviewError


def _merge(base: dict, changes: dict) -> dict:
    out = dict(base)
    for k, v in changes.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _require_admin(user: m.User) -> None:
    if user.role != "admin":
        raise ReviewError("Only a System Administrator can change policy.", 403)


def create_version(db: Session, user: m.User, changes: dict, note: str | None) -> m.PolicyVersion:
    _require_admin(user)
    current = db.scalars(select(m.PolicyVersion).where(m.PolicyVersion.is_active).with_for_update()).one()
    try:
        policy = Policy.model_validate(_merge(current.config, changes))
    except Exception as exc:  # pydantic ValidationError -> readable 400
        raise ReviewError(f"Invalid policy: {exc}") from exc
    version = (db.scalar(select(func.max(m.PolicyVersion.version))) or 0) + 1
    current.is_active = False
    db.flush()
    row = m.PolicyVersion(version=version, config=policy.model_dump(mode="json"), is_active=True, note=note,
                          created_by_user_id=user.id)
    db.add(row)
    db.flush()
    audit(db, user, "policy", row.id, "policy_version_created",
          before={"version": current.version}, after={"version": version, "changes": changes, "note": note})
    return row


def activate(db: Session, user: m.User, version: int) -> m.PolicyVersion:
    _require_admin(user)
    target = db.scalars(select(m.PolicyVersion).where(m.PolicyVersion.version == version)).first()
    if target is None:
        raise ReviewError(f"Policy version {version} does not exist", 404)
    current = db.scalars(select(m.PolicyVersion).where(m.PolicyVersion.is_active).with_for_update()).one()
    if current.id != target.id:
        current.is_active = False
        db.flush()
        target.is_active = True
        db.flush()
        audit(db, user, "policy", target.id, "policy_version_activated",
              before={"version": current.version}, after={"version": version})
    return target

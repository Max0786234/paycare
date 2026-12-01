from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from paycare.db import models as m


def audit(db: Session, actor: m.User | str, entity_type: str, entity_id: int | None, action: str,
          before: dict[str, Any] | None = None, after: dict[str, Any] | None = None, run_id: int | None = None) -> None:
    if isinstance(actor, m.User):
        label, uid = f"user:{actor.name}", actor.id
    else:
        label, uid = actor, None
    db.add(m.AuditLog(actor_user_id=uid, actor_label=label, entity_type=entity_type, entity_id=entity_id,
                      action=action, before=before, after=after, run_id=run_id))

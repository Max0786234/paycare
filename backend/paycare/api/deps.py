from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from paycare.db import models as m
from paycare.db.session import get_session
from paycare.workflow.review import ReviewError, user_for_role


# Single DB dependency for every router (so one override/config governs all endpoints).
db_session = get_session


def current_user(x_demo_role: str | None = Header(default=None), db: Session = Depends(get_session)) -> m.User:
    """Demo identity: the role switcher sends X-Demo-Role; the server maps it to the seeded user.
    Every authority check happens server-side against this user."""
    role = x_demo_role or "ap_executive"
    if role not in m.USER_ROLES:
        raise HTTPException(400, f"Unknown role {role}")
    try:
        return user_for_role(db, role)
    except ReviewError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


def http_error(exc: ReviewError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


def ser(v):
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


def user_dict(u: m.User | None) -> dict | None:
    return None if u is None else {"id": u.id, "name": u.name, "role": u.role}

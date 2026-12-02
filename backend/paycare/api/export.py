"""CSV export of approved invoices (file export for ERP import; no ERP is called)."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from paycare.api.deps import current_user, db_session, http_error
from paycare.db import models as m
from paycare.workflow.export import export_approved_csv
from paycare.workflow.review import ReviewError

router = APIRouter(prefix="/api", tags=["export"])


@router.get("/exports/approved-invoices.csv")
def approved_invoices_csv(db: Session = Depends(db_session), user: m.User = Depends(current_user)) -> Response:
    try:
        body, rows = export_approved_csv(db, user)
        db.commit()  # the audit entry
    except ReviewError as exc:
        db.rollback()
        raise http_error(exc) from exc
    name = f"paycare-approved-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.csv"
    return Response(
        content="﻿" + body,  # BOM so Excel opens UTF-8 (₹, non-ASCII names) correctly
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Row-Count": str(rows)},
    )

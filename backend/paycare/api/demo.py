"""Demo scenarios (same intake path as uploads) and the Admin-only environment reset."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from paycare.api.deps import current_user, db_session
from paycare.config import REPO_ROOT
from paycare.db import models as m
from paycare.seed.loader import ResetBusy, reset_with_retry
from paycare.workflow import intake

router = APIRouter(prefix="/api", tags=["demo"])
DATA = REPO_ROOT / "data"


def _manifest() -> dict:
    return json.loads((DATA / "scenarios" / "manifest.json").read_text(encoding="utf-8"))


@router.get("/demo/scenarios")
def scenarios() -> dict:
    man = _manifest()
    for inv_id, info in man["invoices"].items():
        gt = json.loads((DATA / "ground_truth" / f"{inv_id}.json").read_text(encoding="utf-8"))
        info["expected_outcome"] = gt["expected"]["outcome"]
        info["expected_flags"] = gt["expected"].get("must_flag", [])
    return man


def _sample(inv_id: str) -> tuple[bytes, str]:
    info = _manifest()["invoices"].get(inv_id)
    if info is None:
        raise HTTPException(404, "Unknown sample")
    path = DATA / info["file"]
    return path.read_bytes(), path.name


@router.get("/demo/samples/{inv_id}.pdf")
def sample_pdf(inv_id: str) -> Response:
    content, name = _sample(inv_id)
    return Response(content, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


@router.post("/demo/samples/{inv_id}/submit")
def submit_sample(inv_id: str, db: Session = Depends(db_session), user: m.User = Depends(current_user)) -> dict:
    """Sends the sample's exact bytes through the normal intake endpoint logic (source = 'sample')."""
    content, name = _sample(inv_id)
    r = intake.receive(db, content, name, "sample", user)
    db.commit()
    return {"invoice_id": r.invoice_id, "internal_ref": r.internal_ref, "job_id": r.job_id}


class ResetBody(BaseModel):
    confirm: str


@router.post("/admin/reset")
def reset(body: ResetBody, db: Session = Depends(db_session), user: m.User = Depends(current_user)) -> dict:
    if user.role != "admin":
        raise HTTPException(403, "Only a System Administrator can reset the demo environment.")
    if body.confirm != "RESET":
        raise HTTPException(400, "Type RESET to confirm.")
    label = f"user:{user.name}"  # read before the reset truncates the users table
    try:
        return reset_with_retry(db, actor_label=label, note="Reset from Settings")
    except ResetBusy as exc:
        raise HTTPException(503, "The system is busy processing; please try the reset again in a few seconds.") from exc

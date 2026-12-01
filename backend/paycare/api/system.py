from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from paycare.config import get_settings
from paycare.db.models import USER_ROLES
from paycare.db.session import get_session
from paycare.docintel import ocr
from paycare.policy import CHECK_CATALOG
from paycare.workflow.stages import PIPELINE_STAGES

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health(db: Session = Depends(get_session)) -> dict:
    db_ok, revision, error = True, None, None
    try:
        revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
    except Exception as exc:  # surfaced to the caller, never swallowed silently
        db_ok, error = False, str(exc.__class__.__name__)
    return {"status": "ok" if db_ok else "degraded", "database": db_ok, "schema_revision": revision,
            "error": error}


@router.get("/meta")
def meta() -> dict:
    s = get_settings()
    return {
        "stages": [{"key": k, "label": label} for k, label in PIPELINE_STAGES],
        "roles": list(USER_ROLES),
        "checks": [c.model_dump() for c in CHECK_CATALOG.values()],
        "gst_registration_note": (
            "GST registration not verified — no authoritative registry was consulted. "
            "GSTIN format and checksum checks are offline validity checks only."
        ),
        "capabilities": {
            "llm_configured": bool(s.hf_token and (s.extract_text_model or s.extract_vision_model)),
            "llm_provider": "Hugging Face Inference Providers",
            "text_model": s.extract_text_model or s.extract_vision_model or None,
            "vision_model": s.extract_vision_model or None,
            "ocr_available": ocr.tesseract_available(),
        },
    }

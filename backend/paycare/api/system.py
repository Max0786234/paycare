from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from paycare.db.models import USER_ROLES, PolicyVersion
from paycare.db.session import get_session
from paycare.policy import CHECK_CATALOG, DEFAULT_POLICY, Policy

router = APIRouter(prefix="/api", tags=["system"])

PIPELINE_STAGES = [
    ("intake", "Intake"),
    ("document", "Document analysis"),
    ("extraction", "Extraction"),
    ("evidence", "Evidence verification"),
    ("vendor", "Vendor identification"),
    ("po", "PO discovery"),
    ("lines", "Line matching"),
    ("receipt", "Receipt check (GRN)"),
    ("tax_duplicates", "Tax, arithmetic & duplicates"),
    ("decision", "Decision"),
]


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
    return {
        "stages": [{"key": k, "label": label} for k, label in PIPELINE_STAGES],
        "roles": list(USER_ROLES),
        "checks": [c.model_dump() for c in CHECK_CATALOG.values()],
        "gst_registration_note": (
            "GST registration not verified — no authoritative registry was consulted. "
            "GSTIN format and checksum checks are offline validity checks only."
        ),
    }


@router.get("/policy/active")
def active_policy(db: Session = Depends(get_session)) -> dict:
    row = db.scalars(select(PolicyVersion).where(PolicyVersion.is_active)).first()
    if row is None:
        return {"version": None, "source": "built-in default", "config": DEFAULT_POLICY.model_dump(mode="json")}
    return {"version": row.version, "source": "database", "config": Policy.model_validate(row.config).model_dump(mode="json")}

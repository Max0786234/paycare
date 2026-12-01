"""Workflow test support: committed transactions against the test DB, seeded world, test-only
extraction client keyed by document hash (the oracle), synchronous worker steps."""

from __future__ import annotations

import hashlib

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from paycare.config import REPO_ROOT
from paycare.docintel.llm import LLMError
from paycare.seed.loader import reset_and_seed
from paycare.synth.specs import build_specs
from paycare.workflow import extractors, intake, worker
from tests.oracle import OracleClient, verbatim_json

SPECS = {s.id: s for s in build_specs()}
ALL_TABLES = ("environment_resets",)


def sample_bytes(inv_id: str) -> bytes:
    return (REPO_ROOT / "data" / "invoices" / SPECS[inv_id].filename).read_bytes()


class OracleFactory:
    """Test-only stand-in for the LLM: returns what is printed on the matching sample PDF."""

    def __init__(self):
        self.by_sha = {hashlib.sha256(sample_bytes(i)).hexdigest(): s for i, s in SPECS.items()}
        self.calls = 0
        self.fail_with: str | None = None
        self.overrides: dict[str, dict] = {}

    def __call__(self, method: str, sha: str):
        if self.fail_with:
            raise LLMError(self.fail_with)
        self.calls += 1
        spec = self.by_sha[sha]
        return OracleClient(verbatim_json(spec, **self.overrides.get(spec.id, {})))


def setup_world(engine) -> tuple[sessionmaker, OracleFactory]:
    sf = sessionmaker(bind=engine, expire_on_commit=False)
    with sf() as db, db.begin():
        reset_and_seed(db, actor_label="test")
    factory = OracleFactory()
    extractors.set_factory(factory)
    return sf, factory


def teardown_world(engine) -> None:
    extractors.set_factory(None)
    with engine.begin() as conn:
        tables = conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' "
                                   "AND tablename <> 'alembic_version'")).scalars().all()
        conn.execute(text(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE"))


def submit(sf: sessionmaker, inv_id: str, process: bool = True, source: str = "sample") -> int:
    with sf() as db, db.begin():
        r = intake.receive(db, sample_bytes(inv_id), SPECS[inv_id].filename, source, None)
    if process:
        worker.run_one(sf)  # OCR auto-detected: off on the Windows host, on in Docker
    return r.invoice_id


def drain(sf: sessionmaker) -> int:
    n = 0
    while worker.run_one(sf) is not None:
        n += 1
    return n


def session(sf: sessionmaker) -> Session:
    return sf()

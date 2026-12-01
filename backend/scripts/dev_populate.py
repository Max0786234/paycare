"""DEV ONLY — populate the local database for UI development WITHOUT a real model.

Extraction uses the TEST-ONLY oracle transcriber (tests/oracle.py), recorded with model id
'test-oracle' and provider 'test' so it is visibly not a real extraction anywhere in the UI.
Never use this for demos or metrics; reset the environment afterwards
(`python -m paycare.seed --reset`).

  python scripts/dev_populate.py            # runs the scenario manifest end-to-end
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paycare.config import REPO_ROOT  # noqa: E402
from paycare.db.session import session_factory  # noqa: E402
from paycare.seed.loader import reset_and_seed  # noqa: E402
from paycare.workflow import extractors, intake, policy_service, review  # noqa: E402
from tests.wf_support import OracleFactory, drain, sample_bytes, SPECS  # noqa: E402


def main() -> int:
    sf = session_factory()
    with sf() as db, db.begin():
        reset_and_seed(db, actor_label="dev:populate", note="DEV ONLY: test-oracle extraction")
    extractors.set_factory(OracleFactory())
    manifest = json.loads((REPO_ROOT / "data" / "scenarios" / "manifest.json").read_text(encoding="utf-8"))
    ids: dict[str, int] = {}
    for sc in manifest["scenarios"]:
        for st in sc["steps"]:
            a, inv = st["action"], st.get("invoice")
            with sf() as db, db.begin():
                if a == "submit":
                    ids[inv] = intake.receive(db, sample_bytes(inv), SPECS[inv].filename, "sample", None).invoice_id
                elif a in ("approve", "reject"):
                    getattr(review, a)(db, ids[inv], review.user_for_role(db, st["role"]), st["comment"])
                elif a == "policy_change":
                    policy_service.create_version(db, review.user_for_role(db, "admin"), st["changes"], st["note"])
                elif a == "reprocess":
                    review.reprocess(db, ids[inv], review.user_for_role(db, "admin"), trigger="policy_change")
                elif a == "policy_restore":
                    policy_service.activate(db, review.user_for_role(db, "admin"), 1)
            drain(sf)
    print(f"Populated {len(ids)} invoices with TEST-ORACLE extraction (dev only).")
    return 0


if __name__ == "__main__":
    sys.exit(main())

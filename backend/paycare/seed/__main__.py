"""python -m paycare.seed --reset   — reset the demo environment to the deterministic baseline."""

import argparse
import sys

from paycare.db.session import get_engine
from sqlalchemy.orm import Session

from paycare.seed.loader import reset_and_seed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset", action="store_true", help="required: truncates data and reseeds")
    args = parser.parse_args()
    if not args.reset:
        parser.error("refusing to run without --reset (this truncates all data)")
    with Session(get_engine()) as db, db.begin():
        summary = reset_and_seed(db, actor_label="cli:seed")
    print("Seeded:", summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())

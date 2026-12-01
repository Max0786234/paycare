"""python -m paycare.synth  — (re)generate sample invoices, ground truth and scenario manifest.

Outputs (committed to the repo so demos never depend on regeneration):
  data/invoices/<id>_<slug>.pdf
  data/ground_truth/<id>.json
  data/scenarios/manifest.json
"""

from __future__ import annotations

import hashlib
import json
import sys

from paycare.config import REPO_ROOT
from paycare.seed.data import SEED_VERSION
from paycare.synth.render import render_pdf
from paycare.synth.scan import degrade
from paycare.synth.scenarios import SCENARIOS
from paycare.synth.specs import build_canonical, build_specs

DATA = REPO_ROOT / "data"


def main() -> int:
    inv_dir, gt_dir, sc_dir = DATA / "invoices", DATA / "ground_truth", DATA / "scenarios"
    for d in (inv_dir, gt_dir, sc_dir):
        d.mkdir(parents=True, exist_ok=True)
    for old in inv_dir.glob("*.pdf"):
        old.unlink()

    specs = build_specs()
    index = {}
    for spec in specs:
        pdf = render_pdf(spec)
        if spec.scan:
            pdf = degrade(pdf, spec.scan, seed=spec.id, stain=spec.stain)
        (inv_dir / spec.filename).write_bytes(pdf)
        truth = build_canonical(spec)
        record = {
            "id": spec.id,
            "file": f"invoices/{spec.filename}",
            "sha256": hashlib.sha256(pdf).hexdigest(),
            "scenario": spec.scenario,
            "title": spec.title,
            "layout": spec.layout,
            "scanned": spec.scan is not None,
            "scan_quality": spec.scan,
            "printed_fields_note": "Ground truth contains only what is printed; unprinted fields are null.",
            "invoice": json.loads(truth.model_dump_json()),
            "expected": spec.expected,
        }
        (gt_dir / f"{spec.id}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
        index[spec.id] = {"file": record["file"], "title": spec.title, "scanned": record["scanned"]}
        print(f"  {spec.id:4} {spec.layout:8} {'scan:' + spec.scan if spec.scan else 'digital':12} {spec.filename}")

    manifest = {"seed_version": SEED_VERSION, "invoices": index, "scenarios": SCENARIOS}
    (sc_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Generated {len(specs)} invoices, {len(SCENARIOS)} scenarios -> {DATA}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

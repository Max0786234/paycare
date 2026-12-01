"""Measure how often independent Tesseract OCR confirms each critical field on the scanned samples.

The model reading is simulated with the ground-truth transcription (test oracle), so this isolates
the OCR side: "if the model read the scan correctly, could OCR independently confirm it?".
Run inside the Docker base image (Tesseract installed):
  docker run --rm -v ${PWD}:/app -w /app/backend paycare-base python scripts/ocr_crosscheck_report.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paycare.config import REPO_ROOT  # noqa: E402
from paycare.docintel import ocr, pipeline  # noqa: E402
from paycare.synth.specs import build_specs  # noqa: E402
from tests.oracle import OracleClient, verbatim_json  # noqa: E402


def main() -> int:
    if not ocr.tesseract_available():
        print("Tesseract not available — run inside the Docker image.")
        return 2
    total = verified = 0
    for spec in [s for s in build_specs() if s.scan]:
        pdf = (REPO_ROOT / "data" / "invoices" / spec.filename).read_bytes()
        res = pipeline.run(pdf, OracleClient(verbatim_json(spec)), use_ocr=True)
        fields = {p: e for p, e in res.evidence.items() if e.level != "NOT_FOUND"}
        ok = [p for p, e in fields.items() if e.level == "CROSS_CHECKED"]
        total += len(fields)
        verified += len(ok)
        print(f"{spec.id:4} scan:{spec.scan:6} cross-checked {len(ok)}/{len(fields)}  ({res.timings_ms['evidence']} ms)")
        for p, e in fields.items():
            if e.level != "CROSS_CHECKED":
                print(f"       {p:22} {e.level:12} {e.notes}")
    print(f"\nOverall: {verified}/{total} critical fields independently confirmed by OCR "
          f"({verified / total:.0%}). Unconfirmed fields go to human review by design.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

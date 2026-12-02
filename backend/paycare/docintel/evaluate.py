"""Live extraction evaluation against ground truth (needs LLM_API_KEY + model config).

  python -m paycare.docintel.evaluate [--only H1,E2a] [--model org/model]

Reports, per invoice and overall: field-level exact-match accuracy (text vs scanned reported
separately), evidence levels, latency, and whether the rules engine reaches the expected outcome
for standalone invoices. Results are written to data/eval/<timestamp>.json. Only measured numbers
are reported — this is the source for any accuracy figure quoted in the README or demo.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime

from paycare.config import REPO_ROOT, get_settings
from paycare.docintel import pipeline
from paycare.docintel.llm import LLMError, OpenAICompatibleClient
from paycare.domain.canonical import CanonicalInvoice
from paycare.policy import DEFAULT_POLICY
from paycare.rules.engine import evaluate as run_rules
from paycare.rules.repository import InMemoryRepository

DATA = REPO_ROOT / "data"
HEADER = ("invoice_number", "invoice_date", "vendor_gstin", "po_reference", "subtotal", "cgst_total", "sgst_total",
          "igst_total", "total")
LINE = ("qty", "unit_price", "taxable_value", "line_total")
STANDALONE = {"H1", "E2a", "E2b", "E4a", "E4b", "X1", "X2", "X3", "X4", "X5", "X6", "X7", "X8", "X9", "X10"}


def field_scores(got: CanonicalInvoice, truth: CanonicalInvoice) -> dict[str, bool]:
    out = {}
    for f in HEADER:
        t = getattr(truth, f)
        if t is not None or getattr(got, f) is not None:
            out[f] = getattr(got, f) == t
    for i, tl in enumerate(truth.lines):
        gl = got.lines[i] if i < len(got.lines) else None
        for f in LINE:
            t = getattr(tl, f)
            if t is not None:
                out[f"lines[{i}].{f}"] = gl is not None and getattr(gl, f) == t
    out["line_count"] = len(got.lines) == len(truth.lines)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--model", default="")
    args = ap.parse_args()
    s = get_settings()
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    records = sorted((json.loads(p.read_text(encoding="utf-8")) for p in (DATA / "ground_truth").glob("*.json")),
                     key=lambda r: r["id"])
    rows, totals = [], {"text": [0, 0], "vision": [0, 0]}
    for rec in records:
        if only and rec["id"] not in only:
            continue
        model = args.model or (s.extract_vision_model if rec["scanned"] else s.extract_text_model) or s.extract_vision_model
        try:
            client = OpenAICompatibleClient(s.llm_key, model, s.llm_url, provider=s.llm_provider_name)
            started = time.perf_counter()
            res = pipeline.run((DATA / rec["file"]).read_bytes(), client)
            elapsed = int((time.perf_counter() - started) * 1000)
        except (LLMError, ValueError) as exc:
            rows.append({"id": rec["id"], "error": str(exc)})
            print(f"{rec['id']:4} ERROR {exc}")
            continue
        truth = CanonicalInvoice.model_validate(rec["invoice"])
        scores = field_scores(res.extraction.canonical, truth)
        ok, n = sum(scores.values()), len(scores)
        totals[res.extraction.method][0] += ok
        totals[res.extraction.method][1] += n
        outcome = None
        if rec["id"] in STANDALONE:
            outcome = run_rules(res.extraction.canonical, res.verification, InMemoryRepository.from_seed(),
                                DEFAULT_POLICY, invoice_id=1, today=date.today()).decision.outcome
        row = {"id": rec["id"], "method": res.extraction.method, "model": res.extraction.model_id,
               "fields_correct": ok, "fields_total": n, "wrong": [k for k, v in scores.items() if not v],
               "evidence": res.evidence_summary, "ocr_used": res.ocr_used, "latency_ms": elapsed,
               "timings_ms": res.timings_ms, "parse_notes": res.extraction.parse_notes,
               "outcome": outcome, "expected_outcome": rec["expected"]["outcome"] if outcome else None}
        rows.append(row)
        print(f"{rec['id']:4} {row['method']:6} fields {ok}/{n}  evidence={row['evidence']}  {elapsed} ms"
              + (f"  outcome={outcome} (expected {row['expected_outcome']})" if outcome else ""))
    summary = {m: (f"{c}/{t} ({c / t:.1%})" if t else "n/a") for m, (c, t) in totals.items()}
    print("\nField accuracy:", summary)
    out_dir = DATA / "eval"
    out_dir.mkdir(exist_ok=True)
    path = out_dir / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2, default=str), encoding="utf-8")
    print("Saved", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# PayCare — AI-assisted invoice processing (PDF → reasoned decision)

PayCare takes a supplier invoice PDF and produces a clear, explained decision: **Ready for authorisation**, **Review required** or **Blocked**. Every step in between is visible as it runs.

> **AI extracts and interprets. Deterministic rules validate and decide. People handle exceptions and authorise payment.**


## What happens to an invoice
| # | Stage | What it does |
|---|---|---|
| 1 | Intake | Stores the PDF, hashes it, blocks exact re-submissions before any AI is spent |
| 2 | Document analysis | Text-layer PDF vs scanned image; renders pages |
| 3 | Extraction | An LLM (Groq: `gpt-oss-120b` for text PDFs, `qwen3.8-27b` for scans) **transcribes values verbatim**; PayCare parses amounts and dates deterministically |
| 4 | Evidence verification | Each critical value must be found in the PDF text layer, or confirmed by an **independent OCR read** of the scan, or by a human. Arithmetic that adds up is *not* treated as proof. |
| 5 | Vendor identification | GSTIN → name/alias → fuzzy (flagged) |
| 6 | PO discovery | Explicit reference, or **inferred** from the vendor's open POs (always needs confirmation) |
| 7 | Line matching | Invoice lines ↔ PO lines; price tolerance (stricter of % and INR cap), unit of measure |
| 8 | Receipt check | Billed ≤ received − already invoiced − **held by other invoices under review** (reservation ledger) |
| 9 | Tax & duplicates | CGST+SGST vs IGST by state, GST amounts, totals with round-off, duplicate and near-duplicate detection |
| 10 | Decision | Policy severities over all findings → outcome, plain-English reasons, recommended action, routing by approval limit |

GSTIN checks are **offline format/checksum checks**. GST *registration* is verified only **manually by Procurement on the official GST portal** (Search Taxpayer). PayCare records who checked what and when, and never calls a registry API. Until a check is recorded, registration is shown as *not verified*.

## Demo scenarios (Invoices → Demo scenarios)
| Scenario | What it shows |
|---|---|
| Happy path | Clean invoice → ready for authorisation → Finance Manager approves (AP Executive's limit is enforced by the server) |
| 1. Split invoices | 6 + 4 laptops received; second invoice bills 5 → review (1 unit over-billed across invoices); rejection releases the held quantity; corrected re-bill passes |
| 2. Poor scans | No PO number → PO inferred and must be confirmed; another scan has no readable total → critical field missing |
| 3. Near-duplicate | Same invoice re-sent as a scan with the number reformatted (`INV/2026/42` vs `INV-2026-0042`) → blocked; same amount two days later → suspected duplicate |
| 4. Tolerance & GST | 3% over PO price → review; admin raises tolerance (policy v2) → reprocess creates **run 2** (run 1 kept) → passes; intra-state vendor charging IGST → review |
| Coverage | Blocked/unknown vendor, arithmetic error, services two-way match, tax-inclusive prices, closed PO, missing GRN, GSTIN typo, extra charge line, clean scan |

Expected outcomes for all 21 sample PDFs are in `data/ground_truth/*.json`.

## Run locally (Windows / PowerShell)
Prerequisites: Docker Desktop, Python 3.12, Node 20+.
```powershell
copy .env.example .env          # set LLM_API_KEY (Groq); model names are pre-filled
docker compose up -d db         # Postgres 16 on localhost:5433

cd backend
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\alembic upgrade head
.venv\Scripts\python -m paycare.seed --reset        # deterministic demo baseline
.venv\Scripts\python -m uvicorn paycare.main:app --port 8000

cd ..\frontend
npm install
npm run build                   # served by FastAPI at http://localhost:8000
# or: npm run dev  → http://localhost:5173 (proxies /api)
```
Without `LLM_API_KEY`, runs stop visibly at the extraction stage and go to human review; nothing is faked. The independent OCR check needs Tesseract, which is included in the Docker image. On a host without it, scanned fields go to review.

Full image (API + worker + UI + Tesseract): `docker build -t paycare .`. Azure deployment: [docs/03-DEPLOY-AZURE.md](docs/03-DEPLOY-AZURE.md).

## Tests
```powershell
cd backend; .venv\Scripts\python -m pytest            # 260 tests (OCR tests skip without Tesseract)
# with OCR, inside the image:
docker build --target base -t paycare-base .
docker run --rm -v ${PWD}:/app -w /app/backend -e TEST_DATABASE_URL=postgresql+psycopg://paycare:paycare@host.docker.internal:5433/paycare_test paycare-base python -m pytest tests/
```
The tests cover:
- every manifest scenario executed through the HTTP API
- the rules engine against ground truth
- database-enforced immutability of history
- the reservation lifecycle
- restart-safe jobs (lease expiry → interrupted run → retry as a new run)
- server-side approval authority
- evidence location on every sample PDF.

**Measured live on the 21 synthetic invoices** (Groq: `openai/gpt-oss-120b` for text PDFs, `qwen/qwen3.8-27b` for scans, run 2026-12-01, `data/eval/20261201-090809.json`):
- Field-level extraction: text PDFs **223/223 (100%)**, scans **71/73 (97.3%)**.
- Decisions on the 15 standalone invoices: 14/15 match the expected outcome. The 15th (X10) is a clean scan where the model misread a GSTIN character; the independent OCR check did not confirm it, so the invoice went to review instead of approval. This is the intended safe behaviour.
- Latency per invoice: about 3–4 s for text PDFs, 10–30 s for scans. On Groq's free tier, rate-limit waits can stretch a scan to about 100 s.

These are synthetic documents; real-world accuracy will differ.

## Documentation
- [docs/01-ARCHITECTURE.md](docs/01-ARCHITECTURE.md): architecture, restart-safe jobs, evidence levels, reservations, GST labelling, immutability
- [docs/02-SCHEMA.md](docs/02-SCHEMA.md): generated database reference
- [docs/03-DEPLOY-AZURE.md](docs/03-DEPLOY-AZURE.md): deployment

## Assumptions & limitations
- Single buyer entity (ABC Technologies, Karnataka) and INR. One PO per invoice. All companies and GSTINs are fictional.
- Upload is the intake channel. Email intake, a live ERP connection and automated GST IRP verification are out of scope; approved invoices can be exported as CSV for ERP import.
- The demo role switcher replaces authentication. Roles and approval limits are still enforced server-side.
- Payment, TDS and ledger posting are out of scope. "Approved" means authorised for payment by a human.

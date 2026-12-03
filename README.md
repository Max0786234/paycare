# PayCare

**Automated accounts-payable checks for supplier invoices: PDF in, explained decision out.**

PayCare reads a supplier invoice, checks it against the purchase order, the goods actually received, GST rules and earlier invoices, and returns one of three decisions with plain-English reasons: **Ready for authorisation**, **Review required** or **Blocked**. Every step is visible while it runs. A person always gives the final approval.

**Live demo:** https://paycare.icymushroom-5b78a71a.uaenorth.azurecontainerapps.io
(the app scales to zero when idle, so the first visit can take 20–40 s to start)

![PayCare workflow: an invoice is submitted, processed live through 10 stages, approved by a Finance Manager, and a re-sent copy is blocked as a duplicate](docs/media/paycare-workflow.gif)

---

## The problem

A company receives hundreds of supplier invoices a month. Before paying one, an accounts-payable clerk has to check that:
- the company actually ordered those goods, at that price (purchase order);
- the goods actually arrived (goods receipt note, GRN);
- the GST is the right type and amount;
- the same invoice has not already been paid.

Done by hand, this is slow, and it fails in expensive ways: duplicate payments, paying for goods that never arrived, paying above the agreed price. Real invoices make it harder still. Every vendor uses a different layout, some invoices are poor scans, PO numbers are sometimes only implied, and critical fields can be missing.

## How PayCare handles it

> **AI extracts and interprets. Deterministic rules validate and decide. People handle exceptions and authorise payment.**

The language model only **transcribes** what is printed on the invoice. All parsing, arithmetic, matching and decisions are ordinary, tested Python code: the same input always gives the same answer, with the reason attached.

| # | Stage | What happens |
|---|---|---|
| 1 | Intake | Store and fingerprint the PDF; block exact re-submissions before any AI is used |
| 2 | Document analysis | Detect a text-based PDF vs a scanned image; render the pages |
| 3 | Extraction | An LLM transcribes the values verbatim; amounts and dates are parsed by code |
| 4 | Evidence | Each critical value must be **found on the page**: in the PDF text, by an independent OCR read of a scan, or confirmed by a person. Totals that add up are *not* treated as proof. |
| 5 | Vendor | Match by GSTIN, then name or alias, then fuzzy match (flagged) |
| 6 | Purchase order | Use the referenced PO, or infer it from the vendor's open POs (a person must confirm) |
| 7 | Line matching | Pair invoice lines with PO lines; check price within tolerance; check the unit of measure (convert only with recorded master data) |
| 8 | Receipt check | Billed quantity ≤ received − already invoiced − held by other invoices under review |
| 9 | Tax and duplicates | CGST+SGST vs IGST by state, GST amounts, totals, duplicate and near-duplicate detection |
| 10 | Decision | Apply policy severities to every finding; return the outcome, reasons, recommended action and who must approve it (by amount) |

People then work the exceptions. Each role has its own powers, enforced by the server:
- the **AP Executive** confirms or corrects values and rejects invoices;
- **Procurement** resolves PO, vendor and goods-receipt issues;
- the **Finance Manager** approves invoices above the AP limit;
- the **Administrator** changes policy and has no approval authority.

Every correction starts a new run. Earlier runs are never overwritten.

## Results (measured, synthetic data)

All figures come from scripts and tests in this repository, run on 21 synthetic invoices: 4 vendor layouts, 5 of them scanned images.

| What | Result |
|---|---|
| Field extraction, text PDFs | **223 / 223** fields correct (100%) |
| Field extraction, scanned PDFs | **71 / 73** fields correct (97.3%) |
| Decisions on the 15 stand-alone invoices | **14 / 15** match the expected outcome; the 15th is a scan where the model misread one GSTIN character. OCR did not confirm it, so the invoice went to **review instead of approval**, which is the intended safe behaviour. |
| Independent OCR cross-check on scans | 34 / 39 critical fields confirmed (87%); the unconfirmed ones go to a person |
| Automated tests | **312 passing** (full suite with OCR, in Docker) |
| Time per invoice on the live deployment | about 20–40 s from upload to decision (mostly the LLM call) |

Source: `data/eval/20261201-090809.json` (Groq: `openai/gpt-oss-120b` for text PDFs, `qwen/qwen3.8-27b` for scans). These are synthetic documents; accuracy on real invoices will differ.

## Edge cases it handles

| Scenario | What PayCare does |
|---|---|
| **Split invoices over-bill together** | 10 laptops received as 6 + 4. Invoice 1 bills 6 and is approved. Invoice 2 bills 5, but only 4 received units remain → *review: 1 unit over-billed across invoices*. No single invoice looks wrong on its own. |
| **Poor scan, no PO number** | The PO is inferred from the vendor's open POs and line items → a person must confirm it. A scan with an unreadable total → *critical field missing*; the total is never guessed. |
| **Near-duplicate resubmission** | The same invoice is re-sent as a scan from another template with the number reformatted (`INV/2026/42`) → *blocked as a duplicate* of the original. |
| **Price over tolerance + policy change** | 3% above the PO price → review. An admin raises the tolerance (policy version 2) and reprocesses: **run 2** passes, and run 1 stays on record. |
| **Wrong GST type** | An intra-state vendor charges IGST instead of CGST+SGST → review. |
| More | Blocked or unknown vendor, arithmetic error, services without a goods receipt, tax-inclusive prices, closed PO, missing goods receipt, GSTIN typo (checksum), unmatched line, unit conversion (boxes vs reams), clean scan approved via OCR cross-check |

Expected outcomes for every sample are in `data/ground_truth/*.json`.

## Features

- **Live run view:** stages stream in as they run; each value has its evidence level and is highlighted on the page image.
- **Dashboard:** throughput, touchless rate, exceptions by reason and by vendor, priority actions.
- **Review queue:** exceptions routed to the right role, with comment threads.
- **Review checklist on every invoice:** one row per check area (values read correctly, vendor, GST registration, PO, lines and prices, goods received, tax and duplicates, your approval authority) with ✓ / ⚠ / ✕, the owning role and a link to the detail.
- **Role-aware guidance:** a "How this page works" panel on every page with a tip for the current role, and a "Your focus" panel on the dashboard (what is waiting for you, its value and age).
- **Authorisation summary:** before approving, the approver sees everything PayCare verified, the run and policy version used.
- **Procurement analysis:** per-PO utilisation (delivered, invoiced, held by invoices in review, open to invoice) with warnings for over-claimed or undelivered lines; searchable goods receipts.
- **Versioned policy editor:** tolerances, approval limits and check severities, with minimum severities so safety checks cannot be switched off.
- **Restart-safe processing:** jobs use leases and heartbeats; an interrupted run is retried as a new run.
- **Concurrency-safe:** two invoices against the same PO at once cannot both take the same received goods.
- **Immutable history:** the database itself refuses edits or deletes of runs, findings, decisions and the audit log.
- **GST registration:** Procurement checks the official GST portal and records the result, with who checked it and when. No third-party APIs.
- **CSV export:** approved invoices, for import into an ERP or accounting system (audited).

## Architecture

```mermaid
flowchart LR
  U[Browser: React SPA] -- REST + live events --> A[FastAPI]
  A -- enqueue --> J[(Postgres: jobs, runs, evidence, ledger, audit)]
  W[Background worker] -- claim with lease --> J
  W --> X[LLM transcription]
  W --> O[Tesseract OCR cross-check]
  W --> R[Rules engine: stages 4-10]
  R --> J
```

A single container serves the API, the background worker and the UI. Postgres holds everything, including the PDFs and page images, so a redeploy loses nothing.

| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Pydantic 2, Alembic, PostgreSQL 16 |
| Document AI | Groq-hosted LLMs (OpenAI-compatible API), PyMuPDF, Tesseract OCR, RapidFuzz |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS, TanStack Query |
| Hosting | Azure Container Apps (scale to zero) + Neon Postgres |
| Testing | pytest (unit, database, HTTP, concurrency), Playwright smoke test |

## Run locally

Prerequisites: Docker Desktop, Python 3.12, Node 20+, and a free [Groq](https://console.groq.com) API key.

```powershell
copy .env.example .env          # add your LLM_API_KEY; model names are pre-filled
docker compose up -d db         # Postgres 16 on localhost:5433

cd backend
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m alembic upgrade head
.venv\Scripts\python -m paycare.seed --reset        # demo vendors, POs and goods receipts
.venv\Scripts\python -m uvicorn paycare.main:app --port 8000

cd ..\frontend
npm install
npm run build                   # then open http://localhost:8000
```

Then go to **Invoices → Demo scenarios** and submit a sample, or upload any PDF. Without an API key, runs stop visibly at extraction and go to human review; nothing is faked.

Full image (API + worker + UI + Tesseract): `docker build -t paycare .`

## Tests

```powershell
cd backend; .venv\Scripts\python -m pytest     # OCR tests skip without Tesseract
# full suite including OCR, inside the image:
docker build --target base -t paycare-base .
docker run --rm -v ${PWD}:/app -w /app/backend -e TEST_DATABASE_URL=postgresql+psycopg://paycare:paycare@host.docker.internal:5433/paycare_test paycare-base python -m pytest tests/
```

The tests cover:
- every demo scenario end to end over HTTP;
- the rules engine against ground truth;
- tolerance boundaries;
- the reservation ledger, including two invoices racing for the same PO;
- crash recovery;
- server-side approval limits;
- database-enforced immutability.

## Documentation

- [Architecture](docs/01-ARCHITECTURE.md): restart-safe jobs, evidence levels, reservation ledger, GST handling, immutability
- [Database schema](docs/02-SCHEMA.md): generated reference for all tables
- [Azure deployment](docs/03-DEPLOY-AZURE.md)

## Scope and limitations

- Single buyer company, INR only, one PO per invoice. All companies and GSTINs are fictional.
- A role switcher stands in for login; roles and approval limits are still enforced on the server.
- Not built: email intake, a live ERP connection (CSV export instead), automated GST registry lookup (needs a business GSTIN or a licensed GST provider), multi-PO invoices, credit-note processing, payments and TDS.


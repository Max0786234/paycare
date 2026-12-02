# PayCare — Architecture


**Core principle:** AI extracts and interprets. Deterministic rules validate and decide. Humans handle exceptions and authorise invoices.

## 0. Key decisions

| Topic | Decision |
|---|---|
| Navigation | 6 pages: Dashboard, Invoices (+ Run view), Review Queue, Procurement, Policies, Audit Log |
| Edge cases | Split over-billing across invoices, poor scans (implied PO, missing total), near-duplicate resubmission, price tolerance + GST type |
| Scanned docs | Vision-capable LLM + independent region re-read (no PaddleOCR/EasyOCR) |
| Background work | In-process worker, Postgres-persisted jobs with leases (no Celery/Redis) |
| Auth | Demo role switcher; role + approval limit enforced server-side |
| GST | IRP out of scope. Offline GSTIN format/checksum and tax-logic checks, clearly labelled |
| LLM provider | **Groq** (OpenAI-compatible API). Originally planned: Hugging Face Inference Providers; replaced by Groq |
| Hosting | **Azure** Container Apps (Consumption, min 0 / max 1) + free **Neon** Postgres (budget ≈ $5/month) |
| Stretch features | None until Phase 7 is complete |

---

## 1. System shape

One deployable container (modular monolith), one PostgreSQL database, one external AI dependency.

```
Azure Container Apps (Consumption, min 0 / max 1 replicas)
┌──────────────────────────────────────────────────────────────────────┐
│ FastAPI process                                                       │
│  ├─ HTTP API  /api/*            ├─ SSE  /api/invoices/{id}/events      │
│  ├─ Static SPA (React build)                                           │
│  └─ Worker (asyncio task, same process)                                │
│       claim job ─► orchestrator ─► stages ─► decision ─► commit         │
│       heartbeat every 10 s          reaper every 30 s + on startup     │
│                                                                        │
│ Domain packages (pure Python, no HTTP/ORM inside rules):               │
│  intake · docintel · matching · validation · decision · reservations   │
│  workflow · review · audit · policy                                    │
└───────────────┬──────────────────────────────────────┬────────────────┘
                ▼                                      ▼
 PostgreSQL (Neon free tier) — data,        Groq API  api.groq.com/openai/v1
 PDFs (bytea), page images, evidence        gpt-oss-120b (text) · qwen3.8-27b (vision)
 crops, jobs
```

### 1.1 LLM usage (Groq)
- Calls go through Groq's OpenAI-compatible **chat completions** endpoint (`docintel/llm.py OpenAICompatibleClient`), authenticated with `LLM_API_KEY`.
- Two model slots: `EXTRACT_TEXT_MODEL` = `openai/gpt-oss-120b` (PDFs with a text layer; this model has no image input) and `EXTRACT_VISION_MODEL` = `qwen/qwen3.8-27b` (scanned pages). Chosen by live evaluation on the synthetic set (`data/eval/`).
- Groq specifics: every schema key is required (nullable), because Groq structured output otherwise omits optional keys. If constrained decoding fails, the client falls back to `json_object` mode with the schema in the prompt. On rate limits it waits the time the provider states (at most 60 s).
- Structured output: we request a JSON schema (`response_format`) where the provider supports it. **The response is always validated with Pydantic regardless.** On a schema failure we make one repair retry, then fail the stage, which sends the invoice to human review.
- Every call records `model_id`, `provider`, `prompt_version`, latency and token usage on the extraction record. Responses are cached by `sha256(document) + model + prompt_version`. A cache hit is shown as **"cached extraction"** in the run view, never as a fresh call.

### 1.2 Azure deployment (as deployed; see docs/03-DEPLOY-AZURE.md)
- **Azure Container Apps** (Consumption) runs one container with **min 0 / max 1 replicas** (scale to zero to keep cost low; expect a cold start after idle). Secrets are stored as Container Apps secrets.
- **Neon** free-tier PostgreSQL instead of Azure Database for PostgreSQL (over the ≈ $5/month budget). It supports `FOR UPDATE SKIP LOCKED` and advisory locks, which the worker relies on.
- **Azure Container Registry** (Basic) holds the image; images are built locally because ACR Tasks are blocked on the student subscription.
- Container Apps restarts replicas on revision deploys and platform maintenance. That is exactly why §3 (restart-safe jobs) is mandatory and not merely nice to have.
- Local development uses docker-compose Postgres with the same image and the same migrations.

---

## 2. Processing pipeline

| # | Stage | Notes |
|---|---|---|
| 1 | Intake | Store bytes, sha256, page count; exact-hash duplicate → short-circuit |
| 2 | Document analysis | Per-page text-layer detection; render every page to PNG (stored) |
| 3 | Extraction | Text path (PyMuPDF words + LLM) or vision path (page images + VLM with field regions) |
| 4 | Evidence verification | Per-field verification level (§4); schema, formats, GSTIN offline checks |
| 5 | Vendor identification | GSTIN → code → normalised name/alias → fuzzy |
| 6 | PO discovery | Normalised exact reference, else inferred (always flagged) |
| 7 | Line matching | Assignment of invoice lines to PO lines; price/qty tolerance |
| 8 | Receipt check | GRN quantities − consumed − reserved by *other* invoices (§5) |
| 9 | Tax, arithmetic & duplicates | Internal consistency (labelled as such), GST type, duplicate rules |
| 10 | Decision | Policy → outcome + reasons + routing; reservations written in same transaction |

Stages 7–10 run inside **one database transaction** that holds per-PO advisory locks (§5.4). They contain no LLM calls, so the transaction is short.

---

## 3. Restart-safe background jobs  *(correction 1)*

### 3.1 Tables
`jobs`: `id, kind, invoice_id, status (queued|running|succeeded|failed|dead), attempts, max_attempts (default 3), run_after, locked_by, locked_at, heartbeat_at, lease_expires_at, current_run_id, last_error, created_at, updated_at`.

`processing_runs.status`: `queued | running | completed | failed | interrupted`.
`processing_steps.status`: `running | ok | warn | fail | skipped | interrupted`.

### 3.2 Rules
1. **Claim atomically**: `UPDATE jobs … WHERE id = (SELECT id FROM jobs WHERE status='queued' AND run_after <= now() ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *`. This sets `locked_by = <host:pid:boot-uuid>`, `lease_expires_at = now() + 60 s` and `attempts += 1`.
2. **Every attempt creates a new `processing_run`** (`run_no` increments, `trigger = upload | retry | reprocess | correction | policy_change`). **A partially executed run is never resumed or rewritten.**
3. **Heartbeat** every 10 s extends the lease while a stage is executing. That covers long LLM calls.
4. **Reaper** runs at worker startup and every 30 s. For each `running` job whose `lease_expires_at < now()`:
   - mark its run `interrupted` (with `finished_at` set and error "worker lost before completion")
   - mark any `running` step `interrupted`
   - write an audit entry
   - if `attempts < max_attempts`, set the job back to `queued` with backoff (`run_after = now() + 15 s × attempts`). Otherwise set the job to `dead`, the invoice to `NEEDS_REVIEW`, and open a review item "Processing failed after N attempts".
5. **No run can stay `running` forever.** Its job either holds a live lease, or the reaper interrupts it within lease + reaper interval (≤ 90 s).
6. **Graceful shutdown** (SIGTERM): stop claiming, let the current stage finish within the grace period, and otherwise leave the job for the reaper.
7. **Retries are cheap and idempotent.** Extraction comes from the cache. Stages 7–10 commit atomically, so an interrupted attempt leaves no half-written reservations.
8. **Failures are never silent.** An exception in a stage sets the step to `fail` and the run to `failed`, stores the error, and sends the invoice to `NEEDS_REVIEW`. A retry is a new run.

### 3.3 Tests (Phase 5)
Expired lease → reaper sets the run to `interrupted` and requeues the job. Max attempts → dead + review item. Two workers claiming concurrently → only one wins. Crash between stages → no reservations persisted.

---

## 4. Evidence for extracted fields, especially scanned pages  *(correction 2)*

### 4.1 Evidence captured
- **Page-level** (all documents): every page rendered to PNG at 200 DPI and stored, `has_text_layer` per page.
- **Region-level** for every critical field: `invoice_number, invoice_date, vendor_name, vendor_gstin, po_reference, subtotal, tax amounts, total`, and per line item `description, qty, unit_price, line_total`.
  - *Digital PDF:* the bbox comes from PyMuPDF word positions where the extracted value occurs in the text layer.
  - *Scanned PDF:* the VLM must return `{value, page, bbox (normalised 0–1000), transcription}` for each field. We validate the bbox (inside the page, non-degenerate, plausible size), **crop the region from the stored page image, and store the crop**.
- **Independent second read (scans):** Tesseract OCR runs on the crop (restricted character set per field type, e.g. digits/separators for amounts). Its result is normalised and compared with the VLM value. Tesseract ships inside the Docker image and is roughly 30 MB.

### 4.2 Verification levels (per field)

| Level | Meaning | Counts as verified? |
|---|---|---|
| `TEXT_LAYER_MATCH` | Value found verbatim in the PDF text layer at the stated location | Yes |
| `CROSS_CHECKED` | Scan: VLM value and independent OCR of the same region agree | Yes |
| `HUMAN_CONFIRMED` | A reviewer looked at the crop and confirmed or corrected the value | Yes |
| `VISION_ONLY` | Scan: a single read (OCR unreadable or no bbox) | **No** |
| `CONFLICT` | The two reads disagree | **No** |
| `PAGE_ONLY` | Value returned without a usable region | **No** |
| `NOT_FOUND` | Field absent; stored as `null`, never guessed | **No** |

### 4.3 Rules
- **Arithmetic reconciliation is reported as a separate check, `INTERNALLY_CONSISTENT`. It can never raise a field's verification level.** A model can misread digits consistently, or "repair" numbers so they add up, so the sums agreeing proves nothing about whether the reading was correct.
- Check `CRITICAL_FIELD_UNVERIFIED`: any critical field below *verified* → **Review required** (default severity `review`; configurable but not below `review` for totals and quantities).
- The reviewer UI shows the crop next to the extracted value with *Confirm* and *Correct* buttons. A correction is stored in `field_corrections`, and reprocessing creates a new run that uses the corrected values (`HUMAN_CONFIRMED`).
- A scanned invoice can therefore reach *Approved for authorisation* only when every critical field is `CROSS_CHECKED` or `HUMAN_CONFIRMED`.

---

## 5. Quantity reservations  *(correction 4)*

A reservation ledger is explicit rather than derived, so that every hold and release can be audited.

### 5.1 Table `po_line_reservations`
`id, po_line_id, invoice_id, invoice_line_id, run_id, qty, amount, state (RESERVED|CONSUMED|RELEASED), release_reason (superseded|rejected|blocked|voided|null), created_at, closed_at, closed_by_user_id`.
Rows are never deleted. State moves only `RESERVED → CONSUMED` or `RESERVED → RELEASED`.

### 5.2 Position of a PO line
```
ordered      = po_lines.qty_ordered
received     = Σ grn_lines.qty_received − qty_rejected
consumed     = Σ reservations CONSUMED
reserved     = Σ reservations RESERVED
available_to_invoice (for invoice X) = (received if GRN required else ordered)
                                       − consumed − reserved(by invoices ≠ X)
```
This is exposed as the SQL view `po_line_position` and shown on the Procurement page and in the run view.

### 5.3 Lifecycle

| Event | Effect (same transaction as the event) |
|---|---|
| Run completes with outcome **Approved for authorisation** or **Review required**, and lines matched | Release this invoice's prior `RESERVED` rows (`superseded`), then insert new `RESERVED` rows for the billed quantity of each matched line |
| Run completes **Blocked** (e.g. duplicate, blocked vendor, closed PO) | Release prior `RESERVED` rows (`blocked`); insert none |
| Run **fails / is interrupted** | No change (the last completed run's reservations stand) |
| Human **approves** | `RESERVED → CONSUMED` for that invoice |
| Human **rejects** | `RESERVED → RELEASED (rejected)`; the quantity becomes available again immediately |
| Human corrects quantities → reprocess | The new run supersedes (release + re-reserve) |
| Admin voids an invoice | `RELEASED (voided)` |

- The **full billed quantity is reserved, even when it exceeds what is available.** Until a human resolves the over-claim, we don't know which invoice is right, and being conservative prevents double payment. The over-commitment shows as negative availability on the PO line.
- Reviews take time, so reservation age is displayed on the Review Queue.

### 5.4 Concurrency
Stages 7–10 acquire `pg_advisory_xact_lock(po_id)` for every PO they touch, **in ascending id order** (no deadlocks). Availability is computed, decided and reserved inside that lock and transaction. Two invoices against the same PO are therefore serialised and can never both consume the same units.

### 5.5 Worked example (edge case 1)
PO-1001 line 1: 10 laptops. GRN-A receives 6 and GRN-B receives 4 (received = 10).
Invoice A bills 6 → available 10 → passes → reserves 6 → approved → 6 consumed.
Invoice B bills 5 → available = 10 − 6 consumed − 0 = 4 → `QTY_EXCEEDS_AVAILABLE` (5 > 4) → Review required → 5 reserved (availability now −1, shown in red).
The reviewer rejects B → 5 released → availability back to 4. The vendor re-bills 4 → passes.

---

## 6. GST checks: offline validity ≠ registration  *(correction 3)*

| Check code | What it proves | UI label |
|---|---|---|
| `GSTIN_FORMAT` | 15-character structure (state code, PAN pattern, entity code, `Z`, check char) | "GSTIN format valid — offline check" |
| `GSTIN_CHECKSUM` | The check character matches the published mod-36 algorithm | "GSTIN checksum valid — offline check" |
| `GSTIN_MATCHES_VENDOR_MASTER` | The invoice GSTIN equals the GSTIN in our vendor master | "Matches vendor master record" |
| `GST_TYPE_BY_STATE` | Intra-state (supplier state = buyer state) → CGST + SGST; inter-state → IGST | "Tax type consistent with states" |
| `GST_AMOUNTS` | rate × taxable value; CGST = SGST; within rounding tolerance | "Tax amounts reconcile" |

- **Registration status is a separate field.** It is `NOT_VERIFIED` unless Procurement has recorded a **manual check on the official GST portal** (Search Taxpayer), in which case it is `MANUAL_ACTIVE`, `MANUAL_CANCELLED`, `MANUAL_SUSPENDED` or `MANUAL_NOT_FOUND`. The `MANUAL_` prefix keeps the provenance visible in the data, and the UI always says "manually checked on the GST portal by &lt;name&gt;, &lt;time&gt;". (Official route only, no third-party APIs.)
- **Accountability:** only Procurement (owner of the vendor master) records checks; AP and Finance can request one (a Procurement task). Records live in the append-only `gstin_verifications` table; a mistake is corrected by a new record pointing to the old one. The latest check applies for `gst_verification_max_age_days` (policy, default 90). Check `GST_REGISTRATION`: none or expired → note; active with matching legal name → pass; name mismatch, cancelled, suspended or not found → review (an admin can raise it to block).
- A passing checksum means only that the number is well-formed. It does **not** mean the GSTIN is registered, active, or belongs to this vendor. The UI and the decision explanations say this explicitly.
- No code path writes a registration status from an automated source. An API-based route (e-invoice IRP "Get GSTIN details", which needs a business GSTIN, or GSTN via a licensed GSP) would have to store the source, timestamp and raw response, and **is not in scope**.
- The vendor-master GSTINs are synthetic. In our assumptions, master-data onboarding (PS-2 territory) is out of scope.

---

## 7. Reproducible edge cases and immutable runs  *(correction 5)*

### 7.1 Reproducibility through the UI
- **Deterministic baseline seed:** the same vendors, POs, GRNs and sample PDFs every time (`python -m paycare.seed --reset`).
- **Scenario manifest** (`data/scenarios/manifest.json`): for each scenario, the ordered steps, the PDF for each step, the human action between steps (e.g. "approve invoice A"), and the expected outcome and check codes.
- **Invoices page → "Demo scenarios" panel:** lists each scenario with its steps. Each PDF has **Download** (for drag-and-drop upload) and **Submit to intake**, which sends *the same bytes through the same upload endpoint* with `source = sample` (labelled). There is no back door around the pipeline.
- **Settings → "Reset demo environment"** (Admin only, typed confirmation): truncates transactional data and re-runs the baseline seed. This is explicitly an *environment reset*, separate from reprocessing. It is logged to `environment_resets`, which is never truncated.
- Phase 5 adds an **API-level scenario test** that executes every manifest step through the HTTP endpoints, exactly as the UI does, and asserts the expected outcomes. Phase 7 adds a Playwright smoke test for the happy path and edge case 1.

### 7.2 Immutability (enforced by the database, not just by convention)
- `processing_steps`, `check_results`, `extractions`, `line_matches`, `field_corrections`, `approvals`, `audit_log` and `environment_resets` are **insert-only**. Postgres triggers reject `UPDATE`/`DELETE`.
- `processing_runs` may be updated only while `status IN ('queued','running')`. A trigger rejects any change to a run in a terminal state.
  - Small exception: inserting step rows for a running run is allowed. Steps are written once when they finish, plus a `running` placeholder that the trigger lets transition exactly once to a terminal status.
- `po_line_reservations` is guarded by a trigger allowing only the transitions `RESERVED→CONSUMED` and `RESERVED→RELEASED`. No deletes.
- Reprocessing always inserts a new run with `run_no = max + 1`. The invoice's `latest_run_id` pointer moves, and older runs stay viewable and comparable (v1 / v2 diff in the run view).
- The environment reset uses `TRUNCATE`, which bypasses row triggers. That is deliberate, Admin-only, and audited in `environment_resets`.

---

## 8. Database schema (Phase 1 deliverable)

Implemented in `backend/paycare/db/models.py` and Alembic revision `0001`. Conventions: bigint identity PKs, `NUMERIC(18,2)` for money, `NUMERIC(14,3)` for quantities, `timestamptz`, and text enums enforced with CHECK constraints.

```
company ─┐
users    │
vendors ─┼─< vendor_aliases
         ├─< purchase_orders ─< po_lines ─< grn_lines >─ goods_receipts >─ purchase_orders
         │                       │
documents ─< document_pages      ├─< po_line_reservations >─ invoices, invoice_lines, processing_runs
         │                       │
invoices ┼─< invoice_lines ──────┘ (matched_po_line_id)
         ├─< processing_runs ─< processing_steps
         │        ├─< check_results
         │        ├─< extractions ─< field_evidence
         │        └─< line_matches
         ├─< field_corrections
         ├─< review_items ─< review_comments
         ├─< approvals
         └─< jobs
policy_versions · audit_log · environment_resets
view: po_line_position
```

The full column list is in the models module. A rendered table listing is shown at the Phase 1 checkpoint.

---

## 9. Repository layout

```
PayCare/
├─ backend/
│  ├─ paycare/
│  │  ├─ config.py            settings (env)
│  │  ├─ main.py              FastAPI app, lifespan (worker start/stop)
│  │  ├─ db/                  engine, session, models, triggers
│  │  ├─ policy/              Pydantic policy schema + default policy
│  │  ├─ api/                 routers
│  │  ├─ domain/              pure logic: matching, validation, decision, gst …
│  │  ├─ docintel/            (Phase 4)
│  │  └─ workflow/            jobs, worker, reaper, orchestrator (Phase 5)
│  ├─ alembic/               migrations
│  └─ tests/
├─ frontend/                  React + Vite + TS + Tailwind
├─ data/                      seed CSVs, sample PDFs, ground truth, scenarios (Phase 2)
├─ docs/
└─ docker-compose.yml
```

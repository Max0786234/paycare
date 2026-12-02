# PayCare — Database schema (generated)

Generated from the migrated database by `backend/scripts/gen_schema_doc.py` (revision `0004`).
Do not edit by hand. Design rationale lives in `01-ARCHITECTURE.md`.

**29 tables + view `po_line_position`.**

## `approvals`

| column | type | null |
|---|---|---|
| id | bigint |  |
| invoice_id | bigint |  |
| run_id | bigint |  |
| user_id | bigint |  |
| action | varchar(15) |  |
| amount | numeric(18,2) | yes |
| comment | text | yes |
| created_at | timestamptz |  |

- CHECK `ck_approvals_action`: `CHECK (((action)::text = ANY ((ARRAY['approve'::character varying, 'reject'::character varying, 'escalate'::character varying, 'request_info'::character varying])::text[])))`
- FK `approvals_invoice_id_fkey`: `FOREIGN KEY (invoice_id) REFERENCES invoices(id)`
- FK `approvals_run_id_fkey`: `FOREIGN KEY (run_id) REFERENCES processing_runs(id)`
- FK `approvals_user_id_fkey`: `FOREIGN KEY (user_id) REFERENCES users(id)`
- INDEX `ix_approvals_invoice_id`: `btree (invoice_id)`
- TRIGGER `trg_approvals_append_only` on DELETE/UPDATE

## `audit_log`

| column | type | null |
|---|---|---|
| id | bigint |  |
| at | timestamptz |  |
| actor_user_id | bigint | yes |
| actor_label | varchar(60) |  |
| entity_type | varchar(40) |  |
| entity_id | bigint | yes |
| action | varchar(60) |  |
| before | jsonb | yes |
| after | jsonb | yes |
| run_id | bigint | yes |

- FK `audit_log_actor_user_id_fkey`: `FOREIGN KEY (actor_user_id) REFERENCES users(id)`
- INDEX `ix_audit_entity`: `btree (entity_type, entity_id)`
- TRIGGER `trg_audit_log_append_only` on DELETE/UPDATE

## `check_results`

| column | type | null |
|---|---|---|
| id | bigint |  |
| run_id | bigint |  |
| step_id | bigint | yes |
| check_code | varchar(50) |  |
| status | varchar(4) |  |
| severity | varchar(6) |  |
| invoice_line_id | bigint | yes |
| field_path | varchar(80) | yes |
| expected | text | yes |
| actual | text | yes |
| variance | text | yes |
| message | text |  |
| evidence | jsonb | yes |
| created_at | timestamptz |  |

- CHECK `ck_check_results_severity`: `CHECK (((severity)::text = ANY ((ARRAY['info'::character varying, 'review'::character varying, 'block'::character varying])::text[])))`
- CHECK `ck_check_results_status`: `CHECK (((status)::text = ANY ((ARRAY['PASS'::character varying, 'WARN'::character varying, 'FAIL'::character varying, 'SKIP'::character varying])::text[])))`
- FK `check_results_invoice_line_id_fkey`: `FOREIGN KEY (invoice_line_id) REFERENCES invoice_lines(id)`
- FK `check_results_run_id_fkey`: `FOREIGN KEY (run_id) REFERENCES processing_runs(id)`
- FK `check_results_step_id_fkey`: `FOREIGN KEY (step_id) REFERENCES processing_steps(id)`
- INDEX `ix_check_results_check_code`: `btree (check_code)`
- INDEX `ix_check_results_run_id`: `btree (run_id)`
- TRIGGER `trg_check_results_append_only` on DELETE/UPDATE

## `company`

| column | type | null |
|---|---|---|
| id | bigint |  |
| legal_name | varchar(200) |  |
| gstin | varchar(15) |  |
| state_code | varchar(2) |  |
| address | text | yes |
| base_currency | varchar(3) |  |

## `document_pages`

| column | type | null |
|---|---|---|
| id | bigint |  |
| document_id | bigint |  |
| page_no | integer |  |
| has_text_layer | boolean |  |
| width_pt | numeric(8,2) |  |
| height_pt | numeric(8,2) |  |
| image_png | bytea | yes |
| image_dpi | integer | yes |
| text | text | yes |

- FK `document_pages_document_id_fkey`: `FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE`
- UNIQUE `document_pages_document_id_page_no_key`: `UNIQUE (document_id, page_no)`

## `documents`

| column | type | null |
|---|---|---|
| id | bigint |  |
| sha256 | varchar(64) |  |
| filename | varchar(255) |  |
| mime_type | varchar(100) |  |
| size_bytes | integer |  |
| page_count | integer | yes |
| has_text_layer | boolean | yes |
| storage_backend | varchar(10) |  |
| content | bytea | yes |
| storage_key | varchar(500) | yes |
| source | varchar(10) |  |
| uploaded_by_user_id | bigint | yes |
| received_at | timestamptz |  |

- CHECK `ck_documents_source`: `CHECK (((source)::text = ANY ((ARRAY['upload'::character varying, 'sample'::character varying, 'email'::character varying, 'api'::character varying])::text[])))`
- FK `documents_uploaded_by_user_id_fkey`: `FOREIGN KEY (uploaded_by_user_id) REFERENCES users(id)`
- INDEX `ix_documents_sha256`: `btree (sha256)`

## `environment_resets`

| column | type | null |
|---|---|---|
| id | bigint |  |
| at | timestamptz |  |
| actor_label | varchar(60) |  |
| seed_version | varchar(20) |  |
| note | text | yes |

- TRIGGER `trg_environment_resets_append_only` on DELETE/UPDATE

## `extractions`

| column | type | null |
|---|---|---|
| id | bigint |  |
| invoice_id | bigint |  |
| run_id | bigint |  |
| method | varchar(10) |  |
| provider | varchar(60) | yes |
| model_id | varchar(200) | yes |
| prompt_version | varchar(20) |  |
| cache_key | varchar(64) |  |
| from_cache | boolean |  |
| raw_text | text | yes |
| raw_output | jsonb | yes |
| canonical | jsonb | yes |
| latency_ms | integer | yes |
| usage | jsonb | yes |
| created_at | timestamptz |  |

- CHECK `ck_extractions_method`: `CHECK (((method)::text = ANY ((ARRAY['text'::character varying, 'vision'::character varying])::text[])))`
- FK `extractions_invoice_id_fkey`: `FOREIGN KEY (invoice_id) REFERENCES invoices(id)`
- FK `extractions_run_id_fkey`: `FOREIGN KEY (run_id) REFERENCES processing_runs(id)`
- INDEX `ix_extractions_cache_key`: `btree (cache_key)`
- INDEX `ix_extractions_invoice_id`: `btree (invoice_id)`
- INDEX `ix_extractions_run_id`: `btree (run_id)`
- TRIGGER `trg_extractions_append_only` on DELETE/UPDATE

## `field_corrections`

| column | type | null |
|---|---|---|
| id | bigint |  |
| invoice_id | bigint |  |
| based_on_run_id | bigint |  |
| field_path | varchar(80) |  |
| old_value | text | yes |
| new_value | text | yes |
| user_id | bigint |  |
| reason | text | yes |
| created_at | timestamptz |  |

- FK `field_corrections_based_on_run_id_fkey`: `FOREIGN KEY (based_on_run_id) REFERENCES processing_runs(id)`
- FK `field_corrections_invoice_id_fkey`: `FOREIGN KEY (invoice_id) REFERENCES invoices(id)`
- FK `field_corrections_user_id_fkey`: `FOREIGN KEY (user_id) REFERENCES users(id)`
- INDEX `ix_field_corrections_invoice_id`: `btree (invoice_id)`
- TRIGGER `trg_field_corrections_append_only` on DELETE/UPDATE

## `field_evidence`

| column | type | null |
|---|---|---|
| id | bigint |  |
| extraction_id | bigint |  |
| field_path | varchar(80) |  |
| value | text | yes |
| page_no | integer | yes |
| bbox | jsonb | yes |
| source_snippet | text | yes |
| crop_png | bytea | yes |
| primary_read | text | yes |
| secondary_read | text | yes |
| verification_level | varchar(20) |  |
| notes | text | yes |

- CHECK `ck_field_evidence_level`: `CHECK (((verification_level)::text = ANY ((ARRAY['TEXT_LAYER_MATCH'::character varying, 'CROSS_CHECKED'::character varying, 'HUMAN_CONFIRMED'::character varying, 'VISION_ONLY'::character varying, 'CONFLICT'::character varying, 'PAGE_ONLY'::character varying, 'NOT_FOUND'::character varying])::text[])))`
- FK `field_evidence_extraction_id_fkey`: `FOREIGN KEY (extraction_id) REFERENCES extractions(id)`
- UNIQUE `field_evidence_extraction_id_field_path_key`: `UNIQUE (extraction_id, field_path)`
- INDEX `ix_field_evidence_extraction_id`: `btree (extraction_id)`
- TRIGGER `trg_field_evidence_append_only` on DELETE/UPDATE

## `goods_receipts`

| column | type | null |
|---|---|---|
| id | bigint |  |
| grn_number | varchar(30) |  |
| po_id | bigint |  |
| received_date | date |  |
| received_by | varchar(120) | yes |
| notes | text | yes |
| created_at | timestamptz |  |

- FK `goods_receipts_po_id_fkey`: `FOREIGN KEY (po_id) REFERENCES purchase_orders(id)`
- UNIQUE `goods_receipts_grn_number_key`: `UNIQUE (grn_number)`
- INDEX `ix_goods_receipts_po_id`: `btree (po_id)`

## `grn_lines`

| column | type | null |
|---|---|---|
| id | bigint |  |
| grn_id | bigint |  |
| po_line_id | bigint |  |
| qty_received | numeric(14,3) |  |
| qty_rejected | numeric(14,3) |  |

- CHECK `ck_grn_lines_nonneg`: `CHECK (((qty_received >= (0)::numeric) AND (qty_rejected >= (0)::numeric)))`
- CHECK `ck_grn_lines_rejected_le_received`: `CHECK ((qty_rejected <= qty_received))`
- FK `grn_lines_grn_id_fkey`: `FOREIGN KEY (grn_id) REFERENCES goods_receipts(id) ON DELETE CASCADE`
- FK `grn_lines_po_line_id_fkey`: `FOREIGN KEY (po_line_id) REFERENCES po_lines(id)`
- UNIQUE `grn_lines_grn_id_po_line_id_key`: `UNIQUE (grn_id, po_line_id)`
- INDEX `ix_grn_lines_po_line_id`: `btree (po_line_id)`

## `gstin_verifications`

| column | type | null |
|---|---|---|
| id | bigint |  |
| vendor_id | bigint |  |
| gstin | varchar(15) |  |
| result | varchar(12) |  |
| legal_name_seen | varchar(200) | yes |
| note | text | yes |
| source | varchar(20) |  |
| checked_by_user_id | bigint |  |
| checked_at | timestamptz |  |
| corrects_id | bigint | yes |

- CHECK `ck_gstin_verifications_result`: `CHECK (((result)::text = ANY ((ARRAY['ACTIVE'::character varying, 'CANCELLED'::character varying, 'SUSPENDED'::character varying, 'NOT_FOUND'::character varying])::text[])))`
- CHECK `ck_gstin_verifications_source`: `CHECK (((source)::text = 'GST_PORTAL_MANUAL'::text))`
- FK `gstin_verifications_checked_by_user_id_fkey`: `FOREIGN KEY (checked_by_user_id) REFERENCES users(id)`
- FK `gstin_verifications_corrects_id_fkey`: `FOREIGN KEY (corrects_id) REFERENCES gstin_verifications(id)`
- FK `gstin_verifications_vendor_id_fkey`: `FOREIGN KEY (vendor_id) REFERENCES vendors(id)`
- INDEX `ix_gstin_verifications_gstin_checked`: `btree (gstin, checked_at)`
- INDEX `ix_gstin_verifications_vendor_id`: `btree (vendor_id)`
- TRIGGER `trg_gstin_verifications_append_only` on DELETE/UPDATE

## `invoice_lines`

| column | type | null |
|---|---|---|
| id | bigint |  |
| invoice_id | bigint |  |
| run_id | bigint |  |
| line_no | integer |  |
| description | text | yes |
| item_code | varchar(40) | yes |
| hsn_sac | varchar(10) | yes |
| qty | numeric(14,3) | yes |
| uom | varchar(10) | yes |
| unit_price | numeric(18,2) | yes |
| discount | numeric(18,2) | yes |
| taxable_value | numeric(18,2) | yes |
| tax_rate | numeric(5,2) | yes |
| cgst_amount | numeric(18,2) | yes |
| sgst_amount | numeric(18,2) | yes |
| igst_amount | numeric(18,2) | yes |
| line_total | numeric(18,2) | yes |

- FK `invoice_lines_invoice_id_fkey`: `FOREIGN KEY (invoice_id) REFERENCES invoices(id)`
- FK `invoice_lines_run_id_fkey`: `FOREIGN KEY (run_id) REFERENCES processing_runs(id)`
- UNIQUE `invoice_lines_run_id_line_no_key`: `UNIQUE (run_id, line_no)`
- INDEX `ix_invoice_lines_invoice_id`: `btree (invoice_id)`
- INDEX `ix_invoice_lines_run_id`: `btree (run_id)`
- TRIGGER `trg_invoice_lines_append_only` on DELETE/UPDATE

## `invoices`

| column | type | null |
|---|---|---|
| id | bigint |  |
| internal_ref | varchar(20) |  |
| document_id | bigint |  |
| status | varchar(30) |  |
| vendor_id | bigint | yes |
| po_id | bigint | yes |
| vendor_name_raw | varchar(200) | yes |
| vendor_gstin_raw | varchar(20) | yes |
| po_reference_raw | varchar(60) | yes |
| invoice_number | varchar(60) | yes |
| invoice_number_norm | varchar(60) | yes |
| invoice_date | date | yes |
| currency | varchar(3) | yes |
| subtotal | numeric(18,2) | yes |
| tax_total | numeric(18,2) | yes |
| total | numeric(18,2) | yes |
| gst_registration_status | varchar(20) |  |
| latest_run_id | bigint | yes |
| created_at | timestamptz |  |
| updated_at | timestamptz |  |

- CHECK `ck_invoices_gst_reg_status`: `CHECK (((gst_registration_status)::text = ANY ((ARRAY['NOT_VERIFIED'::character varying, 'MANUAL_ACTIVE'::character varying, 'MANUAL_CANCELLED'::character varying, 'MANUAL_SUSPENDED'::character varying, 'MANUAL_NOT_FOUND'::character varying])::text[])))`
- CHECK `ck_invoices_status`: `CHECK (((status)::text = ANY ((ARRAY['RECEIVED'::character varying, 'PROCESSING'::character varying, 'AWAITING_AUTHORISATION'::character varying, 'NEEDS_REVIEW'::character varying, 'BLOCKED'::character varying, 'APPROVED'::character varying, 'REJECTED'::character varying, 'VOIDED'::character varying])::text[])))`
- FK `invoices_document_id_fkey`: `FOREIGN KEY (document_id) REFERENCES documents(id)`
- FK `invoices_po_id_fkey`: `FOREIGN KEY (po_id) REFERENCES purchase_orders(id)`
- FK `invoices_vendor_id_fkey`: `FOREIGN KEY (vendor_id) REFERENCES vendors(id)`
- UNIQUE `invoices_internal_ref_key`: `UNIQUE (internal_ref)`
- INDEX `ix_invoices_status`: `btree (status)`
- INDEX `ix_invoices_vendor_invno`: `btree (vendor_id, invoice_number_norm)`

## `jobs`

| column | type | null |
|---|---|---|
| id | bigint |  |
| kind | varchar(30) |  |
| invoice_id | bigint |  |
| trigger | varchar(20) |  |
| status | varchar(10) |  |
| attempts | integer |  |
| max_attempts | integer |  |
| run_after | timestamptz |  |
| locked_by | varchar(120) | yes |
| locked_at | timestamptz | yes |
| heartbeat_at | timestamptz | yes |
| lease_expires_at | timestamptz | yes |
| current_run_id | bigint | yes |
| last_error | text | yes |
| created_at | timestamptz |  |
| updated_at | timestamptz |  |

- CHECK `ck_jobs_status`: `CHECK (((status)::text = ANY ((ARRAY['queued'::character varying, 'running'::character varying, 'succeeded'::character varying, 'failed'::character varying, 'dead'::character varying])::text[])))`
- FK `jobs_invoice_id_fkey`: `FOREIGN KEY (invoice_id) REFERENCES invoices(id)`
- INDEX `ix_jobs_claim`: `btree (status, run_after)`
- INDEX `uq_jobs_one_active_per_invoice`: `btree (invoice_id) WHERE ((status)::text = ANY ((ARRAY['queued'::character varying, 'running'::character varying])::text[]))` (unique)

## `line_matches`

| column | type | null |
|---|---|---|
| id | bigint |  |
| run_id | bigint |  |
| invoice_line_id | bigint |  |
| po_line_id | bigint | yes |
| method | varchar(15) |  |
| score | numeric(6,2) | yes |
| qty_variance | numeric(14,3) | yes |
| price_variance_pct | numeric(8,3) | yes |
| evidence | jsonb | yes |

- CHECK `ck_line_matches_method`: `CHECK (((method)::text = ANY ((ARRAY['item_code'::character varying, 'fuzzy'::character varying, 'ai_suggested'::character varying, 'manual'::character varying, 'unmatched'::character varying])::text[])))`
- FK `line_matches_invoice_line_id_fkey`: `FOREIGN KEY (invoice_line_id) REFERENCES invoice_lines(id)`
- FK `line_matches_po_line_id_fkey`: `FOREIGN KEY (po_line_id) REFERENCES po_lines(id)`
- FK `line_matches_run_id_fkey`: `FOREIGN KEY (run_id) REFERENCES processing_runs(id)`
- UNIQUE `line_matches_run_id_invoice_line_id_key`: `UNIQUE (run_id, invoice_line_id)`
- INDEX `ix_line_matches_run_id`: `btree (run_id)`
- TRIGGER `trg_line_matches_append_only` on DELETE/UPDATE

## `po_line_reservations`

| column | type | null |
|---|---|---|
| id | bigint |  |
| po_line_id | bigint |  |
| invoice_id | bigint |  |
| invoice_line_id | bigint |  |
| run_id | bigint |  |
| qty | numeric(14,3) |  |
| amount | numeric(18,2) |  |
| state | varchar(10) |  |
| release_reason | varchar(12) | yes |
| created_at | timestamptz |  |
| closed_at | timestamptz | yes |
| closed_by_user_id | bigint | yes |

- CHECK `ck_reservations_qty_positive`: `CHECK ((qty > (0)::numeric))`
- CHECK `ck_reservations_reason_iff_released`: `CHECK ((((state)::text = 'RELEASED'::text) = (release_reason IS NOT NULL)))`
- CHECK `ck_reservations_release_reason`: `CHECK (((release_reason IS NULL) OR ((release_reason)::text = ANY ((ARRAY['superseded'::character varying, 'rejected'::character varying, 'blocked'::character varying, 'voided'::character varying])::text[]))))`
- CHECK `ck_reservations_state`: `CHECK (((state)::text = ANY ((ARRAY['RESERVED'::character varying, 'CONSUMED'::character varying, 'RELEASED'::character varying])::text[])))`
- FK `po_line_reservations_closed_by_user_id_fkey`: `FOREIGN KEY (closed_by_user_id) REFERENCES users(id)`
- FK `po_line_reservations_invoice_id_fkey`: `FOREIGN KEY (invoice_id) REFERENCES invoices(id)`
- FK `po_line_reservations_invoice_line_id_fkey`: `FOREIGN KEY (invoice_line_id) REFERENCES invoice_lines(id)`
- FK `po_line_reservations_po_line_id_fkey`: `FOREIGN KEY (po_line_id) REFERENCES po_lines(id)`
- FK `po_line_reservations_run_id_fkey`: `FOREIGN KEY (run_id) REFERENCES processing_runs(id)`
- INDEX `ix_reservations_invoice_state`: `btree (invoice_id, state)`
- INDEX `ix_reservations_line_state`: `btree (po_line_id, state)`
- TRIGGER `trg_po_line_reservations_guard` on DELETE/UPDATE

## `po_lines`

| column | type | null |
|---|---|---|
| id | bigint |  |
| po_id | bigint |  |
| line_no | integer |  |
| item_code | varchar(40) | yes |
| description | text |  |
| hsn_sac | varchar(10) | yes |
| uom | varchar(10) |  |
| qty_ordered | numeric(14,3) |  |
| unit_price | numeric(18,2) |  |
| tax_rate | numeric(5,2) |  |
| requires_grn | boolean | yes |

- CHECK `ck_po_lines_price_nonneg`: `CHECK ((unit_price >= (0)::numeric))`
- CHECK `ck_po_lines_qty_positive`: `CHECK ((qty_ordered > (0)::numeric))`
- FK `po_lines_po_id_fkey`: `FOREIGN KEY (po_id) REFERENCES purchase_orders(id) ON DELETE CASCADE`
- UNIQUE `po_lines_po_id_line_no_key`: `UNIQUE (po_id, line_no)`
- INDEX `ix_po_lines_item_code`: `btree (item_code)`

## `policy_versions`

| column | type | null |
|---|---|---|
| id | bigint |  |
| version | integer |  |
| config | jsonb |  |
| is_active | boolean |  |
| note | text | yes |
| created_by_user_id | bigint | yes |
| created_at | timestamptz |  |

- FK `policy_versions_created_by_user_id_fkey`: `FOREIGN KEY (created_by_user_id) REFERENCES users(id)`
- UNIQUE `policy_versions_version_key`: `UNIQUE (version)`
- INDEX `uq_policy_single_active`: `btree (is_active) WHERE is_active` (unique)
- TRIGGER `trg_policy_versions_guard` on DELETE/UPDATE

## `processing_runs`

| column | type | null |
|---|---|---|
| id | bigint |  |
| invoice_id | bigint |  |
| run_no | integer |  |
| trigger | varchar(20) |  |
| job_id | bigint | yes |
| policy_version_id | bigint |  |
| status | varchar(12) |  |
| outcome | varchar(30) | yes |
| reasons | jsonb | yes |
| recommended_action | text | yes |
| routed_to_role | varchar(30) | yes |
| invoice_snapshot | jsonb | yes |
| error | text | yes |
| started_at | timestamptz | yes |
| finished_at | timestamptz | yes |
| created_at | timestamptz |  |

- CHECK `ck_runs_completed_has_outcome`: `CHECK ((((status)::text <> 'completed'::text) OR (outcome IS NOT NULL)))`
- CHECK `ck_runs_outcome`: `CHECK (((outcome IS NULL) OR ((outcome)::text = ANY ((ARRAY['APPROVED_FOR_AUTHORISATION'::character varying, 'REVIEW_REQUIRED'::character varying, 'BLOCKED'::character varying])::text[]))))`
- CHECK `ck_runs_status`: `CHECK (((status)::text = ANY ((ARRAY['queued'::character varying, 'running'::character varying, 'completed'::character varying, 'failed'::character varying, 'interrupted'::character varying])::text[])))`
- CHECK `ck_runs_trigger`: `CHECK (((trigger)::text = ANY ((ARRAY['upload'::character varying, 'retry'::character varying, 'reprocess'::character varying, 'correction'::character varying, 'policy_change'::character varying])::text[])))`
- FK `processing_runs_invoice_id_fkey`: `FOREIGN KEY (invoice_id) REFERENCES invoices(id)`
- FK `processing_runs_job_id_fkey`: `FOREIGN KEY (job_id) REFERENCES jobs(id)`
- FK `processing_runs_policy_version_id_fkey`: `FOREIGN KEY (policy_version_id) REFERENCES policy_versions(id)`
- UNIQUE `processing_runs_invoice_id_run_no_key`: `UNIQUE (invoice_id, run_no)`
- INDEX `ix_processing_runs_invoice_id`: `btree (invoice_id)`
- TRIGGER `trg_processing_runs_guard` on DELETE/UPDATE

## `processing_steps`

| column | type | null |
|---|---|---|
| id | bigint |  |
| run_id | bigint |  |
| seq | integer |  |
| stage_key | varchar(40) |  |
| status | varchar(12) |  |
| input_summary | jsonb | yes |
| output | jsonb | yes |
| evidence | jsonb | yes |
| warnings | jsonb | yes |
| error | text | yes |
| started_at | timestamptz |  |
| finished_at | timestamptz | yes |

- CHECK `ck_steps_status`: `CHECK (((status)::text = ANY ((ARRAY['running'::character varying, 'ok'::character varying, 'warn'::character varying, 'fail'::character varying, 'skipped'::character varying, 'interrupted'::character varying])::text[])))`
- FK `processing_steps_run_id_fkey`: `FOREIGN KEY (run_id) REFERENCES processing_runs(id)`
- UNIQUE `processing_steps_run_id_seq_key`: `UNIQUE (run_id, seq)`
- INDEX `ix_processing_steps_run_id`: `btree (run_id)`
- TRIGGER `trg_processing_steps_guard` on DELETE/UPDATE

## `purchase_orders`

| column | type | null |
|---|---|---|
| id | bigint |  |
| po_number | varchar(30) |  |
| vendor_id | bigint |  |
| po_date | date |  |
| currency | varchar(3) |  |
| status | varchar(10) |  |
| requires_grn | boolean |  |
| subtotal | numeric(18,2) |  |
| tax_total | numeric(18,2) |  |
| total | numeric(18,2) |  |
| notes | text | yes |
| created_at | timestamptz |  |

- CHECK `ck_po_status`: `CHECK (((status)::text = ANY ((ARRAY['open'::character varying, 'closed'::character varying, 'cancelled'::character varying])::text[])))`
- FK `purchase_orders_vendor_id_fkey`: `FOREIGN KEY (vendor_id) REFERENCES vendors(id)`
- UNIQUE `purchase_orders_po_number_key`: `UNIQUE (po_number)`
- INDEX `ix_purchase_orders_vendor_id`: `btree (vendor_id)`

## `review_comments`

| column | type | null |
|---|---|---|
| id | bigint |  |
| review_item_id | bigint |  |
| user_id | bigint |  |
| body | text |  |
| created_at | timestamptz |  |

- FK `review_comments_review_item_id_fkey`: `FOREIGN KEY (review_item_id) REFERENCES review_items(id)`
- FK `review_comments_user_id_fkey`: `FOREIGN KEY (user_id) REFERENCES users(id)`
- INDEX `ix_review_comments_review_item_id`: `btree (review_item_id)`
- TRIGGER `trg_review_comments_append_only` on DELETE/UPDATE

## `review_items`

| column | type | null |
|---|---|---|
| id | bigint |  |
| invoice_id | bigint |  |
| run_id | bigint |  |
| kind | varchar(15) |  |
| category | varchar(50) |  |
| priority | varchar(10) |  |
| assigned_role | varchar(30) | yes |
| assigned_user_id | bigint | yes |
| status | varchar(15) |  |
| resolution_note | text | yes |
| created_at | timestamptz |  |
| updated_at | timestamptz |  |
| resolved_at | timestamptz | yes |

- CHECK `ck_review_items_kind`: `CHECK (((kind)::text = ANY ((ARRAY['authorisation'::character varying, 'exception'::character varying])::text[])))`
- CHECK `ck_review_items_priority`: `CHECK (((priority)::text = ANY ((ARRAY['low'::character varying, 'medium'::character varying, 'high'::character varying, 'critical'::character varying])::text[])))`
- CHECK `ck_review_items_status`: `CHECK (((status)::text = ANY ((ARRAY['open'::character varying, 'info_requested'::character varying, 'resolved'::character varying, 'waived'::character varying, 'superseded'::character varying])::text[])))`
- FK `review_items_assigned_user_id_fkey`: `FOREIGN KEY (assigned_user_id) REFERENCES users(id)`
- FK `review_items_invoice_id_fkey`: `FOREIGN KEY (invoice_id) REFERENCES invoices(id)`
- FK `review_items_run_id_fkey`: `FOREIGN KEY (run_id) REFERENCES processing_runs(id)`
- INDEX `ix_review_items_invoice_id`: `btree (invoice_id)`
- INDEX `ix_review_items_open`: `btree (status, assigned_role)`

## `uom_conversions`

| column | type | null |
|---|---|---|
| id | bigint |  |
| item_code | varchar(40) | yes |
| from_uom | varchar(10) |  |
| to_uom | varchar(10) |  |
| factor | numeric(14,6) |  |
| note | text | yes |
| created_at | timestamptz |  |

- CHECK `ck_uom_conversions_distinct_units`: `CHECK (((from_uom)::text <> (to_uom)::text))`
- CHECK `ck_uom_conversions_factor_positive`: `CHECK ((factor > (0)::numeric))`
- INDEX `uq_uom_conversions_rule`: `btree (COALESCE(item_code, ''::character varying), from_uom, to_uom)` (unique)

## `users`

| column | type | null |
|---|---|---|
| id | bigint |  |
| name | varchar(120) |  |
| email | varchar(200) |  |
| role | varchar(30) |  |
| approval_limit | numeric(18,2) | yes |
| active | boolean |  |
| created_at | timestamptz |  |

- CHECK `ck_users_role`: `CHECK (((role)::text = ANY ((ARRAY['ap_executive'::character varying, 'procurement'::character varying, 'finance_manager'::character varying, 'admin'::character varying])::text[])))`
- UNIQUE `users_email_key`: `UNIQUE (email)`

## `vendor_aliases`

| column | type | null |
|---|---|---|
| id | bigint |  |
| vendor_id | bigint |  |
| alias | varchar(200) |  |
| normalized_alias | varchar(200) |  |

- FK `vendor_aliases_vendor_id_fkey`: `FOREIGN KEY (vendor_id) REFERENCES vendors(id) ON DELETE CASCADE`
- UNIQUE `vendor_aliases_vendor_id_normalized_alias_key`: `UNIQUE (vendor_id, normalized_alias)`
- INDEX `ix_vendor_aliases_normalized_alias`: `btree (normalized_alias)`

## `vendors`

| column | type | null |
|---|---|---|
| id | bigint |  |
| vendor_code | varchar(20) |  |
| legal_name | varchar(200) |  |
| normalized_name | varchar(200) |  |
| gstin | varchar(15) | yes |
| state_code | varchar(2) | yes |
| address | text | yes |
| email | varchar(200) | yes |
| status | varchar(10) |  |
| payment_terms_days | integer |  |
| currency | varchar(3) |  |
| created_at | timestamptz |  |

- CHECK `ck_vendors_status`: `CHECK (((status)::text = ANY ((ARRAY['active'::character varying, 'inactive'::character varying, 'blocked'::character varying])::text[])))`
- UNIQUE `vendors_gstin_key`: `UNIQUE (gstin)`
- UNIQUE `vendors_vendor_code_key`: `UNIQUE (vendor_code)`
- INDEX `ix_vendors_normalized_name`: `btree (normalized_name)`

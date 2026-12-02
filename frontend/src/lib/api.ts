// Typed client for the PayCare API. Every request carries the demo role; the server enforces it.

export type Outcome = 'APPROVED_FOR_AUTHORISATION' | 'REVIEW_REQUIRED' | 'BLOCKED'
export type InvoiceStatus =
  | 'RECEIVED' | 'PROCESSING' | 'AWAITING_AUTHORISATION' | 'NEEDS_REVIEW' | 'BLOCKED' | 'APPROVED' | 'REJECTED' | 'VOIDED'
export type StepStatus = 'pending' | 'running' | 'ok' | 'warn' | 'fail' | 'skipped' | 'interrupted'

export type InvoiceRow = {
  id: number
  internal_ref: string
  status: InvoiceStatus
  filename: string | null
  source: string | null
  scanned: boolean | null
  vendor_name: string | null
  vendor_code: string | null
  invoice_number: string | null
  invoice_date: string | null
  total: string | null
  currency: string | null
  received_at: string | null
  latest_run_id: number | null
  outcome: Outcome | null
  run_status: string | null
  routed_to: string | null
  headline: string | null
  primary_reason: string | null
}

export type Check = {
  id?: number
  code: string
  status: 'PASS' | 'WARN' | 'FAIL' | 'SKIP'
  severity: 'info' | 'review' | 'block'
  message: string
  expected?: string | null
  actual?: string | null
  variance?: string | null
  field_path?: string | null
  evidence?: Record<string, unknown> | null
}

export type Step = {
  id?: number
  seq: number
  stage_key: string
  label: string
  status: StepStatus
  input_summary?: Record<string, unknown> | null
  output?: Record<string, any> | null
  warnings?: string[] | null
  error?: string | null
  started_at?: string | null
  finished_at?: string | null
  duration_ms?: number | null
  checks: Check[]
}

export type RunSummary = {
  id: number
  run_no: number
  trigger: string
  status: string
  outcome: Outcome | null
  reasons: string[]
  recommended_action: string | null
  routed_to_role: string | null
  headline: string | null
  notes: string[]
  error: string | null
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  policy_version: number | null
  vendor_code: string | null
  po_number: string | null
  po_match: string | null
}

export type Evidence = {
  id: number
  field_path: string
  value: string | null
  level: string
  page_no: number | null
  bbox: number[] | null
  primary_read: string | null
  secondary_read: string | null
  notes: string | null
  has_crop: boolean
}

export type RunLine = {
  line_no: number
  description: string | null
  item_code: string | null
  qty: string | null
  uom: string | null
  unit_price: string | null
  taxable_value: string | null
  tax_rate: string | null
  line_total: string | null
  match: null | {
    method: string
    score: string | null
    po_line_no: number | null
    po_description: string | null
    po_unit_price: string | null
    po_qty: string | null
    price_variance_pct: string | null
    qty_variance?: string | null
    po_uom?: string | null
    compared_qty?: string | null
  }
  current_position: null | Record<string, string | boolean>
}

export type RunDetail = {
  run: RunSummary
  steps: Step[]
  evidence: Evidence[]
  lines: RunLine[]
  canonical: Record<string, any> | null
  extraction: null | { method: string; model: string; provider: string; from_cache: boolean; prompt_version: string; latency_ms: number }
}

export type Actions = {
  approve: boolean
  approve_requires_justification: boolean
  approve_blocked_reason: string | null
  approval_limit: string | null
  reject: boolean
  escalate: boolean
  request_info: boolean
  correct: boolean
  reprocess: boolean
}

export type GstHistoryItem = {
  id: number
  gstin: string
  result: 'ACTIVE' | 'CANCELLED' | 'SUSPENDED' | 'NOT_FOUND'
  legal_name_seen: string | null
  note: string | null
  checked_by: { name: string; role: string }
  checked_at: string
  corrects_id: number | null
  source: string
}

export type GstSummary = {
  vendor_id: number
  gstin: string | null
  legal_name: string
  latest: GstHistoryItem | null
  age_days: number | null
  max_age_days: number
  expired: boolean
  request_open: boolean
  portal_url: string
  history_count: number
  can_record?: boolean
  can_request?: boolean
}

export type ReviewComment = { id: number; user: { id: number; name: string; role: string }; body: string; at: string }

export type InvoiceDetail = {
  invoice: InvoiceRow & {
    subtotal: string | null
    tax_total: string | null
    gst_registration_status: string
    gst_registration_note: string
    po_number: string | null
    po_reference_raw: string | null
  }
  document: { filename: string; pages: number | null; has_text_layer: boolean | null; source: string; sha256: string; size_bytes: number }
  runs: RunSummary[]
  latest_run_id: number | null
  job: null | { id: number; status: string; attempts: number; trigger: string; last_error: string | null }
  review_items: { id: number; kind: string; category: string; priority: string; assigned_role: string | null; status: string; run_id: number; created_at: string; resolution_note: string | null; comments: ReviewComment[] }[]
  approvals: { action: string; user: { id: number; name: string; role: string }; comment: string | null; amount: string | null; run_id: number; at: string }[]
  reservations: { id: number; po_number: string; po_line_no: number; description: string; qty: string; amount: string; state: string; release_reason: string | null; run_id: number; created_at: string; closed_at: string | null }[]
  actions: Actions
  gst: GstSummary | null
}

export type LiveState = {
  invoice_id: number
  status: InvoiceStatus
  job: null | { status: string; attempts: number }
  run: RunSummary | null
  steps: Step[]
  missing?: boolean
}

export type Meta = {
  stages: { key: string; label: string }[]
  roles: string[]
  checks: { code: string; stage: string; description: string; default: string; floor: string }[]
  gst_registration_note: string
  capabilities: { llm_configured: boolean; llm_provider: string; text_model: string | null; vision_model: string | null; ocr_available: boolean }
}

export type Dashboard = {
  kpis: {
    invoices_total: number
    processed: number
    awaiting_authorisation: number
    needs_review: number
    blocked: number
    approved: number
    rejected: number
    in_progress: number
    value_awaiting_authorisation: string
    value_under_review: string
    touchless_rate: number | null
    touchless_count: number
    median_processing_seconds: number | null
    runs_total: number
  }
  status_counts: Record<string, number>
  top_issues: { code: string; description: string; count: number }[]
  issues_by_vendor: { vendor: string; count: number }[]
  recent_runs: { run_id: number; invoice_id: number; internal_ref: string; run_no: number; trigger: string; status: string; outcome: Outcome | null; finished_at: string | null; vendor: string | null; total: string | null }[]
  priority_actions: { invoice_id: number; internal_ref: string; category: string; priority: string; assigned_role: string | null; status: string; total: string | null }[]
}

export type QueueItem = InvoiceRow & {
  review_item: null | { id: number; category: string; priority: string; assigned_role: string | null; status: string }
  issue_codes: string[]
  age_hours: number | null
  reservation_age_hours: number | null
  assigned_to_me: boolean
  gst_verification_requested: boolean
  comment_count: number
  gst_registration_status: string
}

export type Scenario = {
  key: string
  title: string
  story: string
  steps: { action: string; invoice?: string; role?: string; comment?: string; changes?: Record<string, unknown>; note?: string; expect_outcome?: string }[]
}
export type ScenarioManifest = {
  seed_version: string
  invoices: Record<string, { file: string; title: string; scanned: boolean; expected_outcome: Outcome; expected_flags: string[] }>
  scenarios: Scenario[]
}

export type PolicyView = {
  version: number | null
  is_active?: boolean
  note?: string | null
  created_at?: string
  created_by?: { name: string; role: string } | null
  source?: string
  config: PolicyConfig
}
export type PolicyConfig = {
  price_tolerance: { pct: string; abs: string | null }
  qty_tolerance: { pct: string; abs: string | null }
  header_total_tolerance_abs: string
  grn_required: 'always' | 'never' | 'per_po_flag'
  duplicate: { fuzzy_window_days: number; amount_match_pct: string }
  vendor_fuzzy_threshold: number
  approval_limits: Record<string, string | null>
  severity_overrides: Record<string, string>
}

export type AuditEntry = { id: number; at: string; actor: string; entity_type: string; entity_id: number | null; action: string; before: any; after: any; run_id: number | null }

// ---------------------------------------------------------------------------
const ROLE_KEY = 'paycare.role'
export function currentRole(): string {
  try {
    return localStorage.getItem(ROLE_KEY) ?? 'ap_executive'
  } catch {
    return 'ap_executive'
  }
}
export function storeRole(role: string) {
  try {
    localStorage.setItem(ROLE_KEY, role)
  } catch {
    /* storage unavailable: role stays in memory */
  }
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(method: string, path: string, body?: unknown, isForm = false): Promise<T> {
  const headers: Record<string, string> = { 'X-Demo-Role': currentRole() }
  if (body !== undefined && !isForm) headers['Content-Type'] = 'application/json'
  const res = await fetch(path, {
    method,
    headers,
    body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
  })
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const j = await res.json()
      detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail ?? j)
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(res.status, detail)
  }
  return res.json() as Promise<T>
}

/** Downloads the approved-invoices CSV (needs the role header, so it cannot be a plain link). */
export async function downloadApprovedCsv(): Promise<number> {
  const res = await fetch('/api/exports/approved-invoices.csv', { headers: { 'X-Demo-Role': currentRole() } })
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try { detail = (await res.json()).detail ?? detail } catch { /* non-JSON error */ }
    throw new ApiError(res.status, detail)
  }
  const name = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') ?? '')?.[1] ?? 'paycare-approved.csv'
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
  return Number(res.headers.get('X-Row-Count') ?? 0)
}

const get = <T,>(p: string) => request<T>('GET', p)
const post = <T,>(p: string, b?: unknown) => request<T>('POST', p, b ?? {})

export const api = {
  health: () => get<{ status: string; database: boolean; schema_revision: string | null }>('/api/health'),
  meta: () => get<Meta>('/api/meta'),
  dashboard: () => get<Dashboard>('/api/dashboard'),
  invoices: (params: { status?: string; q?: string } = {}) => {
    const qs = new URLSearchParams()
    if (params.status) qs.set('status', params.status)
    if (params.q) qs.set('q', params.q)
    return get<{ total: number; items: InvoiceRow[] }>(`/api/invoices?${qs}`)
  },
  invoice: (id: number) => get<InvoiceDetail>(`/api/invoices/${id}`),
  run: (id: number) => get<RunDetail>(`/api/runs/${id}`),
  upload: (files: File[]) => {
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    return request<{ accepted: { invoice_id: number; internal_ref: string; filename: string }[]; rejected: { filename: string; error: string }[] }>(
      'POST', '/api/invoices', fd, true)
  },
  approve: (id: number, comment: string) => post<InvoiceDetail>(`/api/invoices/${id}/approve`, { comment }),
  reject: (id: number, comment: string) => post<InvoiceDetail>(`/api/invoices/${id}/reject`, { comment }),
  escalate: (id: number, comment: string) => post<InvoiceDetail>(`/api/invoices/${id}/escalate`, { comment }),
  requestInfo: (id: number, comment: string) => post<InvoiceDetail>(`/api/invoices/${id}/request-info`, { comment }),
  reprocess: (id: number) => post<InvoiceDetail>(`/api/invoices/${id}/reprocess`),
  correct: (id: number, corrections: { field_path: string; new_value: string | null; reason?: string }[], confirm: string[]) =>
    post<InvoiceDetail>(`/api/invoices/${id}/corrections`, { corrections, confirm }),
  queue: (tab: string) => get<{ tab: string; counts: Record<string, number>; items: QueueItem[] }>(`/api/review-queue?tab=${tab}`),
  vendors: () => get<any[]>('/api/procurement/vendors'),
  purchaseOrders: (q?: string) => get<any[]>(`/api/procurement/purchase-orders${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  purchaseOrder: (n: string) => get<any>(`/api/procurement/purchase-orders/${encodeURIComponent(n)}`),
  goodsReceipts: () => get<any[]>('/api/procurement/goods-receipts'),
  activePolicy: () => get<PolicyView>('/api/policy/active'),
  policyVersions: () => get<PolicyView[]>('/api/policy/versions'),
  createPolicy: (changes: Record<string, unknown>, note: string) => post<PolicyView>('/api/policy/versions', { changes, note }),
  activatePolicy: (v: number) => post<PolicyView>(`/api/policy/versions/${v}/activate`),
  audit: (params: { entity_type?: string; entity_id?: number; action?: string } = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => v !== undefined && v !== '' && qs.set(k, String(v)))
    return get<{ total: number; items: AuditEntry[] }>(`/api/audit?${qs}`)
  },
  scenarios: () => get<ScenarioManifest>('/api/demo/scenarios'),
  submitSample: (id: string) => post<{ invoice_id: number; internal_ref: string }>(`/api/demo/samples/${id}/submit`),
  reset: () => post<Record<string, unknown>>('/api/admin/reset', { confirm: 'RESET' }),
  me: () => get<{ id: number; name: string; role: string; approval_limit: string | null }>('/api/me'),
  gstHistory: (vendorId: number) => get<{ summary: GstSummary; history: GstHistoryItem[] }>(`/api/vendors/${vendorId}/gst-verifications`),
  recordGst: (vendorId: number, body: { result: string; legal_name_seen?: string; note?: string; corrects_id?: number | null }) =>
    post<{ summary: GstSummary; history: GstHistoryItem[] }>(`/api/vendors/${vendorId}/gst-verifications`, body),
  addReviewComment: (itemId: number, body: string) => post<InvoiceDetail>(`/api/review-items/${itemId}/comments`, { body }),
  requestGst: (invoiceId: number, note: string) =>
    post<{ review_item_id: number }>(`/api/invoices/${invoiceId}/gst-verification-request`, { note }),
}

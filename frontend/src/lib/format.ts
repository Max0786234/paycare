const inrFmt = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 2 })
const inrShort = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 })

export function inr(v: string | number | null | undefined, short = false): string {
  if (v === null || v === undefined || v === '') return '—'
  const n = typeof v === 'number' ? v : Number(v)
  if (Number.isNaN(n)) return String(v)
  return (short ? inrShort : inrFmt).format(n)
}

export function qty(v: string | null | undefined): string {
  if (v === null || v === undefined) return '—'
  const n = Number(v)
  return Number.isInteger(n) ? String(n) : String(n)
}

export function dateShort(v: string | null | undefined): string {
  if (!v) return '—'
  const d = new Date(v)
  return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })
}

export function dateTime(v: string | null | undefined): string {
  if (!v) return '—'
  const d = new Date(v)
  return d.toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

export function ms(v: number | null | undefined): string {
  if (v === null || v === undefined) return ''
  if (v < 1000) return `${v} ms`
  return `${(v / 1000).toFixed(1)} s`
}

export function ago(v: string | null | undefined): string {
  if (!v) return '—'
  const s = (Date.now() - new Date(v).getTime()) / 1000
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return `${Math.floor(s / 86400)} d ago`
}

export function roleLabel(r: string | null | undefined): string {
  if (!r) return '—'
  return (
    { ap_executive: 'AP Executive', procurement: 'Procurement', finance_manager: 'Finance Manager', admin: 'Administrator' }[r] ??
    r.replace(/_/g, ' ')
  )
}

export function humanize(code: string): string {
  return code
    .toLowerCase()
    .replace(/_/g, ' ')
    .replace(/^./, (c) => c.toUpperCase())
}

const CODE_LABELS: Record<string, string> = {
  CRITICAL_FIELD_MISSING: 'Critical field missing',
  CRITICAL_FIELD_UNVERIFIED: 'Unverified field',
  FIELD_FORMAT_INVALID: 'Invalid field format',
  INTERNALLY_CONSISTENT: 'Arithmetic error',
  GSTIN_FORMAT: 'GSTIN format',
  GSTIN_CHECKSUM: 'GSTIN checksum',
  GSTIN_MATCHES_VENDOR_MASTER: 'GSTIN ≠ vendor master',
  VENDOR_UNKNOWN: 'Unknown vendor',
  VENDOR_FUZZY_MATCH: 'Vendor fuzzy match',
  VENDOR_INACTIVE: 'Inactive vendor',
  VENDOR_BLOCKED: 'Blocked vendor',
  PO_NOT_FOUND: 'PO not found',
  PO_INFERRED: 'PO inferred',
  PO_AMBIGUOUS: 'PO ambiguous',
  PO_VENDOR_MISMATCH: 'PO of another vendor',
  PO_CLOSED: 'PO closed',
  CURRENCY_MISMATCH: 'Currency mismatch',
  LINE_UNMATCHED: 'Line not on PO',
  LINE_MATCH_AMBIGUOUS: 'Ambiguous line match',
  LINE_MATCH_AI_SUGGESTED: 'AI-suggested line match',
  PRICE_WITHIN_TOLERANCE: 'Price within tolerance',
  PRICE_OVER_TOLERANCE: 'Price over tolerance',
  QTY_EXCEEDS_ORDERED: 'Qty exceeds ordered',
  QTY_EXCEEDS_AVAILABLE: 'Qty exceeds received',
  UOM_MISMATCH: 'Unit mismatch',
  GRN_MISSING: 'No goods receipt',
  GST_TYPE_BY_STATE: 'Wrong GST type',
  GST_AMOUNTS: 'GST amount error',
  TOTAL_MISMATCH: 'Total mismatch',
  DUPLICATE_EXACT_FILE: 'Duplicate file',
  DUPLICATE_INVOICE_NUMBER: 'Duplicate invoice',
  DUPLICATE_SUSPECTED: 'Suspected duplicate',
  INVOICE_DATE_SUSPICIOUS: 'Suspicious date',
  CREDIT_NOTE: 'Credit note',
  PROCESSING_ERROR: 'Processing error',
  DOCUMENT_UNREADABLE: 'Unreadable document',
  AUTHORISATION: 'Authorisation',
}

export function codeLabel(code: string): string {
  return CODE_LABELS[code] ?? humanize(code)
}

export function fieldLabel(path: string): string {
  const m = path.match(/^lines\[(\d+)\]\.(.+)$/)
  const names: Record<string, string> = {
    invoice_number: 'Invoice number', invoice_date: 'Invoice date', vendor_gstin: 'Vendor GSTIN', total: 'Total',
    po_reference: 'PO reference', qty: 'Quantity', unit_price: 'Unit price', amount: 'Amount',
  }
  if (m) return `Line ${Number(m[1]) + 1} · ${names[m[2]] ?? m[2]}`
  return names[path] ?? humanize(path)
}

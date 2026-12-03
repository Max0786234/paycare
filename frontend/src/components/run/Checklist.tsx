import { AlertTriangle, Ban, CheckCircle2, CircleDashed, Info, ListChecks } from 'lucide-react'
import type { Check, InvoiceDetail, RunDetail } from '../../lib/api'
import { codeLabel, inr, roleLabel } from '../../lib/format'
import { cx } from '../ui'

export type ChecklistState = 'ok' | 'note' | 'warn' | 'bad' | 'na'
export type ChecklistItem = { key: string; area: string; state: ChecklistState; summary: string; tab: 'steps' | 'evidence' | 'lines' | 'history'; owner: string }

const VERIFIED = new Set(['TEXT_LAYER_MATCH', 'CROSS_CHECKED', 'HUMAN_CONFIRMED'])
const PASS_CODE: Record<string, string> = { vendor: 'VENDOR_UNKNOWN', po: 'PO_NOT_FOUND', lines: 'LINE_UNMATCHED', receipt: 'QTY_EXCEEDS_AVAILABLE' }

function stateOf(checks: Check[]): ChecklistState {
  const issues = checks.filter((c) => c.status === 'FAIL' || c.status === 'WARN')
  if (issues.some((c) => c.severity === 'block')) return 'bad'
  if (issues.some((c) => c.severity === 'review')) return 'warn'
  if (issues.length) return 'note'
  return 'ok'
}

function firstIssue(checks: Check[]): Check | undefined {
  const rank = { block: 0, review: 1, info: 2 } as const
  return checks.filter((c) => c.status === 'FAIL' || c.status === 'WARN').sort((a, b) => rank[a.severity] - rank[b.severity])[0]
}

/** Derives a reviewer checklist from the run's own check results (no extra rules are invented here). */
export function buildChecklist(run: RunDetail, d: InvoiceDetail): ChecklistItem[] {
  const step = (k: string) => run.steps.find((s) => s.stage_key === k)
  const checks = (k: string) => step(k)?.checks ?? []
  const items: ChecklistItem[] = []
  const add = (key: string, area: string, tab: ChecklistItem['tab'], owner: string, okText: string) => {
    const s = step(key)
    if (!s || s.status === 'skipped') { items.push({ key, area, state: 'na', summary: 'Not run (an earlier stage stopped processing).', tab, owner }); return }
    const cs = checks(key)
    const issue = firstIssue(cs)
    // When everything passed, prefer the rule's own PASS message (e.g. "Identified … by GSTIN.")
    const pass = cs.find((c) => c.status === 'PASS' && c.code === PASS_CODE[key])
    items.push({ key, area, state: stateOf(cs), summary: issue ? `${codeLabel(issue.code)}: ${issue.message}` : (pass?.message ?? okText), tab, owner })
  }

  const ev = run.evidence.filter((e) => e.level !== 'NOT_FOUND')
  const verified = ev.filter((e) => VERIFIED.has(e.level)).length
  add('evidence', 'Values read correctly', 'evidence', 'AP Executive',
    `${verified}/${ev.length} critical values located on the page (${[...new Set(ev.map((e) => e.level))].join(', ') || 'n/a'}).`)
  add('vendor', 'Vendor', 'steps', 'Procurement', step('vendor')?.output?.summary ?? 'Vendor identified.')
  if (d.gst && d.gst.gstin) {
    // Expired checks are already stored as NOT_VERIFIED by the rules (vendor.gst_registration)
    const st = d.invoice.gst_registration_status
    items.push({
      key: 'gst', area: 'GST registration', tab: 'steps', owner: 'Procurement',
      state: st === 'MANUAL_ACTIVE' ? 'ok' : st && st.startsWith('MANUAL_') ? 'warn' : 'note',
      summary: st === 'MANUAL_ACTIVE' ? 'Active on the GST portal (manual check recorded).'
        : st && st.startsWith('MANUAL_') ? `GST portal check recorded: ${st.replace('MANUAL_', '').toLowerCase().replace('_', ' ')}.`
          : 'Not verified on the GST portal yet. Format and checksum checks passed; ask Procurement to verify if needed.',
    })
  }
  add('po', 'Purchase order', 'steps', 'Procurement', step('po')?.output?.summary ?? 'PO matched.')
  add('lines', 'Lines and prices', 'lines', 'Procurement', step('lines')?.output?.summary ?? 'Lines matched.')
  add('receipt', 'Goods received', 'lines', 'Procurement',
    step('receipt')?.output?.mode === 'two_way' ? 'Two-way match: no goods receipt required for these lines.' : 'Billed quantities are covered by received, not-yet-invoiced goods.')
  add('tax_duplicates', 'Tax, totals and duplicates', 'steps', 'AP Executive', 'GST type and amounts, total and duplicate checks passed.')

  const total = d.invoice.total ? Number(d.invoice.total) : null
  const limit = d.actions.approval_limit ? Number(d.actions.approval_limit) : null
  items.push({
    key: 'authority', area: 'Your approval authority', tab: 'history', owner: 'You',
    state: limit === null ? 'na' : total !== null && total <= limit ? 'ok' : 'note',
    summary: limit === null ? 'Your role has no approval authority (view only for payment).'
      : total === null ? 'Invoice total unknown.'
        : total <= limit ? `${inr(total)} is within your limit of ${inr(limit)}.`
          : `${inr(total)} exceeds your limit of ${inr(limit)}; routed to ${roleLabel(run.run.routed_to_role)}.`,
  })
  return items
}

export const ROLE_GUIDANCE: Record<string, string> = {
  ap_executive: 'Work through each row. Fix reading problems in “Extracted data & evidence” (confirm or correct, then Save & reprocess). Ask Procurement about PO or delivery questions with a comment in History.',
  procurement: 'Vendor, purchase order, lines and goods-received rows are yours: confirm the PO, check deliveries and vendor data, and record GST-portal checks from the GST panel.',
  finance_manager: 'Authorise only when every row is ✓ or explained (see History → review comments). Approving an invoice with open issues needs a written justification and is recorded.',
  admin: 'Administrators configure rules but cannot approve. A row that is often ⚠ across invoices may point to a tolerance or severity worth reviewing in Policies.',
}

export function StateIcon({ state, className }: { state: ChecklistState; className?: string }) {
  const c = cx('h-4 w-4 shrink-0', className)
  if (state === 'ok') return <CheckCircle2 className={cx(c, 'text-emerald-600')} aria-label="passed" />
  if (state === 'bad') return <Ban className={cx(c, 'text-red-600')} aria-label="blocking" />
  if (state === 'warn') return <AlertTriangle className={cx(c, 'text-amber-600')} aria-label="needs review" />
  if (state === 'note') return <Info className={cx(c, 'text-sky-600')} aria-label="note" />
  return <CircleDashed className={cx(c, 'text-slate-400')} aria-label="not applicable" />
}

export function Checklist({ items, role, onGo }: { items: ChecklistItem[]; role: string; onGo: (tab: ChecklistItem['tab']) => void }) {
  const counts = { ok: 0, note: 0, warn: 0, bad: 0, na: 0 }
  items.forEach((i) => { counts[i.state] += 1 })
  return (
    <section className="rounded-xl border border-slate-200 bg-white">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-slate-100 px-4 py-2.5">
        <ListChecks className="h-4 w-4 text-indigo-600" />
        <h3 className="text-sm font-semibold text-slate-900">Review checklist</h3>
        <span className="text-xs text-slate-500">
          {counts.ok} passed · {counts.warn + counts.bad} need attention{counts.note ? ` · ${counts.note} note${counts.note > 1 ? 's' : ''}` : ''}
        </span>
      </div>
      <p className="border-b border-slate-100 bg-slate-50/60 px-4 py-2 text-xs text-slate-600">
        <span className="font-semibold text-slate-700">For {roleLabel(role)}:</span> {ROLE_GUIDANCE[role] ?? ''}
      </p>
      <ul className="divide-y divide-slate-100">
        {items.map((i) => (
          <li key={i.key} className="flex items-start gap-3 px-4 py-2">
            <StateIcon state={i.state} className="mt-0.5" />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="text-sm font-medium text-slate-800">{i.area}</span>
                <span className="text-[11px] text-slate-400">{i.owner}</span>
              </div>
              <p className="text-[13px] text-slate-600">{i.summary}</p>
            </div>
            <button type="button" onClick={() => onGo(i.tab)} className="shrink-0 rounded px-2 py-0.5 text-xs text-indigo-700 hover:bg-indigo-50">View</button>
          </li>
        ))}
      </ul>
    </section>
  )
}

export function ChecklistSummary({ items }: { items: ChecklistItem[] }) {
  return (
    <ul className="space-y-1 rounded-lg border border-slate-200 bg-slate-50/60 p-2.5">
      {items.filter((i) => i.key !== 'authority').map((i) => (
        <li key={i.key} className="flex items-start gap-2 text-xs text-slate-700">
          <StateIcon state={i.state} className="mt-px h-3.5 w-3.5" />
          <span><span className="font-medium">{i.area}:</span> {i.summary}</span>
        </li>
      ))}
    </ul>
  )
}

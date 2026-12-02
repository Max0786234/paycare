import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Info, Lightbulb, ShieldAlert } from 'lucide-react'
import { useState } from 'react'
import { api, type Evidence, type RunDetail, type RunLine } from '../../lib/api'
import { fieldLabel, inr, qty, roleLabel } from '../../lib/format'
import { isVerified, LevelBadge, OutcomeBadge } from '../status'
import { Button, cx, ErrorNote, Input, Mono, num, Table, td, th } from '../ui'

export function DecisionPanel({ run }: { run: RunDetail['run'] }) {
  if (run.status === 'failed' || run.status === 'interrupted') {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 p-4">
        <div className="flex items-center gap-2 text-sm font-semibold text-red-800"><ShieldAlert className="h-4 w-4" /> Run {run.status}</div>
        <p className="mt-1 text-sm text-red-800">{run.error}</p>
        <p className="mt-2 text-xs text-red-700">The invoice was routed to human review. Nothing was approved automatically.</p>
      </div>
    )
  }
  if (!run.outcome) return null
  const tone = run.outcome === 'APPROVED_FOR_AUTHORISATION' ? 'border-emerald-200 bg-emerald-50/50'
    : run.outcome === 'REVIEW_REQUIRED' ? 'border-amber-200 bg-amber-50/50' : 'border-red-200 bg-red-50/50'
  return (
    <div className={cx('rounded-xl border p-4', tone)}>
      <div className="flex flex-wrap items-center gap-2">
        <OutcomeBadge outcome={run.outcome} large />
        {run.routed_to_role && <span className="text-xs text-slate-600">→ {roleLabel(run.routed_to_role)}</span>}
      </div>
      <p className="mt-2 text-sm font-medium text-slate-900">{run.headline}</p>
      {run.reasons.length > 0 && (
        <ul className="mt-2 space-y-1.5">
          {run.reasons.map((r, i) => (
            <li key={i} className="flex gap-2 text-sm text-slate-700"><ArrowRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />{r}</li>
          ))}
        </ul>
      )}
      {run.recommended_action && (
        <p className="mt-3 flex gap-2 rounded-lg bg-white/70 px-3 py-2 text-sm text-slate-800">
          <Lightbulb className="mt-0.5 h-4 w-4 shrink-0 text-indigo-600" />
          <span><span className="font-medium">Recommended:</span> {run.recommended_action}</span>
        </p>
      )}
      {run.notes.length > 0 && (
        <ul className="mt-2 space-y-1">
          {run.notes.map((n, i) => (
            <li key={i} className="flex gap-2 text-xs text-slate-600"><Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />{n}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

export function EvidenceTable({ invoiceId, evidence, canCorrect, selected, onSelect, isLatest }: {
  invoiceId: number; evidence: Evidence[]; canCorrect: boolean; selected: string | null; onSelect: (p: string | null) => void; isLatest: boolean
}) {
  const qc = useQueryClient()
  const [confirm, setConfirm] = useState<Record<string, boolean>>({})
  const [edits, setEdits] = useState<Record<string, string>>({})
  const [reason, setReason] = useState('')
  const editable = canCorrect && isLatest
  const mut = useMutation({
    mutationFn: () => api.correct(
      invoiceId,
      Object.entries(edits).filter(([, v]) => v.trim() !== '').map(([field_path, new_value]) => ({ field_path, new_value, reason: reason || undefined })),
      Object.entries(confirm).filter(([p, v]) => v && !edits[p]).map(([p]) => p),
    ),
    onSuccess: () => {
      setConfirm({})
      setEdits({})
      qc.invalidateQueries({ queryKey: ['invoice', invoiceId] })
    },
  })
  const pending = Object.values(confirm).some(Boolean) || Object.values(edits).some((v) => v.trim())
  const rows = [...evidence].sort((a, b) => Number(isVerified(a.level)) - Number(isVerified(b.level)))
  return (
    <div className="space-y-3">
      <Table>
        <thead>
          <tr>
            <th className={th}>Field</th>
            <th className={th}>Extracted value</th>
            <th className={th}>Evidence</th>
            <th className={th}>On the page</th>
            {editable && <th className={th}>Review</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((e) => (
            <tr key={e.id} onMouseEnter={() => onSelect(e.field_path)} onMouseLeave={() => onSelect(null)}
                className={cx(selected === e.field_path && 'bg-indigo-50/50')}>
              <td className={cx(td, 'whitespace-nowrap font-medium text-slate-800')}>{fieldLabel(e.field_path)}</td>
              <td className={td}><Mono>{e.value ?? '—'}</Mono></td>
              <td className={td}>
                <span title={e.notes ?? undefined}><LevelBadge level={e.level} /></span>
                {e.notes && (e.level === 'CONFLICT' || e.level === 'HUMAN_CONFIRMED') && (
                  <p className="mt-1 max-w-[220px] text-xs text-slate-500">{e.notes}</p>
                )}
                {e.secondary_read && e.level !== 'TEXT_LAYER_MATCH' && (
                  <p className="mt-0.5 text-xs text-slate-500">Second read: <Mono>{e.secondary_read}</Mono></p>
                )}
              </td>
              <td className={td}>
                {e.has_crop ? (
                  <img src={`/api/evidence/${e.id}/crop`} alt={`Region for ${fieldLabel(e.field_path)}`}
                       className="max-h-10 max-w-[180px] rounded border border-slate-200 bg-white" />
                ) : <span className="text-xs text-slate-400">—</span>}
              </td>
              {editable && (
                <td className={td}>
                  {e.level !== 'NOT_FOUND' && !isVerified(e.level) && (
                    <label className="mb-1 flex items-center gap-1.5 text-xs text-slate-700">
                      <input type="checkbox" checked={!!confirm[e.field_path]}
                             onChange={(ev) => setConfirm((c) => ({ ...c, [e.field_path]: ev.target.checked }))} />
                      Matches document
                    </label>
                  )}
                  <Input placeholder={e.level === 'NOT_FOUND' ? 'Enter value' : 'Correct value'} value={edits[e.field_path] ?? ''}
                         onChange={(ev) => setEdits((x) => ({ ...x, [e.field_path]: ev.target.value }))} className="w-28 py-1 text-xs" />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </Table>
      {editable && (
        <div className="flex flex-wrap items-center gap-2">
          <Input placeholder="Reason (e.g. checked against the scan; PO confirmed by procurement)" value={reason}
                 onChange={(e) => setReason(e.target.value)} className="max-w-md" />
          <Button variant="primary" disabled={!pending} loading={mut.isPending} onClick={() => mut.mutate()}>
            Save & reprocess
          </Button>
          <span className="text-xs text-slate-500">Creates a new run; the current run stays on record.</span>
        </div>
      )}
      <ErrorNote error={mut.error} />
    </div>
  )
}

export function LinesTable({ lines, poNumber, poMatch }: { lines: RunLine[]; poNumber: string | null; poMatch: string | null }) {
  if (!lines.length) return <p className="text-sm text-slate-500">No line items extracted.</p>
  return (
    <div className="space-y-2">
      <p className="text-xs text-slate-500">
        Matched against <span className="font-medium text-slate-700">{poNumber ?? 'no PO'}</span>
        {poMatch && <> ({poMatch})</>}. Position columns show the PO line <em>as of now</em> (received, already invoiced, held by
        invoices under review).
      </p>
      <Table>
        <thead>
          <tr>
            <th className={th}>#</th>
            <th className={th}>Invoice line</th>
            <th className={cx(th, 'text-right')}>Billed qty</th>
            <th className={cx(th, 'text-right')}>Billed price</th>
            <th className={th}>PO line</th>
            <th className={cx(th, 'text-right')}>PO price</th>
            <th className={cx(th, 'text-right')}>Ordered</th>
            <th className={cx(th, 'text-right')}>Received</th>
            <th className={cx(th, 'text-right')}>Invoiced</th>
            <th className={cx(th, 'text-right')}>Held</th>
            <th className={cx(th, 'text-right')}>Available</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l) => {
            const p = l.current_position as Record<string, string> | null
            const variance = l.match?.price_variance_pct ? Number(l.match.price_variance_pct) : 0
            const avail = p ? Number(p.qty_available) : null
            return (
              <tr key={l.line_no}>
                <td className={td}>{l.line_no}</td>
                <td className={cx(td, 'min-w-[180px]')}>{l.description}</td>
                <td className={cx(td, num)}>
                  {qty(l.qty)} {l.uom ?? ''}
                  {l.match?.compared_qty && l.match.po_uom && l.uom && l.uom.trim().toUpperCase() !== l.match.po_uom.trim().toUpperCase() &&
                    Number(l.match.compared_qty) !== Number(l.qty) &&
                    <div className="text-xs text-slate-500" title="Converted to the PO unit using unit master data">= {qty(l.match.compared_qty)} {l.match.po_uom}</div>}
                </td>
                <td className={cx(td, num)}>
                  {inr(l.unit_price)}
                  {variance !== 0 && <div className={cx('text-xs', variance > 0 ? 'text-amber-700' : 'text-slate-500')}>{variance > 0 ? '+' : ''}{variance}%</div>}
                </td>
                <td className={td}>
                  {l.match?.po_line_no ? <>Line {l.match.po_line_no} <span className="text-xs text-slate-400">({l.match.method})</span></>
                    : <span className="text-red-700">Unmatched</span>}
                </td>
                <td className={cx(td, num)}>{inr(l.match?.po_unit_price)}</td>
                <td className={cx(td, num)}>{p ? qty(p.qty_ordered) : '—'}</td>
                <td className={cx(td, num)}>{p ? (String(p.requires_grn) === 'true' ? qty(p.qty_received) : 'n/a (service)') : '—'}</td>
                <td className={cx(td, num)}>{p ? qty(p.qty_consumed) : '—'}</td>
                <td className={cx(td, num)}>{p ? qty(p.qty_reserved) : '—'}</td>
                <td className={cx(td, num, avail !== null && avail < 0 && 'font-semibold text-red-700')}>{p ? qty(p.qty_available) : '—'}</td>
              </tr>
            )
          })}
        </tbody>
      </Table>
    </div>
  )
}

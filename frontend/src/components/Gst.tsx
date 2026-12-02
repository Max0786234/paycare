import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ExternalLink, ShieldCheck, ShieldQuestion, ShieldX } from 'lucide-react'
import { useState } from 'react'
import { api, type GstSummary } from '../lib/api'
import { dateTime, roleLabel } from '../lib/format'
import { Pill } from './status'
import { Button, ErrorNote, Input, Modal, Mono, Spinner, Textarea } from './ui'

// GST registration is verified MANUALLY by Procurement on the official GST portal (no API).
// Wording always says so; nothing here may claim an automated verification.

const RESULT_TEXT: Record<string, string> = {
  ACTIVE: 'Active', CANCELLED: 'Cancelled', SUSPENDED: 'Suspended', NOT_FOUND: 'Not found on portal',
}

export function GstStatus({ s }: { s: GstSummary | null | undefined }) {
  if (!s || !s.gstin) return <Pill tone="neutral">No GSTIN</Pill>
  if (!s.latest) return <Pill tone="neutral" icon={<ShieldQuestion className="h-3.5 w-3.5" />}>Not verified</Pill>
  if (s.expired) return <Pill tone="warn" icon={<ShieldQuestion className="h-3.5 w-3.5" />}>Check expired</Pill>
  if (s.latest.result === 'ACTIVE') return <Pill tone="good" icon={<ShieldCheck className="h-3.5 w-3.5" />}>Active (manual check)</Pill>
  return <Pill tone="bad" icon={<ShieldX className="h-3.5 w-3.5" />}>{RESULT_TEXT[s.latest.result]}</Pill>
}

export function gstSentence(s: GstSummary | null | undefined): string {
  if (!s || !s.gstin) return 'The vendor has no GSTIN in the master.'
  if (!s.latest) return 'Not verified: no check on the GST portal has been recorded for this vendor.'
  const who = `${s.latest.checked_by.name} (${roleLabel(s.latest.checked_by.role)}), ${dateTime(s.latest.checked_at)}`
  const base = `Manually checked on the GST portal by ${who}: ${RESULT_TEXT[s.latest.result]}` +
    (s.latest.legal_name_seen ? ` · legal name "${s.latest.legal_name_seen}"` : '')
  return s.expired ? `${base}. Older than ${s.max_age_days} days, so it no longer counts; re-verify.` : base
}

/** Status + actions for one vendor. Procurement verifies; AP / Finance request. */
export function GstPanel({ s, invoiceId }: { s: GstSummary; invoiceId?: number }) {
  const [open, setOpen] = useState(false)
  const [requesting, setRequesting] = useState(false)
  const [note, setNote] = useState('')
  const qc = useQueryClient()
  const req = useMutation({
    mutationFn: () => api.requestGst(invoiceId as number, note),
    onSuccess: () => {
      setRequesting(false)
      setNote('')
      qc.invalidateQueries({ queryKey: ['invoice'] })
      qc.invalidateQueries({ queryKey: ['queue'] })
    },
  })
  return (
    <div className="space-y-2">
      <p className="text-xs text-slate-600">
        <span className="font-medium text-slate-700">GST registration: </span>{gstSentence(s)}
      </p>
      {s.request_open && <Pill tone="info">Verification requested from Procurement</Pill>}
      <div className="flex flex-wrap gap-2">
        {s.can_record && (
          <Button size="sm" variant="primary" onClick={() => setOpen(true)}>Verify on GST portal</Button>
        )}
        {s.can_request && invoiceId && (
          <Button size="sm" onClick={() => setRequesting(true)}>Request verification</Button>
        )}
        {s.history_count > 0 && !s.can_record && (
          <Button size="sm" variant="ghost" onClick={() => setOpen(true)}>History ({s.history_count})</Button>
        )}
      </div>
      <GstModal vendorId={s.vendor_id} open={open} onClose={() => setOpen(false)} canRecord={!!s.can_record} />
      <Modal open={requesting} onClose={() => setRequesting(false)} title="Request GST verification"
             footer={<><Button variant="ghost" onClick={() => setRequesting(false)}>Cancel</Button>
               <Button variant="primary" loading={req.isPending} onClick={() => req.mutate()}>Send to Procurement</Button></>}>
        <p className="mb-2 text-sm text-slate-700">Procurement will check GSTIN <Mono>{s.gstin}</Mono> on the official GST portal and record the result.</p>
        <Textarea rows={2} placeholder="Optional note (e.g. new vendor, large payment)" value={note} onChange={(e) => setNote(e.target.value)} />
        <div className="mt-2"><ErrorNote error={req.error} /></div>
      </Modal>
    </div>
  )
}

export function GstModal({ vendorId, open, onClose, canRecord }: { vendorId: number; open: boolean; onClose: () => void; canRecord: boolean }) {
  const qc = useQueryClient()
  const data = useQuery({ queryKey: ['gst', vendorId], queryFn: () => api.gstHistory(vendorId), enabled: open })
  const [result, setResult] = useState('ACTIVE')
  const [name, setName] = useState('')
  const [note, setNote] = useState('')
  const [corrects, setCorrects] = useState<string>('')
  const [copied, setCopied] = useState(false)
  const save = useMutation({
    mutationFn: () => api.recordGst(vendorId, {
      result, legal_name_seen: name || undefined, note: note || undefined, corrects_id: corrects ? Number(corrects) : null,
    }),
    onSuccess: () => {
      setName('')
      setNote('')
      setCorrects('')
      ;['gst', 'invoice', 'vendors', 'queue'].forEach((k) => qc.invalidateQueries({ queryKey: [k] }))
    },
  })
  const s = data.data?.summary
  const openPortal = async () => {
    if (!s) return
    try {
      await navigator.clipboard.writeText(s.gstin ?? '')
      setCopied(true)
    } catch {
      setCopied(false)
    }
    window.open(s.portal_url, '_blank', 'noopener')
  }
  return (
    <Modal open={open} onClose={onClose} title="GST registration — manual check on the GST portal" wide
           footer={<Button variant="ghost" onClick={onClose}>Close</Button>}>
      {!data.data ? <Spinner /> : (
        <div className="space-y-4">
          <div className="text-sm text-slate-700">
            <div><span className="text-slate-500">Vendor:</span> {s?.legal_name}</div>
            <div><span className="text-slate-500">GSTIN:</span> <Mono>{s?.gstin}</Mono></div>
          </div>
          {canRecord && (
            <div className="space-y-3 rounded-lg border border-slate-200 p-3">
              <ol className="list-decimal space-y-1 pl-5 text-sm text-slate-700">
                <li>Open the official portal (the GSTIN is copied to your clipboard) and search the taxpayer.</li>
                <li>Record exactly what the portal shows. Your name and the time are saved with the record.</li>
              </ol>
              <Button size="sm" onClick={openPortal} icon={<ExternalLink className="h-3.5 w-3.5" />}>
                Open GST portal (Search Taxpayer)
              </Button>
              {copied && <span className="ml-2 text-xs text-emerald-700">GSTIN copied</span>}
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-xs font-medium text-slate-700">Status shown on the portal
                  <select value={result} onChange={(e) => setResult(e.target.value)}
                          className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
                    {Object.entries(RESULT_TEXT).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </label>
                <label className="block text-xs font-medium text-slate-700">Legal name as shown {result === 'ACTIVE' && '(required)'}
                  <Input className="mt-1" value={name} onChange={(e) => setName(e.target.value)} placeholder="Exactly as the portal shows it" />
                </label>
              </div>
              {data.data.history.length > 0 && (
                <label className="block text-xs font-medium text-slate-700">Corrects an earlier record? (optional)
                  <select value={corrects} onChange={(e) => setCorrects(e.target.value)}
                          className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
                    <option value="">No, this is a new check</option>
                    {data.data.history.map((h) => (
                      <option key={h.id} value={h.id}>#{h.id} · {RESULT_TEXT[h.result]} · {h.checked_by.name} · {dateTime(h.checked_at)}</option>
                    ))}
                  </select>
                </label>
              )}
              <Textarea rows={2} placeholder={corrects ? 'Explain the correction (required)' : 'Note (optional)'} value={note}
                        onChange={(e) => setNote(e.target.value)} />
              <div className="flex items-center gap-2">
                <Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Save check</Button>
                <span className="text-xs text-slate-500">Records cannot be edited; a correction is a new record and both stay visible.</span>
              </div>
              <ErrorNote error={save.error} />
            </div>
          )}
          <div>
            <h4 className="mb-1 text-sm font-semibold text-slate-800">History</h4>
            {data.data.history.length === 0 ? <p className="text-sm text-slate-500">No checks recorded yet.</p> : (
              <ul className="space-y-2">
                {data.data.history.map((h, i) => (
                  <li key={h.id} className="rounded-lg bg-slate-50 px-3 py-2 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">#{h.id} {RESULT_TEXT[h.result]}</span>
                      {i === 0 && <Pill tone="info">current</Pill>}
                      {h.corrects_id && <Pill tone="neutral">corrects #{h.corrects_id}</Pill>}
                    </div>
                    <div className="text-xs text-slate-600">
                      {h.checked_by.name} ({roleLabel(h.checked_by.role)}) · {dateTime(h.checked_at)} · {h.source}
                      {h.legal_name_seen && <> · legal name “{h.legal_name_seen}”</>}
                    </div>
                    {h.note && <div className="text-xs text-slate-500">“{h.note}”</div>}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </Modal>
  )
}

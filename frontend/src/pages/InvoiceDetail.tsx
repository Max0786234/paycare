import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, History, Radio } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { GstPanel, GstStatus } from '../components/Gst'
import { PageGuide } from '../components/PageGuide'
import { ActionsBar } from '../components/run/Actions'
import { buildChecklist, Checklist } from '../components/run/Checklist'
import { DocumentViewer } from '../components/run/DocumentViewer'
import { DecisionPanel, EvidenceTable, LinesTable } from '../components/run/Panels'
import { Timeline } from '../components/run/Timeline'
import { useLive } from '../components/run/useLive'
import { InvoiceStatusBadge, OutcomeBadge, Pill } from '../components/status'
import { Button, Card, cx, ErrorNote, Input, KV, Spinner, Table, Tabs, td, th } from '../components/ui'
import { api, type InvoiceDetail as Detail } from '../lib/api'
import { codeLabel, dateShort, dateTime, humanize, inr, ms, qty, roleLabel } from '../lib/format'
import { useRole } from '../role'

type Tab = 'steps' | 'evidence' | 'lines' | 'history'

export default function InvoiceDetail() {
  const id = Number(useParams().id)
  const { role } = useRole()
  // Polls while processing as a safety net: SSE drives the live view, but if a proxy drops the
  // stream's final event the page still settles on its own.
  const detail = useQuery({
    queryKey: ['invoice', id, role],
    queryFn: () => api.invoice(id),
    refetchInterval: (q) => {
      const x = q.state.data
      const processing = !!x && (['RECEIVED', 'PROCESSING'].includes(x.invoice.status) || ['queued', 'running'].includes(x.job?.status ?? ''))
      return processing ? 2000 : false
    },
  })
  const d = detail.data
  const busy = !!d && (['RECEIVED', 'PROCESSING'].includes(d.invoice.status) || ['queued', 'running'].includes(d.job?.status ?? ''))
  const { live } = useLive(id, busy)
  const [runId, setRunId] = useState<number | null>(null)
  const [tab, setTab] = useState<Tab>('steps')
  const [hover, setHover] = useState<string | null>(null)

  useEffect(() => {
    if (d?.latest_run_id) setRunId(d.latest_run_id)
  }, [d?.latest_run_id])

  const run = useQuery({ queryKey: ['run', runId], queryFn: () => api.run(runId as number), enabled: !!runId && !busy })

  if (detail.isLoading) return <Spinner />
  if (detail.error || !d) return <ErrorNote error={detail.error ?? 'Not found'} />

  const inv = d.invoice
  const isLatest = runId === d.latest_run_id
  const liveSteps = busy && live?.steps?.length ? live.steps : null
  const checklist = run.data && isLatest && !busy && run.data.run.outcome ? buildChecklist(run.data, d) : null
  const goTab = (t: Tab) => {
    setTab(t)
    requestAnimationFrame(() => document.getElementById('run-tabs')?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
  }

  return (
    <div className="space-y-5">
      <Link to="/invoices" className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800">
        <ArrowLeft className="h-4 w-4" /> Invoices
      </Link>
      <PageGuide page="invoice" />

      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{inv.internal_ref}</h1>
            <InvoiceStatusBadge status={inv.status} />
            {d.document.has_text_layer === false && <Pill tone="neutral">Scanned</Pill>}
            {inv.source === 'sample' && <Pill tone="neutral">Demo sample</Pill>}
          </div>
          <p className="mt-1 text-sm text-slate-600">
            {inv.vendor_name ?? 'Vendor not identified'} · {inv.invoice_number ?? 'no invoice number'} · {d.document.filename}
          </p>
        </div>
        <ActionsBar detail={d} checklist={checklist} />
      </div>

      <Card pad={false}>
        <dl className="grid grid-cols-2 gap-4 p-5 sm:grid-cols-3 lg:grid-cols-6">
          <KV label="Invoice total">{inr(inv.total)}</KV>
          <KV label="Invoice date">{dateShort(inv.invoice_date)}</KV>
          <KV label="Purchase order">{inv.po_number ?? '—'}</KV>
          <KV label="Vendor code">{inv.vendor_code ?? '—'}</KV>
          <KV label="Received">{dateTime(inv.received_at)}</KV>
          <KV label="GST registration"><span title={inv.gst_registration_note}><GstStatus s={d.gst} /></span></KV>
        </dl>
        {d.gst && d.gst.gstin && (
          <div className="border-t border-slate-100 px-5 py-3">
            <GstPanel s={d.gst} invoiceId={id} />
          </div>
        )}
      </Card>

      {busy && (
        <div className="flex items-center gap-2 rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2.5 text-sm text-indigo-900">
          <Radio className="h-4 w-4 animate-pulse" />
          Processing live — stages appear as they complete.
          {d.job && <span className="text-indigo-700">Job {d.job.status}{d.job.attempts > 1 ? `, attempt ${d.job.attempts}` : ''}.</span>}
        </div>
      )}

      {d.runs.length > 1 && (
        <div className="flex flex-wrap items-center gap-2">
          <History className="h-4 w-4 text-slate-400" />
          <span className="text-xs text-slate-500">Runs (each attempt is kept):</span>
          {d.runs.map((r) => (
            <button key={r.id} onClick={() => setRunId(r.id)}
                    className={cx('rounded-full border px-2.5 py-1 text-xs', r.id === runId ? 'border-indigo-500 bg-indigo-50 text-indigo-800' : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50')}>
              Run {r.run_no} · {humanize(r.trigger)} · {r.outcome ? humanize(r.outcome) : r.status}
              {r.policy_version ? ` · policy v${r.policy_version}` : ''}
            </button>
          ))}
        </div>
      )}

      <div className="grid gap-5 xl:grid-cols-12">
        <div className="space-y-5 xl:col-span-7">
          {run.data && !busy && <DecisionPanel run={run.data.run} />}
          {checklist && <Checklist items={checklist} role={role} onGo={goTab} />}
          {run.data && !isLatest && !busy && (
            <p className="rounded-lg bg-slate-100 px-3 py-2 text-xs text-slate-600">
              Viewing an earlier run. It is immutable and kept for audit; the latest run determines the current status.
            </p>
          )}
          <Card pad={false}>
            <div id="run-tabs" className="scroll-mt-4 px-5 pt-3">
              <Tabs value={tab} onChange={setTab} tabs={[
                { key: 'steps', label: 'Processing' },
                { key: 'evidence', label: 'Extracted data & evidence' },
                { key: 'lines', label: 'Line matching' },
                { key: 'history', label: 'History' },
              ]} />
            </div>
            <div className="p-5">
              {tab === 'steps' && (
                liveSteps ? <Timeline steps={liveSteps} live />
                  : run.data ? (
                    <>
                      <div className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
                        <span>Run {run.data.run.run_no}</span>
                        <span>Trigger: {humanize(run.data.run.trigger)}</span>
                        <span>Policy v{run.data.run.policy_version}</span>
                        {run.data.run.duration_ms != null && <span>Total {ms(run.data.run.duration_ms)}</span>}
                      </div>
                      <Timeline steps={run.data.steps} />
                    </>
                  ) : <Spinner label={busy ? 'Waiting for the worker…' : undefined} />
              )}
              {tab === 'evidence' && run.data && (
                <div className="space-y-3">
                  <EvidenceTable invoiceId={id} evidence={run.data.evidence} canCorrect={d.actions.correct}
                                 selected={hover} onSelect={setHover} isLatest={isLatest} />
                  {run.data.extraction && (
                    <p className="text-xs text-slate-500">
                      Values transcribed by <span className="font-mono">{run.data.extraction.model}</span> ({run.data.extraction.provider}
                      {run.data.extraction.from_cache ? ', cached' : ''}); amounts and dates parsed deterministically by PayCare.
                      {' '}{inv.gst_registration_note}
                    </p>
                  )}
                </div>
              )}
              {tab === 'lines' && run.data && (
                <LinesTable lines={run.data.lines} poNumber={run.data.run.po_number} poMatch={run.data.run.po_match} />
              )}
              {tab === 'history' && <HistoryTab d={d} />}
              {tab !== 'steps' && tab !== 'history' && !run.data && <Spinner />}
            </div>
          </Card>
        </div>

        <div className="xl:col-span-5">
          <div className="xl:sticky xl:top-4">
            <Card title="Document" pad>
              <DocumentViewer invoiceId={id} pages={d.document.pages ?? 1} evidence={run.data?.evidence ?? []}
                              selected={hover} onSelect={setHover}
                              version={`${d.latest_run_id ?? 0}-${d.invoice.status}-${d.document.pages ?? 0}`}
                              processing={['RECEIVED', 'PROCESSING'].includes(d.invoice.status)} />
            </Card>
          </div>
        </div>
      </div>
    </div>
  )
}

function HistoryTab({ d }: { d: Detail }) {
  return (
    <div className="space-y-6">
      <section>
        <h3 className="mb-2 text-sm font-semibold text-slate-800">Runs</h3>
        <Table>
          <thead><tr><th className={th}>Run</th><th className={th}>Trigger</th><th className={th}>Outcome</th><th className={th}>Policy</th><th className={th}>Finished</th></tr></thead>
          <tbody>
            {d.runs.map((r) => (
              <tr key={r.id}>
                <td className={td}>{r.run_no}</td>
                <td className={td}>{humanize(r.trigger)}</td>
                <td className={td}>{r.outcome ? <OutcomeBadge outcome={r.outcome} /> : <span className="text-red-700">{r.status}{r.error ? ` — ${r.error}` : ''}</span>}</td>
                <td className={td}>v{r.policy_version}</td>
                <td className={td}>{dateTime(r.finished_at)}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      </section>
      <section>
        <h3 className="mb-2 text-sm font-semibold text-slate-800">Human decisions</h3>
        {d.approvals.length === 0 ? <p className="text-sm text-slate-500">None yet.</p> : (
          <ul className="space-y-2">
            {d.approvals.map((a, i) => (
              <li key={i} className="text-sm text-slate-700">
                <span className="font-medium">{a.user.name}</span> ({roleLabel(a.user.role)}) — {humanize(a.action)}
                {a.amount && <> {inr(a.amount)}</>} · {dateTime(a.at)}
                {a.comment && <p className="text-slate-500">“{a.comment}”</p>}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section>
        <h3 className="mb-2 text-sm font-semibold text-slate-800">Quantity reservations on PO lines</h3>
        <p className="mb-2 text-xs text-slate-500">Held while under review, consumed on approval, released on rejection or when a newer run supersedes them.</p>
        {d.reservations.length === 0 ? <p className="text-sm text-slate-500">None.</p> : (
          <Table>
            <thead><tr><th className={th}>PO line</th><th className={th}>Qty</th><th className={th}>State</th><th className={th}>Run</th><th className={th}>Closed</th></tr></thead>
            <tbody>
              {d.reservations.map((r) => (
                <tr key={r.id}>
                  <td className={td}>{r.po_number} / {r.po_line_no} <span className="text-xs text-slate-500">{r.description}</span></td>
                  <td className={td}>{qty(r.qty)}</td>
                  <td className={td}>{humanize(r.state)}{r.release_reason ? ` (${r.release_reason})` : ''}</td>
                  <td className={td}>{d.runs.find((x) => x.id === r.run_id)?.run_no ?? '—'}</td>
                  <td className={td}>{dateTime(r.closed_at)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </section>
      <section>
        <h3 className="mb-2 text-sm font-semibold text-slate-800">Review items</h3>
        <ul className="space-y-1 text-sm text-slate-700">
          {d.review_items.map((r) => (
            <li key={r.id}>{humanize(r.kind)} · {codeLabel(r.category)} · {roleLabel(r.assigned_role)} · <span className="text-slate-500">{r.status}</span>
              {r.resolution_note && <span className="text-slate-500"> — {r.resolution_note}</span>}
              <CommentThread invoiceId={d.invoice.id} item={r} /></li>
          ))}
        </ul>
      </section>
    </div>
  )
}

const COMMENT_ROLES = ['ap_executive', 'procurement', 'finance_manager']

function CommentThread({ invoiceId, item }: { invoiceId: number; item: Detail['review_items'][number] }) {
  const { role } = useRole()
  const qc = useQueryClient()
  const [text, setText] = useState('')
  const add = useMutation({
    mutationFn: () => api.addReviewComment(item.id, text),
    onSuccess: () => { setText(''); qc.invalidateQueries({ queryKey: ['invoice', invoiceId] }) },
  })
  const open = item.status === 'open' || item.status === 'info_requested'
  const canComment = open && COMMENT_ROLES.includes(role)
  if (!item.comments.length && !canComment) return null
  return (
    <div className="mt-1.5 ml-4 space-y-1.5 border-l-2 border-slate-200 pl-3">
      {item.comments.map((c) => (
        <div key={c.id} className="text-xs">
          <span className="font-medium text-slate-800">{c.user.name}</span>
          <span className="text-slate-500"> ({roleLabel(c.user.role)}) · {dateTime(c.at)}</span>
          <p className="whitespace-pre-wrap text-slate-700">{c.body}</p>
        </div>
      ))}
      {canComment && (
        <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) add.mutate() }}>
          <Input value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} aria-label="Add a comment"
                 placeholder="Add a comment (e.g. asked Procurement to confirm the PO)" className="max-w-md text-xs" />
          <Button size="sm" type="submit" disabled={!text.trim()} loading={add.isPending}>Comment</Button>
          <span className="text-xs text-slate-400">Comments cannot be edited or deleted.</span>
          <div className="w-full"><ErrorNote error={add.error} /></div>
        </form>
      )}
    </div>
  )
}

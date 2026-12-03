import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PageGuide } from '../components/PageGuide'
import { ChevronDown, ChevronRight, Download, FileUp, FlaskConical, Inbox, Play, ScanLine, Search } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { InvoiceStatusBadge, OutcomeBadge, Pill } from '../components/status'
import { Button, Card, cx, Empty, ErrorNote, Input, num, PageHeader, Spinner, Table, Tabs, td, th } from '../components/ui'
import { api, downloadApprovedCsv, type ScenarioManifest } from '../lib/api'
import { useRole } from '../role'
import { ago, dateShort, humanize, inr, roleLabel } from '../lib/format'

const FILTERS = {
  all: undefined,
  open: 'AWAITING_AUTHORISATION,NEEDS_REVIEW,BLOCKED',
  processing: 'RECEIVED,PROCESSING',
  done: 'APPROVED,REJECTED',
} as const
type Filter = keyof typeof FILTERS

export default function Invoices() {
  const [filter, setFilter] = useState<Filter>('all')
  const [q, setQ] = useState('')
  const list = useQuery({
    queryKey: ['invoices', filter, q],
    queryFn: () => api.invoices({ status: FILTERS[filter], q: q || undefined }),
    refetchInterval: (query) => (query.state.data?.items.some((i) => ['RECEIVED', 'PROCESSING'].includes(i.status)) ? 1500 : false),
  })
  return (
    <>
      <PageHeader title="Invoices" subtitle="Every invoice received, its lifecycle status and the system’s decision."
                  actions={<ExportButton />} />
      <PageGuide page="invoices" />
      <div className="mb-5 grid gap-5 lg:grid-cols-2">
        <UploadCard />
        <ScenariosCard />
      </div>
      <Card pad={false}>
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-3">
          <Tabs value={filter} onChange={setFilter} tabs={[
            { key: 'all', label: 'All' }, { key: 'open', label: 'Open' },
            { key: 'processing', label: 'Processing' }, { key: 'done', label: 'Decided' },
          ]} />
          <div className="relative w-full max-w-xs pb-2">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-4 w-4 text-slate-400" />
            <Input placeholder="Search ref, vendor, invoice no." value={q} onChange={(e) => setQ(e.target.value)} className="pl-8" />
          </div>
        </div>
        {list.isLoading ? <div className="px-5"><Spinner /></div> : list.error ? <div className="p-5"><ErrorNote error={list.error} /></div> :
          !list.data?.items.length ? (
            <Empty icon={<Inbox className="h-10 w-10" />} title="No invoices yet">
              Upload a PDF above, or submit one of the demo samples.
            </Empty>
          ) : (
            <Table>
              <thead>
                <tr>
                  <th className={th}>Reference</th>
                  <th className={th}>Vendor</th>
                  <th className={th}>Invoice no.</th>
                  <th className={th}>Date</th>
                  <th className={cx(th, 'text-right')}>Total</th>
                  <th className={th}>Status</th>
                  <th className={th}>Decision</th>
                  <th className={th}>Received</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((i) => (
                  <tr key={i.id} className="hover:bg-slate-50">
                    <td className={cx(td, 'whitespace-nowrap')}>
                      <Link to={`/invoices/${i.id}`} className="font-medium text-indigo-700 hover:underline">{i.internal_ref}</Link>
                      <div className="flex gap-1 pt-0.5">
                        {i.scanned && <Pill tone="neutral" icon={<ScanLine className="h-3 w-3" />}>Scan</Pill>}
                      </div>
                    </td>
                    <td className={cx(td, 'max-w-[220px]')}><span className="line-clamp-2">{i.vendor_name ?? <span className="text-slate-400">{i.filename}</span>}</span></td>
                    <td className={td}>{i.invoice_number ?? '—'}</td>
                    <td className={cx(td, 'whitespace-nowrap')}>{dateShort(i.invoice_date)}</td>
                    <td className={cx(td, num)}>{inr(i.total)}</td>
                    <td className={td}><InvoiceStatusBadge status={i.status} /></td>
                    <td className={cx(td, 'max-w-[280px]')}>
                      {i.outcome ? <OutcomeBadge outcome={i.outcome} /> : i.run_status === 'failed' ? <Pill tone="bad">Run failed</Pill> : null}
                      {i.primary_reason && <p className="mt-1 line-clamp-2 text-xs text-slate-500">{i.primary_reason}</p>}
                      {i.outcome === 'APPROVED_FOR_AUTHORISATION' && i.routed_to && <p className="mt-1 text-xs text-slate-500">→ {roleLabel(i.routed_to)}</p>}
                    </td>
                    <td className={cx(td, 'whitespace-nowrap text-slate-500')}>{ago(i.received_at)}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
      </Card>
    </>
  )
}

function ExportButton() {
  const { role } = useRole()
  const qc = useQueryClient()
  const [msg, setMsg] = useState<string | null>(null)
  const exp = useMutation({
    mutationFn: downloadApprovedCsv,
    onSuccess: (n) => { setMsg(n === 1 ? '1 approved invoice exported' : `${n} approved invoices exported`); qc.invalidateQueries({ queryKey: ['audit'] }) },
  })
  if (!['ap_executive', 'finance_manager'].includes(role)) return null
  return (
    <div className="flex flex-col items-end gap-1">
      <Button icon={<Download className="h-4 w-4" />} loading={exp.isPending} onClick={() => { setMsg(null); exp.mutate() }}
              title="CSV of all approved invoices for import into an ERP or accounting system. Read-only; every export is audited.">
        Export approved (CSV)
      </Button>
      {msg && <span className="text-xs text-slate-500">{msg}</span>}
      <ErrorNote error={exp.error} />
    </div>
  )
}

function UploadCard() {
  const qc = useQueryClient()
  const nav = useNavigate()
  const input = useRef<HTMLInputElement>(null)
  const [drag, setDrag] = useState(false)
  const up = useMutation({
    mutationFn: (files: File[]) => api.upload(files),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ['invoices'] })
      if (r.accepted.length === 1 && r.rejected.length === 0) nav(`/invoices/${r.accepted[0].invoice_id}`)
    },
  })
  const send = (files: FileList | null) => files && files.length && up.mutate(Array.from(files))
  return (
    <Card title="Upload invoices" subtitle="PDF only, one or many. Each file gets an internal reference and is processed in the background.">
      <div
        onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); send(e.dataTransfer.files) }}
        className={cx('flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-4 py-8 text-center transition-colors',
          drag ? 'border-indigo-400 bg-indigo-50' : 'border-slate-300 bg-slate-50')}
      >
        <FileUp className="mb-2 h-8 w-8 text-slate-400" />
        <p className="text-sm text-slate-700">Drop PDFs here or</p>
        <Button className="mt-2" variant="primary" loading={up.isPending} onClick={() => input.current?.click()}>Choose files</Button>
        <input ref={input} type="file" accept="application/pdf" multiple hidden onChange={(e) => send(e.target.files)} />
      </div>
      {up.data && (
        <div className="mt-3 space-y-1 text-sm">
          {up.data.accepted.map((a) => (
            <p key={a.invoice_id}>✓ <Link className="text-indigo-700 hover:underline" to={`/invoices/${a.invoice_id}`}>{a.internal_ref}</Link> — {a.filename}</p>
          ))}
          {up.data.rejected.map((r) => <p key={r.filename} className="text-red-700">✕ {r.error}</p>)}
        </div>
      )}
      <div className="mt-2"><ErrorNote error={up.error} /></div>
    </Card>
  )
}

function ScenariosCard() {
  const qc = useQueryClient()
  const nav = useNavigate()
  const man = useQuery({ queryKey: ['scenarios'], queryFn: api.scenarios })
  const [open, setOpen] = useState<string | null>(null)
  const sub = useMutation({
    mutationFn: (id: string) => api.submitSample(id),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ['invoices'] })
      nav(`/invoices/${r.invoice_id}`)
    },
  })
  return (
    <Card title={<span className="flex items-center gap-2"><FlaskConical className="h-4 w-4 text-indigo-600" />Demo scenarios</span>}
          subtitle="Sample PDFs go through exactly the same intake path as uploads. Reset the environment (Policies → Administration) before re-running a scenario.">
      {man.isLoading ? <Spinner /> : man.data && (
        <ul className="divide-y divide-slate-100">
          {man.data.scenarios.map((s) => (
            <li key={s.key} className="py-2">
              <button className="flex w-full items-center gap-2 text-left text-sm font-medium text-slate-800" onClick={() => setOpen(open === s.key ? null : s.key)}>
                {open === s.key ? <ChevronDown className="h-4 w-4 text-slate-400" /> : <ChevronRight className="h-4 w-4 text-slate-400" />}
                {s.title}
              </button>
              {open === s.key && <ScenarioSteps manifest={man.data} scenarioKey={s.key} onSubmit={(id) => sub.mutate(id)} pending={sub.isPending ? sub.variables : null} />}
            </li>
          ))}
        </ul>
      )}
      <ErrorNote error={sub.error} />
    </Card>
  )
}

function ScenarioSteps({ manifest, scenarioKey, onSubmit, pending }: {
  manifest: ScenarioManifest; scenarioKey: string; onSubmit: (id: string) => void; pending: string | null | undefined
}) {
  const s = manifest.scenarios.find((x) => x.key === scenarioKey)!
  return (
    <div className="mt-2 space-y-2 pl-6">
      <p className="text-xs text-slate-600">{s.story}</p>
      <ol className="space-y-1.5">
        {s.steps.map((st, i) => {
          const inv = st.invoice ? manifest.invoices[st.invoice] : null
          return (
            <li key={i} className="flex flex-wrap items-center gap-2 text-sm">
              <span className="w-5 text-right text-xs tabular-nums text-slate-400">{i + 1}.</span>
              {st.action === 'submit' && inv ? (
                <>
                  <span className="font-mono text-xs text-slate-500">{st.invoice}</span>
                  <span className="min-w-0 flex-1 text-slate-700">{inv.title}{inv.scanned && <span className="text-slate-400"> (scan)</span>}</span>
                  <span className="text-xs text-slate-500">expect {humanize(inv.expected_outcome)}</span>
                  <a href={`/api/demo/samples/${st.invoice}.pdf`} target="_blank" rel="noreferrer" title="Download PDF"
                     className="rounded p-1 text-slate-500 hover:bg-slate-100"><Download className="h-4 w-4" /></a>
                  <Button size="sm" variant="primary" icon={<Play className="h-3 w-3" />} loading={pending === st.invoice}
                          onClick={() => onSubmit(st.invoice!)}>Submit</Button>
                </>
              ) : (
                <span className="text-slate-600">
                  {st.action === 'approve' && <>As {roleLabel(st.role)}: approve <span className="font-mono text-xs">{st.invoice}</span></>}
                  {st.action === 'reject' && <>As {roleLabel(st.role)}: reject <span className="font-mono text-xs">{st.invoice}</span> — “{st.comment}”</>}
                  {st.action === 'policy_change' && <>As Administrator: change policy {JSON.stringify(st.changes)} (Policies page)</>}
                  {st.action === 'reprocess' && <>Reprocess <span className="font-mono text-xs">{st.invoice}</span> → expect {humanize(st.expect_outcome ?? '')}</>}
                  {st.action === 'policy_restore' && <>As Administrator: re-activate policy v1</>}
                </span>
              )}
            </li>
          )
        })}
      </ol>
    </div>
  )
}

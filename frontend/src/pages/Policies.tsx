import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PageGuide } from '../components/PageGuide'
import { Lock, RotateCcw, Save } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Pill } from '../components/status'
import { Button, Card, cx, ErrorNote, Input, Modal, PageHeader, Spinner, Table, td, th } from '../components/ui'
import { api, type PolicyConfig } from '../lib/api'
import { dateTime, humanize, inr, roleLabel } from '../lib/format'
import { useRole } from '../role'

type Form = {
  price_pct: string; price_abs: string; qty_pct: string; total_abs: string; grn: PolicyConfig['grn_required']
  dup_days: string; dup_pct: string; fuzzy: string; ap_limit: string; fm_limit: string; overrides: Record<string, string>
}

function toForm(c: PolicyConfig): Form {
  return {
    price_pct: c.price_tolerance.pct, price_abs: c.price_tolerance.abs ?? '', qty_pct: c.qty_tolerance.pct,
    total_abs: c.header_total_tolerance_abs, grn: c.grn_required, dup_days: String(c.duplicate.fuzzy_window_days),
    dup_pct: c.duplicate.amount_match_pct, fuzzy: String(c.vendor_fuzzy_threshold),
    ap_limit: c.approval_limits.ap_executive ?? '', fm_limit: c.approval_limits.finance_manager ?? '', overrides: { ...c.severity_overrides },
  }
}

export default function Policies() {
  const { role } = useRole()
  const isAdmin = role === 'admin'
  const qc = useQueryClient()
  const active = useQuery({ queryKey: ['policy'], queryFn: api.activePolicy })
  const versions = useQuery({ queryKey: ['policy-versions'], queryFn: api.policyVersions })
  const meta = useQuery({ queryKey: ['meta'], queryFn: api.meta })
  const [form, setForm] = useState<Form | null>(null)
  const [note, setNote] = useState('')
  useEffect(() => { if (active.data) setForm(toForm(active.data.config)) }, [active.data])
  const refresh = () => ['policy', 'policy-versions'].forEach((k) => qc.invalidateQueries({ queryKey: [k] }))
  const save = useMutation({
    mutationFn: () => {
      const f = form!
      return api.createPolicy({
        price_tolerance: { pct: f.price_pct, abs: f.price_abs === '' ? null : f.price_abs },
        qty_tolerance: { pct: f.qty_pct }, header_total_tolerance_abs: f.total_abs, grn_required: f.grn,
        duplicate: { fuzzy_window_days: Number(f.dup_days), amount_match_pct: f.dup_pct },
        vendor_fuzzy_threshold: Number(f.fuzzy),
        approval_limits: { ap_executive: f.ap_limit || null, finance_manager: f.fm_limit || null },
        severity_overrides: f.overrides,
      }, note)
    },
    onSuccess: () => { setNote(''); refresh() },
  })
  const activate = useMutation({ mutationFn: (v: number) => api.activatePolicy(v), onSuccess: refresh })
  if (active.isLoading || !form) return <Spinner />
  const set = (k: keyof Form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [k]: e.target.value })
  const sevOptions = ['info', 'review', 'block']

  return (
    <>
      <PageHeader title="Policies" subtitle="Configurable business rules. Every change creates a new immutable version; each run records the version it used." />
      <PageGuide page="policies" />
      {!isAdmin && (
        <div className="mb-4 flex items-center gap-2 rounded-lg bg-slate-100 px-4 py-2.5 text-sm text-slate-700">
          <Lock className="h-4 w-4" /> Read-only. Switch to System Administrator to change policy.
        </div>
      )}
      <div className="grid gap-5 xl:grid-cols-3">
        <div className="space-y-5 xl:col-span-2">
          <Card title={<>Active policy <Pill tone="good">v{active.data?.version}</Pill></>} subtitle={active.data?.note ?? undefined}>
            <fieldset disabled={!isAdmin} className="grid gap-4 sm:grid-cols-2">
              <Field label="Price tolerance (%)" hint="Per unit, vs PO price"><Input value={form.price_pct} onChange={set('price_pct')} /></Field>
              <Field label="Price tolerance cap (INR / unit)" hint="Stricter of % and cap applies; blank = no cap"><Input value={form.price_abs} onChange={set('price_abs')} /></Field>
              <Field label="Quantity tolerance (%)"><Input value={form.qty_pct} onChange={set('qty_pct')} /></Field>
              <Field label="Total rounding tolerance (INR)"><Input value={form.total_abs} onChange={set('total_abs')} /></Field>
              <Field label="Goods receipt requirement">
                <select value={form.grn} onChange={set('grn')} className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
                  <option value="per_po_flag">Per PO (services two-way)</option>
                  <option value="always">Always three-way</option>
                  <option value="never">Never (two-way)</option>
                </select>
              </Field>
              <Field label="Vendor fuzzy-match threshold"><Input value={form.fuzzy} onChange={set('fuzzy')} /></Field>
              <Field label="Duplicate window (days)"><Input value={form.dup_days} onChange={set('dup_days')} /></Field>
              <Field label="Duplicate amount match (%)"><Input value={form.dup_pct} onChange={set('dup_pct')} /></Field>
              <Field label="AP Executive approval limit (INR)"><Input value={form.ap_limit} onChange={set('ap_limit')} /></Field>
              <Field label="Finance Manager approval limit (INR)"><Input value={form.fm_limit} onChange={set('fm_limit')} /></Field>
            </fieldset>
            <p className="mt-3 text-xs text-slate-500">Administrators have no approval authority (segregation of duties). Humans always authorise payment.</p>
          </Card>

          <Card title="Check severities" subtitle="What happens when a check fails. Floors stop safety-critical checks from being weakened." pad={false}>
            <Table>
              <thead><tr><th className={th}>Check</th><th className={th}>Stage</th><th className={th}>Severity</th><th className={th}>Floor</th></tr></thead>
              <tbody>
                {meta.data?.checks.map((c) => {
                  const current = form.overrides[c.code] ?? c.default
                  const allowed = sevOptions.slice(sevOptions.indexOf(c.floor))
                  return (
                    <tr key={c.code}>
                      <td className={td}><div className="font-mono text-xs">{c.code}</div><div className="text-xs text-slate-500">{c.description}</div></td>
                      <td className={cx(td, 'text-xs')}>{humanize(c.stage)}</td>
                      <td className={td}>
                        <select disabled={!isAdmin || allowed.length === 1} value={current}
                                onChange={(e) => {
                                  const o = { ...form.overrides }
                                  if (e.target.value === c.default) delete o[c.code]
                                  else o[c.code] = e.target.value
                                  setForm({ ...form, overrides: o })
                                }}
                                className="rounded border border-slate-300 px-2 py-1 text-xs disabled:bg-slate-50">
                          {allowed.map((s) => <option key={s} value={s}>{s}</option>)}
                        </select>
                      </td>
                      <td className={cx(td, 'text-xs text-slate-500')}>{c.floor}</td>
                    </tr>
                  )
                })}
              </tbody>
            </Table>
          </Card>

          {isAdmin && (
            <div className="sticky bottom-4 flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3 shadow-lg">
              <Input placeholder="Change note (e.g. Q4 negotiated price window)" value={note} onChange={(e) => setNote(e.target.value)} className="max-w-md" />
              <Button variant="primary" icon={<Save className="h-4 w-4" />} loading={save.isPending} onClick={() => save.mutate()}>
                Save as new version
              </Button>
              <span className="text-xs text-slate-500">Existing runs keep their version; reprocess an invoice to apply the new rules.</span>
              <div className="w-full"><ErrorNote error={save.error} /></div>
            </div>
          )}
        </div>

        <div className="space-y-5">
          <Card title="Version history" pad={false}>
            <ul className="divide-y divide-slate-100">
              {versions.data?.map((v) => (
                <li key={v.version} className="flex items-start justify-between gap-2 px-5 py-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 text-sm font-medium">v{v.version} {v.is_active && <Pill tone="good">active</Pill>}</div>
                    <p className="text-xs text-slate-500">{v.note ?? 'No note'} · {v.created_by ? v.created_by.name : 'seed'} · {dateTime(v.created_at)}</p>
                    <p className="text-xs text-slate-500">Price ±{v.config.price_tolerance.pct}%{v.config.price_tolerance.abs ? ` / ${inr(v.config.price_tolerance.abs, true)}` : ''} · AP limit {inr(v.config.approval_limits.ap_executive, true)}</p>
                  </div>
                  {isAdmin && !v.is_active && (
                    <Button size="sm" loading={activate.isPending && activate.variables === v.version} onClick={() => activate.mutate(v.version as number)}>Activate</Button>
                  )}
                </li>
              ))}
            </ul>
            <div className="px-5 pb-3"><ErrorNote error={activate.error} /></div>
          </Card>
          <AdminCard isAdmin={isAdmin} />
          <Card title="Who can do what">
            <ul className="space-y-1 text-sm text-slate-700">
              <li>{roleLabel('ap_executive')}: review, correct, reject; approve up to {inr(form.ap_limit, true)}</li>
              <li>{roleLabel('finance_manager')}: approve up to {inr(form.fm_limit, true)}; override open issues with justification</li>
              <li>{roleLabel('procurement')}: review, correct, reject (no payment authority)</li>
              <li>{roleLabel('admin')}: policy and environment (no payment authority)</li>
            </ul>
          </Card>
        </div>
      </div>
    </>
  )
}

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="text-xs font-medium text-slate-700">{label}</span>
      <div className="mt-1">{children}</div>
      {hint && <span className="text-[11px] text-slate-500">{hint}</span>}
    </label>
  )
}

function AdminCard({ isAdmin }: { isAdmin: boolean }) {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const reset = useMutation({ mutationFn: api.reset, onSuccess: () => { setOpen(false); setText(''); qc.invalidateQueries() } })
  return (
    <Card title="Administration" subtitle="Demo environment">
      <p className="text-sm text-slate-600">
        Reset truncates invoices, runs and master data and reloads the deterministic baseline, so scenarios can be replayed.
        This is an environment reset, not reprocessing; it is logged permanently.
      </p>
      <Button className="mt-3" variant="danger" icon={<RotateCcw className="h-4 w-4" />} disabled={!isAdmin} onClick={() => setOpen(true)}>
        Reset demo environment
      </Button>
      <Modal open={open} onClose={() => setOpen(false)} title="Reset demo environment"
             footer={<><Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
               <Button variant="danger" disabled={text !== 'RESET'} loading={reset.isPending} onClick={() => reset.mutate()}>Reset</Button></>}>
        <p className="mb-2 text-sm text-slate-700">All invoices and processing history will be removed. Type <span className="font-mono font-semibold">RESET</span> to confirm.</p>
        <Input value={text} onChange={(e) => setText(e.target.value)} />
        <div className="mt-2"><ErrorNote error={reset.error} /></div>
      </Modal>
    </Card>
  )
}

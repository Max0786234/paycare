import { useQuery } from '@tanstack/react-query'
import { PageGuide } from '../components/PageGuide'
import { RoleFocus } from '../components/RoleFocus'
import { AlertTriangle, Ban, Clock, Gauge, Inbox, ShieldCheck, UserCheck } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { OutcomeBadge } from '../components/status'
import { Card, cx, Empty, ErrorNote, PageHeader, Spinner, Table, td, th } from '../components/ui'
import { api } from '../lib/api'
import { ago, codeLabel, humanize, inr, roleLabel } from '../lib/format'

// Chart tokens (reference palette: series-1 blue, recessive chrome)
const SERIES_1 = '#257de0'
const GRID = '#e7e7e7'
const INK_2 = '#666666'

function Stat({ label, value, sub, icon, tone }: { label: string; value: ReactNode; sub?: ReactNode; icon: ReactNode; tone?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
        <span className={cx('rounded-md p-1', tone ?? 'bg-slate-100 text-slate-600')}>{icon}</span>
        {label}
      </div>
      <div className="mt-2 text-2xl font-semibold text-slate-900">{value}</div>
      {sub && <div className="mt-0.5 text-xs text-slate-500">{sub}</div>}
    </div>
  )
}

function HBar({ data, dataKey, nameKey, label }: { data: Record<string, unknown>[]; dataKey: string; nameKey: string; label: string }) {
  if (!data.length) return <Empty title="Nothing to show yet">Process a few invoices to populate this chart.</Empty>
  return (
    <div style={{ height: Math.max(120, data.length * 34 + 30) }} role="img" aria-label={label}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: 36, bottom: 4, left: 8 }}>
          <CartesianGrid horizontal={false} stroke={GRID} />
          <XAxis type="number" allowDecimals={false} tick={{ fill: INK_2, fontSize: 11 }} axisLine={false} tickLine={false} />
          <YAxis type="category" dataKey={nameKey} width={190} tick={{ fill: '#191919', fontSize: 12 }} axisLine={false} tickLine={false} />
          <Tooltip cursor={{ fill: 'rgba(37,125,224,0.06)' }}
                   contentStyle={{ borderRadius: 8, border: '1px solid #e2e8f0', fontSize: 12 }}
                   formatter={(v: number) => [v, 'Invoices']} />
          <Bar dataKey={dataKey} fill={SERIES_1} barSize={14} radius={[0, 4, 4, 0]} isAnimationActive={false}>
            <LabelList dataKey={dataKey} position="right" style={{ fill: '#191919', fontSize: 12 }} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

export default function Dashboard() {
  const dash = useQuery({ queryKey: ['dashboard'], queryFn: api.dashboard, refetchInterval: 5000 })
  const meta = useQuery({ queryKey: ['meta'], queryFn: api.meta })
  const k = dash.data?.kpis
  return (
    <>
      <PageHeader title="Finance command center" subtitle="History, status and outputs across all processing runs." />
      <PageGuide page="dashboard" />
      <RoleFocus />
      {meta.data && !meta.data.capabilities.llm_configured && (
        <div className="mb-5 flex gap-2 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            <span className="font-medium">Extraction model not configured.</span> Set <code>LLM_API_KEY</code> (Groq) and the model names to process new
            invoices. Until then each run stops at the extraction stage, fails visibly, and goes to human review.
          </span>
        </div>
      )}
      {dash.isLoading ? <Spinner /> : dash.error ? <ErrorNote error={dash.error} /> : k && dash.data && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Stat label="Invoices processed" value={k.processed} sub={`${k.invoices_total} received · ${k.runs_total} runs`} icon={<Inbox className="h-4 w-4" />} />
            <Stat label="Touchless rate" value={k.touchless_rate === null ? '—' : `${Math.round(k.touchless_rate * 100)}%`}
                  sub={`${k.touchless_count} passed every check first time, no edits`} icon={<Gauge className="h-4 w-4" />} />
            <Stat label="Awaiting authorisation" value={k.awaiting_authorisation} sub={inr(k.value_awaiting_authorisation, true)}
                  icon={<ShieldCheck className="h-4 w-4" />} tone="bg-emerald-50 text-emerald-700" />
            <Stat label="Needs review" value={k.needs_review} sub={`${inr(k.value_under_review, true)} incl. blocked`}
                  icon={<AlertTriangle className="h-4 w-4" />} tone="bg-amber-50 text-amber-700" />
            <Stat label="Blocked" value={k.blocked} sub="Hard-stop rules (duplicates, blocked vendors…)" icon={<Ban className="h-4 w-4" />}
                  tone="bg-red-50 text-red-700" />
            <Stat label="Median processing" value={k.median_processing_seconds === null ? '—' : `${k.median_processing_seconds}s`}
                  sub={`${k.approved} approved · ${k.rejected} rejected`} icon={<Clock className="h-4 w-4" />} />
          </div>

          <div className="grid gap-5 lg:grid-cols-2">
            <Card title="Top exception reasons" subtitle="Review/block findings on each invoice’s latest run">
              <HBar data={dash.data.top_issues.map((t) => ({ name: codeLabel(t.code), count: t.count }))} dataKey="count" nameKey="name"
                    label="Bar chart of exception reasons by number of invoices" />
            </Card>
            <Card title="Exceptions by vendor" subtitle="Invoices with at least one review/block finding">
              <HBar data={dash.data.issues_by_vendor.map((v) => ({ name: v.vendor, count: v.count }))} dataKey="count" nameKey="name"
                    label="Bar chart of exceptions by vendor" />
            </Card>
          </div>

          <div className="grid gap-5 lg:grid-cols-5">
            <Card title="Recent runs" className="lg:col-span-3" pad={false}>
              {dash.data.recent_runs.length === 0 ? <Empty title="No runs yet" /> : (
                <Table>
                  <thead><tr><th className={th}>Invoice</th><th className={th}>Run</th><th className={th}>Outcome</th><th className={cx(th, 'text-right')}>Total</th></tr></thead>
                  <tbody>
                    {dash.data.recent_runs.map((r) => (
                      <tr key={r.run_id} className="hover:bg-slate-50">
                        <td className={td}>
                          <Link to={`/invoices/${r.invoice_id}`} className="font-medium text-indigo-700 hover:underline">{r.internal_ref}</Link>
                          <div className="max-w-[200px] truncate text-xs text-slate-500">{r.vendor ?? '—'}</div>
                        </td>
                        <td className={cx(td, 'whitespace-nowrap')}>
                          #{r.run_no} · {humanize(r.trigger)}
                          <div className="text-xs text-slate-500">{ago(r.finished_at)}</div>
                        </td>
                        <td className={td}>{r.outcome ? <OutcomeBadge outcome={r.outcome} /> : <span className="text-xs text-slate-500">{r.status}</span>}</td>
                        <td className={cx(td, 'whitespace-nowrap text-right tabular-nums')}>{inr(r.total)}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </Card>
            <Card title="Priority actions" subtitle="Open exceptions, highest priority first" className="lg:col-span-2">
              {dash.data.priority_actions.length === 0 ? (
                <Empty icon={<UserCheck className="h-8 w-8" />} title="Nothing waiting" />
              ) : (
                <ul className="divide-y divide-slate-100">
                  {dash.data.priority_actions.map((p) => (
                    <li key={p.invoice_id} className="flex items-center justify-between gap-3 py-2.5">
                      <div className="min-w-0">
                        <Link to={`/invoices/${p.invoice_id}`} className="text-sm font-medium text-indigo-700 hover:underline">{p.internal_ref}</Link>
                        <p className="truncate text-xs text-slate-500">{codeLabel(p.category)} · {roleLabel(p.assigned_role)}</p>
                      </div>
                      <div className="text-right">
                        <div className="text-sm tabular-nums">{inr(p.total, true)}</div>
                        <div className={cx('text-xs', p.priority === 'high' ? 'text-red-700' : 'text-slate-500')}>{p.priority}</div>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </div>
      )}
    </>
  )
}

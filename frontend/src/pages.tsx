import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { api } from './api'

function PageHeader({ title, subtitle }: { title: string; subtitle: string }) {
  return (
    <div className="mb-6">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      <p className="mt-1 text-sm text-slate-600">{subtitle}</p>
    </div>
  )
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-5">
      <h2 className="mb-3 text-sm font-semibold text-slate-700">{title}</h2>
      {children}
    </section>
  )
}

function Planned({ phase, items }: { phase: string; items: string[] }) {
  return (
    <Card title={`Planned — ${phase}`}>
      <ul className="list-disc space-y-1 pl-5 text-sm text-slate-600">
        {items.map((i) => (
          <li key={i}>{i}</li>
        ))}
      </ul>
    </Card>
  )
}

export function Dashboard() {
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 10000 })
  const meta = useQuery({ queryKey: ['meta'], queryFn: api.meta })
  return (
    <>
      <PageHeader title="Dashboard" subtitle="Processing history, status and outputs across runs." />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="System status">
          {health.isLoading && <p className="text-sm text-slate-500">Checking…</p>}
          {health.isError && <p className="text-sm text-red-700">API unreachable: {String(health.error)}</p>}
          {health.data && (
            <dl className="grid grid-cols-2 gap-y-2 text-sm">
              <dt className="text-slate-500">API</dt>
              <dd className={health.data.status === 'ok' ? 'text-emerald-700' : 'text-red-700'}>
                {health.data.status}
              </dd>
              <dt className="text-slate-500">Database</dt>
              <dd>{health.data.database ? 'connected' : 'unavailable'}</dd>
              <dt className="text-slate-500">Schema revision</dt>
              <dd className="font-mono">{health.data.schema_revision ?? '—'}</dd>
            </dl>
          )}
        </Card>
        <Card title="Processing pipeline">
          <ol className="space-y-1 text-sm">
            {meta.data?.stages.map((s, i) => (
              <li key={s.key} className="flex gap-3">
                <span className="w-5 text-right font-mono text-slate-400">{i + 1}</span>
                <span>{s.label}</span>
              </li>
            ))}
          </ol>
        </Card>
        <Planned
          phase="Phase 6"
          items={[
            'KPIs: invoices processed, touchless rate, in review, blocked, value awaiting authorisation',
            'Outcomes over time, top exception reasons, exceptions by vendor',
            'Recent runs and priority actions',
          ]}
        />
      </div>
    </>
  )
}

export function Invoices() {
  return (
    <>
      <PageHeader title="Invoices" subtitle="Intake, lifecycle status and live run view." />
      <Planned
        phase="Phases 5–6"
        items={[
          'Upload one or many PDFs; internal reference per invoice',
          'Live run view: stages stream as they execute, with evidence and timing',
          'Demo scenarios panel: download or submit sample PDFs through the same intake endpoint',
        ]}
      />
    </>
  )
}

export function ReviewQueue() {
  return (
    <>
      <PageHeader title="Review Queue" subtitle="Invoices awaiting authorisation, review or unblocking." />
      <Planned
        phase="Phases 5–6"
        items={[
          'Awaiting authorisation / Needs review / Blocked',
          'Approve within your limit, reject, escalate, correct fields and reprocess',
          'Reservation age and evidence crops for unverified fields',
        ]}
      />
    </>
  )
}

export function Procurement() {
  return (
    <>
      <PageHeader title="Procurement" subtitle="Vendors, purchase orders and goods receipts the rules run on." />
      <Planned
        phase="Phases 2 & 6"
        items={['Vendor master with aliases', 'POs with ordered / received / consumed / reserved / available', 'GRNs']}
      />
    </>
  )
}

export function Policies() {
  const policy = useQuery({ queryKey: ['policy'], queryFn: api.activePolicy })
  return (
    <>
      <PageHeader title="Policies" subtitle="Tolerances, severities and approval limits (versioned)." />
      <Card title={`Active policy — ${policy.data?.version ? `v${policy.data.version}` : policy.data?.source ?? '…'}`}>
        <pre className="overflow-x-auto rounded bg-slate-50 p-3 text-xs">
          {policy.data ? JSON.stringify(policy.data.config, null, 2) : 'Loading…'}
        </pre>
      </Card>
    </>
  )
}

export function AuditLog() {
  return (
    <>
      <PageHeader title="Audit Log" subtitle="Append-only record of every system and human action." />
      <Planned phase="Phases 5–6" items={['Filter by entity, actor and action', 'Before / after values']} />
    </>
  )
}

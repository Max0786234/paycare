import { useQuery } from '@tanstack/react-query'
import { Target } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api, type QueueItem } from '../lib/api'
import { codeLabel, inr, roleLabel } from '../lib/format'
import { useRole } from '../role'

type Metric = { label: string; value: string; sub?: string; to?: string }

function oldest(items: QueueItem[]): string {
  const h = Math.max(0, ...items.map((i) => i.age_hours ?? 0))
  if (!items.length) return '—'
  return h < 1 ? '< 1 h' : h < 48 ? `${Math.round(h)} h` : `${Math.round(h / 24)} d`
}

function topReason(items: QueueItem[]): string {
  const counts: Record<string, number> = {}
  items.forEach((i) => i.issue_codes.forEach((c) => { counts[c] = (counts[c] ?? 0) + 1 }))
  const top = Object.entries(counts).sort((a, b) => b[1] - a[1])[0]
  return top ? `${codeLabel(top[0])} (${top[1]})` : '—'
}

/** Role-specific work summary: what is waiting for you, how much it is worth, how old it is. */
export function RoleFocus() {
  const { role } = useRole()
  const auth = useQuery({ queryKey: ['queue', 'authorisation', role], queryFn: () => api.queue('authorisation'), refetchInterval: 10000 })
  const review = useQuery({ queryKey: ['queue', 'review', role], queryFn: () => api.queue('review'), refetchInterval: 10000 })
  const blocked = useQuery({ queryKey: ['queue', 'blocked', role], queryFn: () => api.queue('blocked'), refetchInterval: 10000 })
  const policy = useQuery({ queryKey: ['policy', 'active'], queryFn: api.activePolicy })
  if (!auth.data || !review.data || !blocked.data) return null

  const limit = (() => {
    const v = policy.data?.config.approval_limits?.[role]
    return v === null || v === undefined ? null : Number(v)
  })()
  const sum = (xs: QueueItem[]) => xs.reduce((s, i) => s + (i.total ? Number(i.total) : 0), 0)
  const A = auth.data.items, R = review.data.items, B = blocked.data.items
  const mine = (xs: QueueItem[]) => xs.filter((i) => i.assigned_to_me)
  const withinLimit = limit === null ? [] : A.filter((i) => i.total !== null && Number(i.total) <= limit)

  const metrics: Metric[] = {
    ap_executive: [
      { label: 'Needs review, assigned to AP', value: String(mine(R).length), sub: `oldest ${oldest(mine(R))}`, to: '/review' },
      { label: 'Ready, within your limit', value: String(withinLimit.length), sub: inr(sum(withinLimit), true), to: '/review' },
      { label: 'Blocked to close', value: String(B.length), sub: 'reject with a reason', to: '/review' },
      { label: 'Most common issue', value: topReason(R), sub: 'across invoices in review' },
    ],
    procurement: [
      { label: 'Exceptions assigned to Procurement', value: String(mine(R).length), sub: `oldest ${oldest(mine(R))}`, to: '/review' },
      { label: 'GST checks requested', value: String([...A, ...R, ...B].filter((i) => i.gst_verification_requested).length), sub: 'verify on the GST portal', to: '/review' },
      { label: 'Most common issue', value: topReason(mine(R)), sub: 'in your exceptions' },
      { label: 'Held quantity ageing', value: oldest(R.filter((i) => i.reservation_age_hours !== null)), sub: 'goods reserved by invoices in review', to: '/procurement' },
    ],
    finance_manager: [
      { label: 'Awaiting your authorisation', value: String(mine(A).length), sub: inr(sum(mine(A)), true), to: '/review' },
      { label: 'Oldest waiting', value: oldest(mine(A)), sub: 'since received' },
      { label: 'In review (override possible)', value: String(R.length), sub: 'needs a written justification', to: '/review' },
      { label: 'Blocked (never approvable)', value: String(B.length), sub: inr(sum(B), true), to: '/review' },
    ],
    admin: [
      { label: 'Open exceptions', value: String(R.length + B.length), sub: `${R.length} review · ${B.length} blocked`, to: '/review' },
      { label: 'Most common issue', value: topReason([...R, ...B]), sub: 'a candidate for a policy review', to: '/policies' },
      { label: 'Awaiting authorisation', value: String(A.length), sub: inr(sum(A), true) },
      { label: 'Your approval authority', value: 'None', sub: 'segregation of duties' },
    ],
  }[role] ?? []

  return (
    <section className="mb-5 rounded-xl border border-slate-200 bg-white">
      <div className="flex items-center gap-2 border-b border-slate-100 px-4 py-2.5">
        <Target className="h-4 w-4 text-indigo-600" />
        <h3 className="text-sm font-semibold text-slate-900">Your focus · {roleLabel(role)}</h3>
        {limit !== null && <span className="ml-auto text-xs text-slate-500">Approval limit {inr(limit, true)}</span>}
      </div>
      <div className="grid grid-cols-2 gap-px bg-slate-100 md:grid-cols-4">
        {metrics.map((m) => {
          const body = (
            <>
              <div className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{m.label}</div>
              <div className="mt-0.5 truncate text-lg font-semibold tabular-nums text-slate-900" title={m.value}>{m.value}</div>
              {m.sub && <div className="text-xs text-slate-500">{m.sub}</div>}
            </>
          )
          return m.to
            ? <Link key={m.label} to={m.to} className="bg-white px-4 py-3 hover:bg-slate-50">{body}</Link>
            : <div key={m.label} className="bg-white px-4 py-3">{body}</div>
        })}
      </div>
    </section>
  )
}

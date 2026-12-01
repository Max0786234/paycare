import { useQuery } from '@tanstack/react-query'
import { ClipboardCheck, FileText, LayoutDashboard, ScrollText, SlidersHorizontal, Truck } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'
import { api } from './lib/api'
import { ROLES, useRole } from './role'

const NAV = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/invoices', label: 'Invoices', icon: FileText },
  { to: '/review', label: 'Review Queue', icon: ClipboardCheck, badge: true },
  { to: '/procurement', label: 'Procurement', icon: Truck },
  { to: '/policies', label: 'Policies', icon: SlidersHorizontal },
  { to: '/audit', label: 'Audit Log', icon: ScrollText },
]

export default function Layout() {
  const { role, setRole } = useRole()
  const counts = useQuery({ queryKey: ['queue', 'counts', role], queryFn: () => api.queue('authorisation'), refetchInterval: 10000 })
  const open = counts.data ? counts.data.counts.authorisation + counts.data.counts.review + counts.data.counts.blocked : 0
  const person = ROLES.find((r) => r.key === role)
  return (
    <div className="min-h-screen md:flex">
      <aside className="border-b border-slate-200 bg-white md:sticky md:top-0 md:h-screen md:w-60 md:shrink-0 md:border-b-0 md:border-r">
        <div className="flex items-center gap-2 px-5 py-4">
          <div className="grid h-8 w-8 place-items-center rounded-lg bg-indigo-600 text-sm font-bold text-white">P</div>
          <div>
            <div className="text-base font-semibold tracking-tight text-slate-900">PayCare</div>
            <div className="text-[11px] text-slate-500">Accounts payable automation</div>
          </div>
        </div>
        <nav className="flex gap-1 overflow-x-auto px-3 pb-3 md:flex-col md:pb-0">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.to === '/'}
              className={({ isActive }) =>
                `flex items-center gap-2.5 whitespace-nowrap rounded-lg px-3 py-2 text-sm ${
                  isActive ? 'bg-indigo-50 font-medium text-indigo-700' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`
              }
            >
              <n.icon className="h-4 w-4" />
              <span className="flex-1">{n.label}</span>
              {n.badge && open > 0 && <span className="rounded-full bg-slate-200 px-1.5 text-xs text-slate-700">{open}</span>}
            </NavLink>
          ))}
        </nav>
        <div className="hidden px-5 pt-6 text-[11px] leading-relaxed text-slate-400 md:block">
          AI extracts and interprets. Deterministic rules validate and decide. People handle exceptions and authorise.
        </div>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="flex flex-wrap items-center justify-end gap-2 border-b border-slate-200 bg-white px-4 py-2.5 md:px-8">
          <label htmlFor="role" className="text-xs text-slate-500">Acting as (demo role)</label>
          <select id="role" value={role} onChange={(e) => setRole(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-sm">
            {ROLES.map((r) => <option key={r.key} value={r.key}>{r.person} — {r.label}</option>)}
          </select>
          {person && <span className="sr-only">Signed in as {person.person}</span>}
        </header>
        <main className="mx-auto max-w-[1500px] px-4 py-6 md:px-8">
          <Outlet />
        </main>
      </div>
    </div>
  )
}

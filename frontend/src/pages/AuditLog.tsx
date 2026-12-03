import { useQuery } from '@tanstack/react-query'
import { PageGuide } from '../components/PageGuide'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { Fragment, useState } from 'react'
import { Link } from 'react-router-dom'
import { Card, cx, ErrorNote, Input, PageHeader, Spinner, Table, td, th } from '../components/ui'
import { api } from '../lib/api'
import { dateTime, humanize } from '../lib/format'

export default function AuditLog() {
  const [entity, setEntity] = useState('')
  const [action, setAction] = useState('')
  const [open, setOpen] = useState<number | null>(null)
  const q = useQuery({ queryKey: ['audit', entity, action], queryFn: () => api.audit({ entity_type: entity || undefined, action: action || undefined }), refetchInterval: 5000 })
  return (
    <>
      <PageHeader title="Audit log" subtitle="Append-only record of every system and human action (enforced by the database)." />
      <PageGuide page="audit" />
      <Card pad={false}>
        <div className="flex flex-wrap gap-2 px-5 py-3">
          <select value={entity} onChange={(e) => setEntity(e.target.value)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
            <option value="">All entities</option>
            {['invoice', 'policy', 'job', 'environment', 'vendor', 'export'].map((e) => <option key={e} value={e}>{humanize(e)}</option>)}
          </select>
          <Input placeholder="Action (e.g. approved)" value={action} onChange={(e) => setAction(e.target.value)} className="max-w-xs" />
          {q.data && <span className="self-center text-xs text-slate-500">{q.data.total} entries</span>}
        </div>
        {q.isLoading ? <div className="px-5"><Spinner /></div> : <ErrorNote error={q.error} />}
        {q.data && (
          <Table>
            <thead><tr><th className={th} /><th className={th}>When</th><th className={th}>Actor</th><th className={th}>Action</th><th className={th}>Entity</th></tr></thead>
            <tbody>
              {q.data.items.map((a) => (
                <Fragment key={a.id}>
                  <tr className="cursor-pointer hover:bg-slate-50" onClick={() => setOpen(open === a.id ? null : a.id)}>
                    <td className={cx(td, 'w-6')}>{open === a.id ? <ChevronDown className="h-4 w-4 text-slate-400" /> : <ChevronRight className="h-4 w-4 text-slate-400" />}</td>
                    <td className={cx(td, 'whitespace-nowrap text-slate-600')}>{dateTime(a.at)}</td>
                    <td className={cx(td, 'whitespace-nowrap')}>{a.actor}</td>
                    <td className={td}>{humanize(a.action)}</td>
                    <td className={td}>
                      {a.entity_type === 'invoice' && a.entity_id
                        ? <Link onClick={(e) => e.stopPropagation()} to={`/invoices/${a.entity_id}`} className="text-indigo-700 hover:underline">Invoice #{a.entity_id}</Link>
                        : `${humanize(a.entity_type)}${a.entity_id ? ` #${a.entity_id}` : ''}`}
                    </td>
                  </tr>
                  {open === a.id && (
                    <tr>
                      <td />
                      <td colSpan={4} className="border-b border-slate-100 px-4 pb-3">
                        <div className="grid gap-3 md:grid-cols-2">
                          {(['before', 'after'] as const).map((k) => (
                            <div key={k}>
                              <div className="text-xs font-medium text-slate-500">{humanize(k)}</div>
                              <pre className="mt-1 max-h-64 overflow-auto rounded bg-slate-50 p-2 text-xs">{a[k] ? JSON.stringify(a[k], null, 2) : '—'}</pre>
                            </div>
                          ))}
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </>
  )
}

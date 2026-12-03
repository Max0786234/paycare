import { useQuery } from '@tanstack/react-query'
import { PageGuide } from '../components/PageGuide'
import { CheckCheck } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Pill } from '../components/status'
import { Card, cx, Empty, ErrorNote, num, PageHeader, Spinner, Table, Tabs, td, th } from '../components/ui'
import { api } from '../lib/api'
import { codeLabel, inr, roleLabel } from '../lib/format'
import { useRole } from '../role'

type Tab = 'authorisation' | 'review' | 'blocked'

function hours(h: number | null) {
  if (h === null) return '—'
  return h < 1 ? '< 1 h' : h < 48 ? `${Math.round(h)} h` : `${Math.round(h / 24)} d`
}

export default function ReviewQueue() {
  const [tab, setTab] = useState<Tab>('authorisation')
  const { role } = useRole()
  const q = useQuery({ queryKey: ['queue', tab, role], queryFn: () => api.queue(tab), refetchInterval: 5000 })
  const counts = q.data?.counts
  return (
    <>
      <PageHeader title="Review queue" subtitle="One worklist for authorisations and exceptions. Approval limits are enforced by the server for your role." />
      <PageGuide page="review" />
      <Card pad={false}>
        <div className="px-5 pt-3">
          <Tabs value={tab} onChange={setTab} tabs={[
            { key: 'authorisation', label: 'Awaiting authorisation', count: counts?.authorisation },
            { key: 'review', label: 'Needs review', count: counts?.review },
            { key: 'blocked', label: 'Blocked', count: counts?.blocked },
          ]} />
        </div>
        {q.isLoading ? <div className="px-5"><Spinner /></div> : q.error ? <div className="p-5"><ErrorNote error={q.error} /></div> :
          !q.data?.items.length ? <Empty icon={<CheckCheck className="h-10 w-10" />} title="Queue is empty" /> : (
            <Table>
              <thead>
                <tr>
                  <th className={th}>Invoice</th>
                  <th className={th}>Why it is here</th>
                  <th className={cx(th, 'text-right')}>Amount</th>
                  <th className={th}>Assigned</th>
                  <th className={cx(th, 'text-right')}>Age</th>
                  <th className={cx(th, 'text-right')}>Qty held for</th>
                </tr>
              </thead>
              <tbody>
                {q.data.items.map((i) => (
                  <tr key={i.id} className={cx('hover:bg-slate-50', i.assigned_to_me && 'bg-indigo-50/40')}>
                    <td className={td}>
                      <Link to={`/invoices/${i.id}`} className="font-medium text-indigo-700 hover:underline">{i.internal_ref}</Link>
                      <div className="max-w-[220px] truncate text-xs text-slate-500">{i.vendor_name ?? '—'} · {i.invoice_number ?? '—'}</div>
                    </td>
                    <td className={cx(td, 'max-w-[420px]')}>
                      {tab === 'authorisation' ? (
                        <span className="text-sm text-slate-600">{i.headline}</span>
                      ) : (
                        <>
                          <div className="mb-1 flex flex-wrap gap-1">
                            {i.issue_codes.map((c) => <Pill key={c} tone={tab === 'blocked' ? 'bad' : 'warn'}>{codeLabel(c)}</Pill>)}
                          </div>
                          <p className="line-clamp-2 text-xs text-slate-600">{i.primary_reason}</p>
                        </>
                      )}
                    </td>
                    <td className={cx(td, num)}>{inr(i.total)}</td>
                    <td className={cx(td, 'whitespace-nowrap')}>
                      {roleLabel(i.review_item?.assigned_role)}
                      {i.assigned_to_me && <div className="text-xs text-indigo-700">You</div>}
                      {i.gst_verification_requested && <div className="mt-1"><Pill tone="info">GST check requested</Pill></div>}
                      {i.review_item?.status === 'info_requested' && <div className="text-xs text-slate-500">Info requested</div>}
                      {i.comment_count > 0 && <div className="text-xs text-slate-500">{i.comment_count === 1 ? '1 comment' : `${i.comment_count} comments`}</div>}
                    </td>
                    <td className={cx(td, num, 'text-slate-500')}>{hours(i.age_hours)}</td>
                    <td className={cx(td, num, 'text-slate-500')}>{hours(i.reservation_age_hours)}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
      </Card>
      <p className="mt-3 text-xs text-slate-500">
        “Qty held for” shows how long this invoice has been reserving PO quantities; held quantities count against other invoices until it is approved or rejected.
      </p>
    </>
  )
}

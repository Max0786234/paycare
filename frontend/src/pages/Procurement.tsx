import { useQuery } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { GstModal, GstStatus } from '../components/Gst'
import { PageGuide } from '../components/PageGuide'
import { InvoiceStatusBadge, Pill } from '../components/status'
import { Button, Card, cx, ErrorNote, Input, Modal, Mono, num, PageHeader, Spinner, Table, Tabs, td, th } from '../components/ui'
import { useRole } from '../role'
import { api } from '../lib/api'
import { dateShort, inr, qty } from '../lib/format'

type Tab = 'pos' | 'vendors' | 'grns'

export default function Procurement() {
  const [tab, setTab] = useState<Tab>('pos')
  return (
    <>
      <PageHeader title="Procurement" subtitle="The master data the rules run on: vendors, purchase orders and goods receipts." />
      <PageGuide page="procurement" />
      <Card pad={false}>
        <div className="px-5 pt-3">
          <Tabs value={tab} onChange={setTab} tabs={[
            { key: 'pos', label: 'Purchase orders' }, { key: 'vendors', label: 'Vendors' }, { key: 'grns', label: 'Goods receipts' },
          ]} />
        </div>
        {tab === 'pos' && <POs />}
        {tab === 'vendors' && <Vendors />}
        {tab === 'grns' && <GRNs />}
      </Card>
    </>
  )
}

function statusPill(s: string) {
  return <Pill tone={s === 'open' || s === 'active' ? 'good' : s === 'blocked' || s === 'cancelled' ? 'bad' : 'neutral'}>{s}</Pill>
}

function POs() {
  const [q, setQ] = useState('')
  const [sel, setSel] = useState<string | null>(null)
  const list = useQuery({ queryKey: ['pos', q], queryFn: () => api.purchaseOrders(q || undefined) })
  return (
    <>
      <div className="relative max-w-xs px-5 py-3">
        <Search className="pointer-events-none absolute left-7.5 top-5 h-4 w-4 text-slate-400" />
        <Input placeholder="Search PO or vendor" value={q} onChange={(e) => setQ(e.target.value)} className="pl-8" />
      </div>
      {list.isLoading ? <div className="px-5"><Spinner /></div> : <ErrorNote error={list.error} />}
      {list.data && (
        <Table>
          <thead><tr>
            <th className={th}>PO</th><th className={th}>Vendor</th><th className={th}>Date</th><th className={th}>Status</th>
            <th className={th}>Match</th><th className={cx(th, 'text-right')}>Total</th><th className={cx(th, 'text-right')}>Ordered</th>
            <th className={cx(th, 'text-right')}>Received</th><th className={cx(th, 'text-right')}>Invoiced</th><th className={cx(th, 'text-right')}>Held</th>
          </tr></thead>
          <tbody>
            {list.data.map((p) => (
              <tr key={p.po_number} className="cursor-pointer hover:bg-slate-50" onClick={() => setSel(p.po_number)}>
                <td className={cx(td, 'font-medium text-indigo-700')}>{p.po_number}</td>
                <td className={td}>{p.vendor_name}</td>
                <td className={cx(td, 'whitespace-nowrap')}>{dateShort(p.po_date)}</td>
                <td className={td}>{statusPill(p.status)}</td>
                <td className={td}>{p.requires_grn ? '3-way' : '2-way'}</td>
                <td className={cx(td, num)}>{inr(p.total)}</td>
                <td className={cx(td, num)}>{qty(p.qty_ordered)}</td>
                <td className={cx(td, num)}>{qty(p.qty_received)}</td>
                <td className={cx(td, num)}>{qty(p.qty_invoiced)}</td>
                <td className={cx(td, num)}>{qty(p.qty_reserved)}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      <PODetail number={sel} onClose={() => setSel(null)} />
    </>
  )
}

function PODetail({ number, onClose }: { number: string | null; onClose: () => void }) {
  const po = useQuery({ queryKey: ['po', number], queryFn: () => api.purchaseOrder(number as string), enabled: !!number })
  const d = po.data
  return (
    <Modal open={!!number} onClose={onClose} title={number ?? ''} wide>
      {!d ? <Spinner /> : (
        <div className="space-y-5">
          <p className="text-sm text-slate-600">{d.vendor.name} ({d.vendor.code}) · {dateShort(d.po_date)} · {statusPill(d.status)} · {d.requires_grn ? 'Goods receipt required' : 'No goods receipt required'}</p>
          <POUtilisation lines={d.lines} />
          <Table>
            <thead><tr>
              <th className={th}>#</th><th className={th}>Item</th><th className={cx(th, 'text-right')}>Price</th>
              <th className={cx(th, 'text-right')}>Ordered</th><th className={cx(th, 'text-right')}>Received</th>
              <th className={cx(th, 'text-right')}>Invoiced</th><th className={cx(th, 'text-right')}>Held</th><th className={cx(th, 'text-right')}>Available</th>
            </tr></thead>
            <tbody>
              {d.lines.map((l: any) => (
                <tr key={l.line_no}>
                  <td className={td}>{l.line_no}</td>
                  <td className={td}>{l.description}<div className="text-xs text-slate-500"><Mono>{l.item_code}</Mono> · GST {Number(l.tax_rate)}%</div></td>
                  <td className={cx(td, num)}>{inr(l.unit_price)}</td>
                  <td className={cx(td, num)}>{qty(l.qty_ordered)} {l.uom}</td>
                  <td className={cx(td, num)}>{String(l.requires_grn) === 'true' ? qty(l.qty_received) : 'n/a'}</td>
                  <td className={cx(td, num)}>{qty(l.qty_consumed)}</td>
                  <td className={cx(td, num)}>{qty(l.qty_reserved)}</td>
                  <td className={cx(td, num, Number(l.qty_available) < 0 && 'font-semibold text-red-700')}>{qty(l.qty_available)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
          <div>
            <h4 className="mb-1 text-sm font-semibold text-slate-800">Goods receipts</h4>
            {d.goods_receipts.length === 0 ? <p className="text-sm text-slate-500">None recorded.</p> : (
              <ul className="text-sm text-slate-700">{d.goods_receipts.map((g: any) => (
                <li key={g.grn_number}>{g.grn_number} · {dateShort(g.received_date)} · {g.lines.map((l: any) => `line ${l.po_line_no}: ${qty(l.qty_received)}`).join(', ')}</li>
              ))}</ul>
            )}
          </div>
          <div>
            <h4 className="mb-1 text-sm font-semibold text-slate-800">Invoices against this PO</h4>
            {d.invoices.length === 0 ? <p className="text-sm text-slate-500">None yet.</p> : (
              <ul className="space-y-1 text-sm">{d.invoices.map((i: any) => (
                <li key={i.id} className="flex items-center gap-2">
                  <Link className="text-indigo-700 hover:underline" to={`/invoices/${i.id}`}>{i.internal_ref}</Link> {i.invoice_number} · {inr(i.total)} <InvoiceStatusBadge status={i.status} />
                </li>
              ))}</ul>
            )}
          </div>
        </div>
      )}
    </Modal>
  )
}

function Vendors() {
  const v = useQuery({ queryKey: ['vendors'], queryFn: api.vendors })
  const { role } = useRole()
  const [gstFor, setGstFor] = useState<number | null>(null)
  if (v.isLoading) return <div className="px-5"><Spinner /></div>
  if (v.error) return <div className="p-5"><ErrorNote error={v.error} /></div>
  const isProcurement = role === 'procurement'
  return (
    <>
      <p className="px-5 pt-3 text-xs text-slate-500">
        GST registration is checked manually by Procurement on the official GST portal; PayCare calls no registry API.
        {isProcurement ? ' Use “Verify” to record a check.' : ' Only Procurement can record checks.'}
      </p>
      <Table>
        <thead><tr>
          <th className={th}>Code</th><th className={th}>Legal name</th><th className={th}>GSTIN</th><th className={th}>State</th>
          <th className={th}>Status</th><th className={th}>GST registration</th><th className={th}>Aliases</th>
          <th className={cx(th, 'text-right')}>POs</th><th className={cx(th, 'text-right')}>Invoices</th>
        </tr></thead>
        <tbody>
          {v.data?.map((x) => (
            <tr key={x.id}>
              <td className={td}><Mono>{x.code}</Mono></td>
              <td className={td}>{x.legal_name}</td>
              <td className={td}><span title={x.gstin_note}><Mono>{x.gstin}</Mono></span></td>
              <td className={td}>{x.state_code}</td>
              <td className={td}>{statusPill(x.status)}</td>
              <td className={td}>
                <div className="flex flex-wrap items-center gap-1.5">
                  <GstStatus s={x.gst} />
                  {x.gst?.request_open && <Pill tone="info">requested</Pill>}
                  {x.gstin && (isProcurement || x.gst?.history_count > 0) && (
                    <Button size="sm" variant={isProcurement ? 'secondary' : 'ghost'} onClick={() => setGstFor(x.id)}>
                      {isProcurement ? 'Verify' : 'History'}
                    </Button>
                  )}
                </div>
              </td>
              <td className={cx(td, 'text-xs text-slate-500')}>{x.aliases.join(', ') || '—'}</td>
              <td className={cx(td, num)}>{x.po_count}</td>
              <td className={cx(td, num)}>{x.invoice_count}</td>
            </tr>
          ))}
        </tbody>
      </Table>
      {gstFor !== null && <GstModal vendorId={gstFor} open onClose={() => setGstFor(null)} canRecord={isProcurement} />}
    </>
  )
}

function GRNs() {
  const g = useQuery({ queryKey: ['grns'], queryFn: api.goodsReceipts })
  const [q, setQ] = useState('')
  if (g.isLoading) return <div className="px-5"><Spinner /></div>
  if (g.error) return <div className="p-5"><ErrorNote error={g.error} /></div>
  const rows = (g.data ?? []).filter((x) => !q || `${x.grn_number} ${x.po_number} ${x.vendor_name}`.toLowerCase().includes(q.toLowerCase()))
  return (
    <>
      <div className="relative max-w-xs px-5 py-3">
        <Search className="pointer-events-none absolute left-7.5 top-5 h-4 w-4 text-slate-400" />
        <Input placeholder="Search GRN, PO or vendor" value={q} onChange={(e) => setQ(e.target.value)} className="pl-8" />
      </div>
      {rows.length === 0 ? <p className="px-5 pb-5 text-sm text-slate-500">No goods receipts match.</p> : (
        <Table>
          <thead><tr><th className={th}>GRN</th><th className={th}>PO</th><th className={th}>Vendor</th><th className={th}>Received</th>
            <th className={cx(th, 'text-right')}>Qty received</th><th className={cx(th, 'text-right')}>Rejected</th></tr></thead>
          <tbody>
            {rows.map((x) => (
              <tr key={x.grn_number}>
                <td className={td}><Mono>{x.grn_number}</Mono></td><td className={td}>{x.po_number}</td><td className={td}>{x.vendor_name}</td>
                <td className={td}>{dateShort(x.received_date)}</td><td className={cx(td, num)}>{qty(x.qty_received)}</td>
                <td className={cx(td, num, Number(x.qty_rejected) > 0 && 'font-medium text-amber-800')}>{qty(x.qty_rejected)}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </>
  )
}

/** PO utilisation for procurement / finance analysis: what was ordered, delivered, billed, held and still open. */
function POUtilisation({ lines }: { lines: any[] }) {
  const n = (v: unknown) => Number(v ?? 0)
  const value = (key: string) => lines.reduce((s, l) => s + n(l[key]) * n(l.unit_price), 0)
  const ordered = value('qty_ordered')
  const grnLines = lines.filter((l) => String(l.requires_grn) === 'true')
  const received = grnLines.reduce((s, l) => s + n(l.qty_received) * n(l.unit_price), 0)
  const grnOrdered = grnLines.reduce((s, l) => s + n(l.qty_ordered) * n(l.unit_price), 0)
  const invoiced = value('qty_consumed')
  const held = value('qty_reserved')
  const open = Math.max(0, ordered - invoiced - held)
  const pct = (a: number, b: number) => (b > 0 ? `${Math.round((a / b) * 100)}%` : '—')
  const flags: string[] = []
  lines.forEach((l) => {
    if (n(l.qty_available) < 0) flags.push(`Line ${l.line_no}: invoices claim ${qty(String(-n(l.qty_available)))} more than was received.`)
    if (String(l.requires_grn) === 'true' && n(l.qty_received) < n(l.qty_ordered)) flags.push(`Line ${l.line_no}: ${qty(String(n(l.qty_ordered) - n(l.qty_received)))} of ${qty(l.qty_ordered)} not yet delivered.`)
  })
  const tiles: [string, string, string][] = [
    ['Ordered value', inr(ordered, true), 'pre-tax, at PO prices'],
    ['Delivered', grnLines.length ? pct(received, grnOrdered) : 'n/a', grnLines.length ? `${inr(received, true)} received` : 'services: no goods receipt'],
    ['Invoiced (approved)', pct(invoiced, ordered), inr(invoiced, true)],
    ['Held by invoices in review', inr(held, true), 'reserved, not yet approved'],
    ['Open to invoice', inr(open, true), 'ordered − invoiced − held'],
  ]
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        {tiles.map(([k, v, s]) => (
          <div key={k} className="rounded-lg border border-slate-200 px-3 py-2">
            <div className="text-[11px] uppercase tracking-wide text-slate-500">{k}</div>
            <div className="text-base font-semibold tabular-nums text-slate-900">{v}</div>
            <div className="text-[11px] text-slate-500">{s}</div>
          </div>
        ))}
      </div>
      {flags.length > 0 && (
        <ul className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900 ring-1 ring-amber-200">{flags.map((f) => <li key={f}>⚠ {f}</li>)}</ul>
      )}
    </div>
  )
}

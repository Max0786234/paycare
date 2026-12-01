import { ExternalLink } from 'lucide-react'
import { useState } from 'react'
import type { Evidence } from '../../lib/api'
import { fieldLabel } from '../../lib/format'
import { isVerified } from '../status'
import { cx } from '../ui'

/** Page image with evidence regions overlaid (bbox normalised 0–1000). */
export function DocumentViewer({ invoiceId, pages, evidence, selected, onSelect }: {
  invoiceId: number; pages: number; evidence: Evidence[]; selected: string | null; onSelect: (p: string | null) => void
}) {
  const [failed, setFailed] = useState<Record<number, boolean>>({})
  const boxes = evidence.filter((e) => e.bbox && e.page_no)
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-xs text-slate-500">Highlighted regions show where each critical value was located.</p>
        <a href={`/api/invoices/${invoiceId}/document`} target="_blank" rel="noreferrer"
           className="inline-flex items-center gap-1 text-xs font-medium text-indigo-700 hover:underline">
          Original PDF <ExternalLink className="h-3 w-3" />
        </a>
      </div>
      {Array.from({ length: Math.max(pages, 1) }, (_, i) => i + 1).map((p) => (
        <div key={p} className="relative overflow-hidden rounded-lg border border-slate-200 bg-slate-100">
          {failed[p] ? (
            <div className="p-8 text-center text-sm text-slate-500">Page image not available yet.</div>
          ) : (
            <img src={`/api/invoices/${invoiceId}/pages/${p}`} alt={`Invoice page ${p}`} className="block w-full"
                 onError={() => setFailed((f) => ({ ...f, [p]: true }))} />
          )}
          {!failed[p] && boxes.filter((e) => e.page_no === p).map((e) => {
            const [x0, y0, x1, y1] = e.bbox as number[]
            const ok = isVerified(e.level)
            const active = selected === e.field_path
            return (
              <button
                key={e.id}
                type="button"
                title={`${fieldLabel(e.field_path)}: ${e.value ?? '—'}`}
                onMouseEnter={() => onSelect(e.field_path)}
                onMouseLeave={() => onSelect(null)}
                className={cx(
                  'absolute rounded-sm border-2 transition-colors',
                  ok ? 'border-emerald-500/80' : 'border-amber-500/90',
                  active ? (ok ? 'bg-emerald-400/25' : 'bg-amber-400/30') : 'bg-transparent',
                )}
                style={{ left: `${x0 / 10 - 0.4}%`, top: `${y0 / 10 - 0.3}%`, width: `${(x1 - x0) / 10 + 0.8}%`, height: `${(y1 - y0) / 10 + 0.6}%` }}
              />
            )
          })}
        </div>
      ))}
    </div>
  )
}

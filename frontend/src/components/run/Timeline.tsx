import { ChevronDown, ChevronRight } from 'lucide-react'
import { useState } from 'react'
import type { Step } from '../../lib/api'
import { humanize, ms, roleLabel } from '../../lib/format'
import { CheckBadge, LevelBadge, StepIcon } from '../status'
import { cx, Mono } from '../ui'

function StageFacts({ step }: { step: Step }) {
  const o = step.output ?? {}
  const facts: [string, React.ReactNode][] = []
  switch (step.stage_key) {
    case 'intake':
      if (step.input_summary?.filename) facts.push(['File', String(step.input_summary.filename)])
      if (o.sha256) facts.push(['SHA-256', <Mono key="s">{String(o.sha256).slice(0, 16)}…</Mono>])
      break
    case 'document':
      if (o.pages) facts.push(['Pages', o.pages])
      if (o.method) facts.push(['Route', o.method === 'text' ? 'Text layer → text extraction' : 'Scanned → vision + OCR check'])
      break
    case 'extraction':
      if (o.model) facts.push(['Model', <Mono key="m">{o.model}</Mono>])
      if (o.provider) facts.push(['Provider', o.provider])
      if (o.from_cache !== undefined) facts.push(['Source', o.from_cache ? 'Cached result (same file, model and prompt)' : 'Live model call'])
      if (o.latency_ms !== undefined) facts.push(['Model latency', ms(o.latency_ms)])
      if (o.human_corrections_applied?.length) facts.push(['Human corrections', o.human_corrections_applied.join(', ')])
      break
    case 'evidence':
      if (o.levels)
        facts.push(['Evidence', (
          <span key="l" className="flex flex-wrap gap-1">
            {Object.entries(o.levels as Record<string, number>).map(([lv, n]) => (
              <span key={lv} className="inline-flex items-center gap-1"><LevelBadge level={lv} /> × {n}</span>
            ))}
          </span>
        )])
      if (o.ocr_used !== undefined) facts.push(['Independent OCR', o.ocr_used ? 'Used' : 'Not used'])
      break
    case 'decision':
      if (o.routed_to_role) facts.push(['Routed to', roleLabel(o.routed_to_role)])
      if (o.recommended_action) facts.push(['Recommended action', o.recommended_action])
      break
  }
  if (!facts.length) return null
  return (
    <dl className="grid gap-x-6 gap-y-1.5 text-xs sm:grid-cols-[max-content_1fr]">
      {facts.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-slate-500">{k}</dt>
          <dd className="min-w-0 text-slate-800">{v}</dd>
        </div>
      ))}
    </dl>
  )
}

export function Timeline({ steps, live }: { steps: Step[]; live?: boolean }) {
  const [open, setOpen] = useState<Record<string, boolean>>({})
  return (
    <ol className="relative">
      {steps.map((s, i) => {
        const issues = s.checks.filter((c) => c.status === 'FAIL' || c.status === 'WARN')
        const expandable = s.status !== 'pending'
        const isOpen = open[s.stage_key] ?? (s.status === 'fail' || s.status === 'warn')
        return (
          <li key={s.stage_key} className="relative pb-1 pl-9">
            {i < steps.length - 1 && (
              <span className={cx('absolute left-[9px] top-6 h-[calc(100%-12px)] w-px', s.status === 'pending' ? 'bg-slate-200' : 'bg-slate-300')} aria-hidden />
            )}
            <span className="absolute left-0 top-1.5"><StepIcon status={s.status} /></span>
            <button
              type="button"
              disabled={!expandable}
              onClick={() => setOpen((p) => ({ ...p, [s.stage_key]: !isOpen }))}
              className={cx('flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left', expandable && 'hover:bg-slate-50')}
            >
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <span className={cx('text-sm font-medium', s.status === 'pending' ? 'text-slate-400' : 'text-slate-900')}>
                    {s.seq}. {s.label}
                  </span>
                  {s.duration_ms != null && s.status !== 'pending' && (
                    <span className="text-xs tabular-nums text-slate-400">{ms(s.duration_ms)}</span>
                  )}
                  {issues.length > 0 && <span className="text-xs text-slate-500">· {issues.length} finding{issues.length > 1 ? 's' : ''}</span>}
                </div>
                {s.output?.summary && <p className="mt-0.5 text-sm text-slate-600">{s.output.summary}</p>}
                {s.status === 'running' && <p className="mt-0.5 text-sm text-indigo-700">Running…</p>}
                {s.error && <p className="mt-0.5 text-sm text-red-700">{s.error}</p>}
              </div>
              {expandable && !live && (isOpen ? <ChevronDown className="mt-1 h-4 w-4 text-slate-400" /> : <ChevronRight className="mt-1 h-4 w-4 text-slate-400" />)}
            </button>
            {isOpen && expandable && !live && (
              <div className="mb-3 ml-2 mt-1 space-y-3 rounded-lg border border-slate-100 bg-slate-50/60 p-3">
                <StageFacts step={s} />
                {s.warnings && s.warnings.length > 0 && (
                  <ul className="list-disc pl-5 text-xs text-amber-800">{s.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
                )}
                {s.checks.length > 0 && (
                  <ul className="space-y-2">
                    {s.checks.map((c, j) => (
                      <li key={c.id ?? j} className="flex gap-2 text-sm">
                        <span className="pt-0.5"><CheckBadge status={c.status} severity={c.severity} /></span>
                        <div className="min-w-0">
                          <span className="font-mono text-[11px] text-slate-500">{c.code}</span>
                          <p className="text-slate-700">{c.message}</p>
                          {(c.expected || c.actual) && c.status !== 'PASS' && (
                            <p className="mt-0.5 text-xs text-slate-500">
                              {c.expected && <>Expected <Mono>{c.expected}</Mono> </>}
                              {c.actual && <>· found <Mono>{c.actual}</Mono></>}
                              {c.variance && <> · variance <Mono>{c.variance}</Mono></>}
                            </p>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
                {s.checks.length === 0 && !s.output?.summary && <p className="text-xs text-slate-500">{humanize(s.status)}</p>}
              </div>
            )}
          </li>
        )
      })}
    </ol>
  )
}

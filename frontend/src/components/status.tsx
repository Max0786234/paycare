import {
  AlertTriangle, Ban, CheckCircle2, Circle, CircleDashed, CircleSlash, Clock, FileSearch, Info, Loader2, ShieldCheck,
  ShieldQuestion, ThumbsDown, UserCheck, XCircle,
} from 'lucide-react'
import type { ReactNode } from 'react'
import type { InvoiceStatus, Outcome, StepStatus } from '../lib/api'
import { cx } from './ui'

// Status colours are reserved for state and always paired with an icon + label.
const TONE = {
  good: 'bg-emerald-50 text-emerald-800 ring-emerald-600/20',
  warn: 'bg-amber-50 text-amber-900 ring-amber-600/25',
  bad: 'bg-red-50 text-red-800 ring-red-600/20',
  info: 'bg-sky-50 text-sky-800 ring-sky-600/20',
  neutral: 'bg-slate-100 text-slate-700 ring-slate-500/20',
  done: 'bg-indigo-50 text-indigo-800 ring-indigo-600/20',
} as const

export function Pill({ tone, icon, children, className }: { tone: keyof typeof TONE; icon?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <span className={cx('inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset', TONE[tone], className)}>
      {icon}
      {children}
    </span>
  )
}

const ic = 'h-3.5 w-3.5'

export function OutcomeBadge({ outcome, large }: { outcome: Outcome | null | undefined; large?: boolean }) {
  if (!outcome) return <Pill tone="neutral">—</Pill>
  const cls = large ? 'px-3 py-1 text-sm' : ''
  if (outcome === 'APPROVED_FOR_AUTHORISATION')
    return <Pill tone="good" className={cls} icon={<CheckCircle2 className={ic} />}>Ready for authorisation</Pill>
  if (outcome === 'REVIEW_REQUIRED')
    return <Pill tone="warn" className={cls} icon={<AlertTriangle className={ic} />}>Review required</Pill>
  return <Pill tone="bad" className={cls} icon={<Ban className={ic} />}>Blocked</Pill>
}

export function InvoiceStatusBadge({ status }: { status: InvoiceStatus }) {
  switch (status) {
    case 'RECEIVED':
      return <Pill tone="neutral" icon={<Clock className={ic} />}>Received</Pill>
    case 'PROCESSING':
      return <Pill tone="info" icon={<Loader2 className={cx(ic, 'animate-spin')} />}>Processing</Pill>
    case 'AWAITING_AUTHORISATION':
      return <Pill tone="good" icon={<ShieldCheck className={ic} />}>Awaiting authorisation</Pill>
    case 'NEEDS_REVIEW':
      return <Pill tone="warn" icon={<AlertTriangle className={ic} />}>Needs review</Pill>
    case 'BLOCKED':
      return <Pill tone="bad" icon={<Ban className={ic} />}>Blocked</Pill>
    case 'APPROVED':
      return <Pill tone="done" icon={<UserCheck className={ic} />}>Approved</Pill>
    case 'REJECTED':
      return <Pill tone="neutral" icon={<ThumbsDown className={ic} />}>Rejected</Pill>
    default:
      return <Pill tone="neutral">{status}</Pill>
  }
}

export function StepIcon({ status, className }: { status: StepStatus; className?: string }) {
  const c = cx('h-5 w-5 shrink-0', className)
  switch (status) {
    case 'ok':
      return <CheckCircle2 className={cx(c, 'text-emerald-600')} aria-label="passed" />
    case 'warn':
      return <AlertTriangle className={cx(c, 'text-amber-500')} aria-label="needs attention" />
    case 'fail':
      return <XCircle className={cx(c, 'text-red-600')} aria-label="failed" />
    case 'running':
      return <Loader2 className={cx(c, 'animate-spin text-indigo-600')} aria-label="running" />
    case 'skipped':
      return <CircleSlash className={cx(c, 'text-slate-400')} aria-label="skipped" />
    case 'interrupted':
      return <CircleDashed className={cx(c, 'text-red-500')} aria-label="interrupted" />
    default:
      return <Circle className={cx(c, 'text-slate-300')} aria-label="pending" />
  }
}

export function CheckBadge({ status, severity }: { status: string; severity: string }) {
  if (status === 'PASS') return <Pill tone="good" icon={<CheckCircle2 className={ic} />}>Pass</Pill>
  if (status === 'SKIP') return <Pill tone="neutral" icon={<CircleSlash className={ic} />}>Skipped</Pill>
  if (severity === 'block') return <Pill tone="bad" icon={<Ban className={ic} />}>Blocks</Pill>
  if (severity === 'review') return <Pill tone="warn" icon={<AlertTriangle className={ic} />}>Review</Pill>
  return <Pill tone="info" icon={<Info className={ic} />}>Note</Pill>
}

const LEVELS: Record<string, { tone: keyof typeof TONE; label: string; icon: ReactNode; verified: boolean; help: string }> = {
  TEXT_LAYER_MATCH: { tone: 'good', label: 'Text-layer match', icon: <ShieldCheck className={ic} />, verified: true,
    help: 'Found verbatim in the PDF’s own text layer.' },
  CROSS_CHECKED: { tone: 'good', label: 'OCR cross-checked', icon: <ShieldCheck className={ic} />, verified: true,
    help: 'An independent OCR read of the scan agrees with the model.' },
  HUMAN_CONFIRMED: { tone: 'done', label: 'Human confirmed', icon: <UserCheck className={ic} />, verified: true,
    help: 'A reviewer confirmed or corrected this value.' },
  VISION_ONLY: { tone: 'warn', label: 'Model only', icon: <ShieldQuestion className={ic} />, verified: false,
    help: 'Only the AI model read this value; no independent confirmation.' },
  CONFLICT: { tone: 'bad', label: 'Conflict', icon: <XCircle className={ic} />, verified: false,
    help: 'The independent OCR read a different value.' },
  PAGE_ONLY: { tone: 'warn', label: 'Not located', icon: <FileSearch className={ic} />, verified: false,
    help: 'The value could not be located on the page.' },
  NOT_FOUND: { tone: 'neutral', label: 'Not on document', icon: <CircleSlash className={ic} />, verified: false,
    help: 'The field is not printed on the document.' },
}

export function LevelBadge({ level }: { level: string }) {
  const l = LEVELS[level] ?? { tone: 'neutral' as const, label: level, icon: null, help: '' }
  return (
    <span title={l.help}>
      <Pill tone={l.tone} icon={l.icon}>{l.label}</Pill>
    </span>
  )
}
export const isVerified = (level: string) => LEVELS[level]?.verified ?? false

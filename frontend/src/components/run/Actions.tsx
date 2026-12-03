import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowUpRight, CheckCircle2, MessageSquareMore, RefreshCw, ThumbsDown } from 'lucide-react'
import { useState } from 'react'
import { api, type InvoiceDetail } from '../../lib/api'
import { inr } from '../../lib/format'
import { Button, ErrorNote, Modal, Textarea } from '../ui'
import { type ChecklistItem, ChecklistSummary } from './Checklist'

type Kind = 'approve' | 'reject' | 'escalate' | 'request_info'

const COPY: Record<Kind, { title: string; label: string; placeholder: string; required: boolean }> = {
  approve: { title: 'Authorise payment', label: 'Approve', placeholder: 'Optional note', required: false },
  reject: { title: 'Reject invoice', label: 'Reject', placeholder: 'Reason (sent to the audit trail)', required: true },
  escalate: { title: 'Escalate to Finance Manager', label: 'Escalate', placeholder: 'Why does this need a Finance Manager?', required: false },
  request_info: { title: 'Request information from vendor', label: 'Request info', placeholder: 'What is needed from the vendor?', required: true },
}

export function ActionsBar({ detail, checklist }: { detail: InvoiceDetail; checklist?: ChecklistItem[] | null }) {
  const qc = useQueryClient()
  const id = detail.invoice.id
  const a = detail.actions
  const [kind, setKind] = useState<Kind | null>(null)
  const [comment, setComment] = useState('')
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['invoice', id] })
    qc.invalidateQueries({ queryKey: ['queue'] })
    qc.invalidateQueries({ queryKey: ['dashboard'] })
    qc.invalidateQueries({ queryKey: ['invoices'] })
  }
  const act = useMutation({
    mutationFn: async () => {
      if (!kind) return
      const fn = { approve: api.approve, reject: api.reject, escalate: api.escalate, request_info: api.requestInfo }[kind]
      return fn(id, comment)
    },
    onSuccess: () => {
      setKind(null)
      setComment('')
      refresh()
    },
  })
  const reprocess = useMutation({ mutationFn: () => api.reprocess(id), onSuccess: refresh })
  const needsJustification = kind === 'approve' && a.approve_requires_justification
  const copy = kind ? COPY[kind] : null

  return (
    <div className="flex flex-wrap items-center gap-2">
      {a.approve && (
        <Button variant="success" icon={<CheckCircle2 className="h-4 w-4" />} onClick={() => setKind('approve')}>
          {a.approve_requires_justification ? 'Override & approve' : 'Approve'}
        </Button>
      )}
      {!a.approve && a.approve_blocked_reason && (
        <span className="rounded-lg bg-slate-100 px-2.5 py-1.5 text-xs text-slate-600" title="Server-side authority check">
          {a.approve_blocked_reason}
        </span>
      )}
      {a.reject && <Button variant="danger" icon={<ThumbsDown className="h-4 w-4" />} onClick={() => setKind('reject')}>Reject</Button>}
      {a.escalate && <Button icon={<ArrowUpRight className="h-4 w-4" />} onClick={() => setKind('escalate')}>Escalate</Button>}
      {a.request_info && <Button icon={<MessageSquareMore className="h-4 w-4" />} onClick={() => setKind('request_info')}>Request info</Button>}
      {a.reprocess && (
        <Button variant="ghost" icon={<RefreshCw className="h-4 w-4" />} loading={reprocess.isPending} onClick={() => reprocess.mutate()}>
          Reprocess
        </Button>
      )}
      <ErrorNote error={reprocess.error} />
      <Modal
        open={!!kind}
        onClose={() => setKind(null)}
        title={copy?.title ?? ''}
        wide={kind === 'approve'}
        footer={
          <>
            <Button variant="ghost" onClick={() => setKind(null)}>Cancel</Button>
            <Button
              variant={kind === 'reject' ? 'danger' : 'primary'}
              loading={act.isPending}
              disabled={(copy?.required || needsJustification) && !comment.trim()}
              onClick={() => act.mutate()}
            >
              {copy?.label}
            </Button>
          </>
        }
      >
        {kind === 'approve' && (
          <div className="mb-3 space-y-2">
            <p className="text-sm text-slate-700">
              Authorise <span className="font-semibold">{inr(detail.invoice.total)}</span> to{' '}
              {detail.invoice.vendor_name}. Your limit: {inr(a.approval_limit)}.
              {needsJustification && <span className="mt-2 block text-amber-800">This invoice still has open issues — a written justification is required.</span>}
            </p>
            {checklist && checklist.length > 0 && (
              <>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">What PayCare verified (latest run)</p>
                <ChecklistSummary items={checklist} />
              </>
            )}
            <p className="text-xs text-slate-500">
              Run {detail.runs.find((r) => r.id === detail.latest_run_id)?.run_no ?? '—'} · policy v{detail.runs.find((r) => r.id === detail.latest_run_id)?.policy_version ?? '—'}.
              Your decision, note and the quantities it consumes are recorded in the audit log under your name.
            </p>
          </div>
        )}
        <Textarea rows={3} placeholder={copy?.placeholder} value={comment} onChange={(e) => setComment(e.target.value)} />
        <div className="mt-3"><ErrorNote error={act.error} /></div>
      </Modal>
    </div>
  )
}

import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import type { LiveState } from '../../lib/api'

/** Subscribes to /api/invoices/{id}/events (SSE) while processing; refreshes queries when it settles. */
export function useLive(invoiceId: number, enabled: boolean) {
  const [state, setState] = useState<LiveState | null>(null)
  const [connected, setConnected] = useState(false)
  const qc = useQueryClient()

  useEffect(() => {
    if (!enabled) return
    const es = new EventSource(`/api/invoices/${invoiceId}/events`)
    setConnected(true)
    es.addEventListener('state', (e) => {
      const s = JSON.parse((e as MessageEvent).data) as LiveState
      setState(s)
    })
    es.addEventListener('end', () => {
      es.close()
      setConnected(false)
      qc.invalidateQueries({ queryKey: ['invoice', invoiceId] })
      qc.invalidateQueries({ queryKey: ['run'] })
      qc.invalidateQueries({ queryKey: ['invoices'] })
      qc.invalidateQueries({ queryKey: ['dashboard'] })
      qc.invalidateQueries({ queryKey: ['queue'] })
    })
    es.onerror = () => {
      es.close()
      setConnected(false)
      qc.invalidateQueries({ queryKey: ['invoice', invoiceId] })
    }
    return () => {
      es.close()
      setConnected(false)
    }
  }, [invoiceId, enabled, qc])

  return { live: state, connected }
}

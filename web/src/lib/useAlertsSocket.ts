import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

export type SocketStatus = 'connecting' | 'live' | 'reconnecting'

function wsBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL as string | undefined
  const httpBase = configured ?? 'http://localhost:8000'
  return httpBase.replace(/^http/, 'ws')
}

const MAX_BACKOFF_MS = 15_000
const INITIAL_BACKOFF_MS = 500

/** Exponential backoff, capped, for the Nth reconnect attempt (1-indexed). */
export function computeBackoffDelayMs(attempt: number): number {
  return Math.min(INITIAL_BACKOFF_MS * 2 ** (attempt - 1), MAX_BACKOFF_MS)
}

/**
 * Connects to `WS /v1/alerts/ws`. Phase 0's socket only ever sends one
 * `{"type": "snapshot", ...}` message on connect (no live pushes yet), but
 * this client treats *any* message as "something about alerts may have
 * changed" and invalidates the alerts/overview queries, so it is already
 * correct once real pushes ship. Reconnects with exponential backoff and
 * reports a small live/reconnecting/offline status for the header.
 */
export function useAlertsSocket(): SocketStatus {
  const queryClient = useQueryClient()
  const [status, setStatus] = useState<SocketStatus>('connecting')
  const attemptRef = useRef(0)
  const closedByUsRef = useRef(false)

  useEffect(() => {
    closedByUsRef.current = false
    let socket: WebSocket | null = null
    let retryTimer: ReturnType<typeof setTimeout> | undefined

    function connect() {
      socket = new WebSocket(`${wsBaseUrl()}/v1/alerts/ws`)

      socket.onopen = () => {
        attemptRef.current = 0
        setStatus('live')
      }

      socket.onmessage = () => {
        void queryClient.invalidateQueries({ queryKey: ['alerts'] })
        void queryClient.invalidateQueries({ queryKey: ['overview'] })
      }

      socket.onclose = () => {
        if (closedByUsRef.current) return
        setStatus('reconnecting')
        const attempt = attemptRef.current + 1
        attemptRef.current = attempt
        retryTimer = setTimeout(connect, computeBackoffDelayMs(attempt))
      }

      socket.onerror = () => {
        socket?.close()
      }
    }

    connect()

    return () => {
      closedByUsRef.current = true
      if (retryTimer) clearTimeout(retryTimer)
      socket?.close()
    }
  }, [queryClient])

  return status
}

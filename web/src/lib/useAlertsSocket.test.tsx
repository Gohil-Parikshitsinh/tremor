import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { computeBackoffDelayMs, useAlertsSocket } from './useAlertsSocket'

describe('computeBackoffDelayMs', () => {
  it('doubles each attempt starting from the initial delay', () => {
    expect(computeBackoffDelayMs(1)).toBe(500)
    expect(computeBackoffDelayMs(2)).toBe(1000)
    expect(computeBackoffDelayMs(3)).toBe(2000)
  })

  it('caps the delay at 15s', () => {
    expect(computeBackoffDelayMs(20)).toBe(15_000)
  })
})

class FakeWebSocket {
  static instances: FakeWebSocket[] = []
  onopen: (() => void) | null = null
  onmessage: ((event: MessageEvent) => void) | null = null
  onclose: (() => void) | null = null
  onerror: (() => void) | null = null
  closed = false
  url: string

  constructor(url: string) {
    this.url = url
    FakeWebSocket.instances.push(this)
  }

  close() {
    this.closed = true
    this.onclose?.()
  }
}

function renderWithClient(hook: () => unknown) {
  const queryClient = new QueryClient()
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
  return { ...renderHook(hook, { wrapper }), queryClient }
}

describe('useAlertsSocket', () => {
  beforeEach(() => {
    FakeWebSocket.instances = []
    vi.stubGlobal('WebSocket', FakeWebSocket)
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('reports live once connected, then reconnecting after a drop, then live again', async () => {
    const { result } = renderWithClient(() => useAlertsSocket())

    expect(result.current).toBe('connecting')

    const first = FakeWebSocket.instances[0]
    act(() => first?.onopen?.())
    expect(result.current).toBe('live')

    act(() => first?.onclose?.())
    expect(result.current).toBe('reconnecting')

    // Advance past the first backoff delay (500ms) so it reconnects.
    act(() => {
      vi.advanceTimersByTime(600)
    })
    expect(FakeWebSocket.instances.length).toBe(2)

    const second = FakeWebSocket.instances[1]
    act(() => second?.onopen?.())
    expect(result.current).toBe('live')
  })

  it('invalidates alert and overview queries on any message', () => {
    const { result: _result, queryClient } = renderWithClient(() => useAlertsSocket())
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries')

    const socket = FakeWebSocket.instances[0]
    act(() => socket?.onmessage?.({ data: '{"type":"snapshot"}' } as MessageEvent))

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['alerts'] })
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['overview'] })
  })
})

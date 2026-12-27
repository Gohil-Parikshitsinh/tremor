import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { apiClient } from '../api/client'
import { Dashboard } from './Dashboard'

vi.mock('../api/client', () => ({
  apiClient: { GET: vi.fn() },
}))

function renderWithClient(ui: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>,
  )
}

describe('Dashboard', () => {
  it('shows API health and a fixture alert', async () => {
    vi.mocked(apiClient.GET).mockImplementation(async (path: string) => {
      if (path === '/health') {
        return { data: { status: 'ok' }, error: undefined } as never
      }
      return {
        data: {
          items: [
            {
              id: 'a1',
              story_id: 's1',
              risk_score: 0.78,
              severity: 'high',
              category: 'rumour',
              status: 'pending',
              reasoning: [],
              evidence: [],
              created_at: '2026-01-01T00:00:00Z',
              reviewed_by: null,
              reviewed_at: null,
            },
          ],
          total: 1,
          limit: 20,
          offset: 0,
        },
        error: undefined,
      } as never
    })

    renderWithClient(<Dashboard />)

    expect(await screen.findByText(/API: ok/)).toBeInTheDocument()
    expect(await screen.findByText('rumour')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText(/0.78/)).toBeInTheDocument())
  })
})

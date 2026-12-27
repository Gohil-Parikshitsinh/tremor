import { screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { apiClient } from '../api/client'
import { renderWithProviders } from '../test/renderWithProviders'
import { AlertQueue } from './AlertQueue'

vi.mock('../api/client', () => ({
  apiClient: { GET: vi.fn(), POST: vi.fn() },
}))

const SAMPLE_ALERT = {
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
  story_title: 'Water contamination rumour',
  story_district: 'Anand',
  story_area: [72.9, 22.5],
  story_item_count: 48,
}

describe('AlertQueue', () => {
  it('shows a loading state', () => {
    vi.mocked(apiClient.GET).mockImplementation(() => new Promise(() => {}) as never)
    renderWithProviders(<AlertQueue />)
    expect(screen.getByText(/Loading the alert queue/)).toBeInTheDocument()
  })

  it('renders rows that link to the alert detail screen, never with review actions', async () => {
    vi.mocked(apiClient.GET).mockResolvedValue({
      data: { items: [SAMPLE_ALERT], total: 1, limit: 20, offset: 0 },
      error: undefined,
    } as never)

    renderWithProviders(<AlertQueue />)

    const link = await screen.findByRole('link', { name: /Water contamination rumour/ })
    expect(link).toHaveAttribute('href', '/alerts/a1')
    expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /dismiss/i })).not.toBeInTheDocument()
  })

  it('shows an empty state when no alerts match the filters', async () => {
    vi.mocked(apiClient.GET).mockResolvedValue({
      data: { items: [], total: 0, limit: 20, offset: 0 },
      error: undefined,
    } as never)
    renderWithProviders(<AlertQueue />)
    expect(await screen.findByText(/No alerts match these filters/)).toBeInTheDocument()
  })

  it('shows an error state when the queue fails to load', async () => {
    vi.mocked(apiClient.GET).mockResolvedValue({
      data: undefined,
      error: { detail: 'boom' },
    } as never)
    renderWithProviders(<AlertQueue />)
    expect(await screen.findByText(/Something went wrong/)).toBeInTheDocument()
  })
})

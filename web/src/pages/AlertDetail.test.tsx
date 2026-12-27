import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { apiClient } from '../api/client'
import { renderWithProviders } from '../test/renderWithProviders'
import { AlertDetail } from './AlertDetail'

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
  reasoning: [
    {
      agent: 'verifier',
      action: 'assess',
      input: {},
      output: { risk: 0.78 },
      timestamp: '2026-01-01T00:00:00Z',
    },
  ],
  evidence: [
    {
      source: 'Official statement',
      url: 'https://example.test/statement',
      snippet: 'No contamination found.',
      supports: false,
      retrieved_at: '2026-01-01T00:00:00Z',
    },
  ],
  created_at: '2026-01-01T00:00:00Z',
  reviewed_by: null,
  reviewed_at: null,
}

const SAMPLE_STORY = {
  id: 's1',
  title: 'Water contamination rumour',
  summary: 'summary',
  centroid: [],
  area: [72.9, 22.5],
  district: 'Anand',
  first_seen: '2026-01-01T00:00:00Z',
  last_seen: '2026-01-01T00:00:00Z',
  item_count: 48,
}

function mockGet() {
  vi.mocked(apiClient.GET).mockImplementation(async (path: string) => {
    if (path === '/v1/alerts/{alert_id}') return { data: SAMPLE_ALERT, error: undefined } as never
    if (path === '/v1/stories/{story_id}') return { data: SAMPLE_STORY, error: undefined } as never
    return { data: undefined, error: { detail: 'not mocked' } } as never
  })
}

describe('AlertDetail', () => {
  it('shows a loading state', () => {
    vi.mocked(apiClient.GET).mockImplementation(() => new Promise(() => {}) as never)
    renderWithProviders(<AlertDetail />, { route: '/alerts/a1', path: '/alerts/:alertId' })
    expect(screen.getByText(/Loading alert/)).toBeInTheDocument()
  })

  it('shows an error state when the alert fails to load', async () => {
    vi.mocked(apiClient.GET).mockResolvedValue({
      data: undefined,
      error: { detail: 'boom' },
    } as never)
    renderWithProviders(<AlertDetail />, { route: '/alerts/a1', path: '/alerts/:alertId' })
    expect(await screen.findByText(/Something went wrong/)).toBeInTheDocument()
  })

  it('shows evidence and reasoning above the review panel, and submits a review with a note', async () => {
    mockGet()
    vi.mocked(apiClient.POST).mockResolvedValue({
      data: { ...SAMPLE_ALERT, status: 'approved', reviewed_by: 'priya' },
      error: undefined,
    } as never)

    renderWithProviders(<AlertDetail />, { route: '/alerts/a1', path: '/alerts/:alertId' })

    expect(await screen.findByText('No contamination found.')).toBeInTheDocument()
    expect(screen.getByText(/verifier/)).toBeInTheDocument()

    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Reviewer name'), 'priya')
    await user.type(screen.getByLabelText(/Note/), 'confirmed with municipal statement')
    await user.click(screen.getByRole('button', { name: 'Approve' }))

    expect(await screen.findByText(/Alert approved/)).toBeInTheDocument()
    expect(apiClient.POST).toHaveBeenCalledWith(
      '/v1/alerts/{alert_id}/review',
      expect.objectContaining({
        params: { path: { alert_id: 'a1' } },
        body: {
          action: 'approve',
          reviewed_by: 'priya',
          note: 'confirmed with municipal statement',
        },
      }),
    )
  })

  it('disables review once the alert is no longer pending', async () => {
    vi.mocked(apiClient.GET).mockImplementation(async (path: string) => {
      if (path === '/v1/alerts/{alert_id}') {
        return { data: { ...SAMPLE_ALERT, status: 'approved' }, error: undefined } as never
      }
      if (path === '/v1/stories/{story_id}') return { data: SAMPLE_STORY, error: undefined } as never
      return { data: undefined, error: { detail: 'not mocked' } } as never
    })

    renderWithProviders(<AlertDetail />, { route: '/alerts/a1', path: '/alerts/:alertId' })

    expect(await screen.findByRole('button', { name: 'Approve' })).toBeDisabled()
  })
})

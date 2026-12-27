import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { apiClient } from '../api/client'
import { renderWithProviders } from '../test/renderWithProviders'
import { Overview } from './Overview'

vi.mock('../api/client', () => ({
  apiClient: { GET: vi.fn(), POST: vi.fn() },
}))

function mockGet(byPath: Record<string, unknown>) {
  vi.mocked(apiClient.GET).mockImplementation(async (path: string) => {
    if (path in byPath) {
      return { data: byPath[path], error: undefined } as never
    }
    return { data: undefined, error: { detail: 'not mocked' } } as never
  })
}

describe('Overview', () => {
  it('shows a loading state before data arrives', () => {
    vi.mocked(apiClient.GET).mockImplementation(() => new Promise(() => {}) as never)
    renderWithProviders(<Overview />)
    expect(screen.getByText(/Loading overview/)).toBeInTheDocument()
  })

  it('renders stat cards, hotspots and the newest high-severity alerts', async () => {
    mockGet({
      '/v1/overview': {
        alerts_by_status: { pending: 2 },
        alerts_by_severity: { high: 1, medium: 1 },
        stories_active_24h: 3,
        items_collected_24h: 10,
        top_districts: [{ district: 'Anand', pending_count: 1 }],
      },
      '/v1/map/hotspots': [
        {
          story_id: 's1',
          title: 'Water contamination rumour',
          lon: 72.9,
          lat: 22.5,
          district: 'Anand',
          item_count: 48,
          risk_score: 0.78,
          severity: 'high',
          category: 'rumour',
        },
      ],
      '/v1/alerts/queue': {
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
            story_title: 'Water contamination rumour',
            story_district: 'Anand',
            story_area: [72.9, 22.5],
            story_item_count: 48,
          },
        ],
        total: 1,
        limit: 5,
        offset: 0,
      },
    })

    renderWithProviders(<Overview />)

    expect(await screen.findByText('Pending alerts')).toBeInTheDocument()
    expect(screen.getByText('2')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('Water contamination rumour')).toBeInTheDocument())
  })

  it('shows empty states when there is nothing to show', async () => {
    mockGet({
      '/v1/overview': {
        alerts_by_status: {},
        alerts_by_severity: {},
        stories_active_24h: 0,
        items_collected_24h: 0,
        top_districts: [],
      },
      '/v1/map/hotspots': [],
      '/v1/alerts/queue': { items: [], total: 0, limit: 5, offset: 0 },
    })

    renderWithProviders(<Overview />)

    expect(await screen.findByText(/No hotspots yet/)).toBeInTheDocument()
    expect(await screen.findByText(/Nothing urgent/)).toBeInTheDocument()
  })

  it('shows an error state when the overview request fails', async () => {
    vi.mocked(apiClient.GET).mockImplementation(async () => ({
      data: undefined,
      error: { detail: 'boom' },
    }) as never)

    renderWithProviders(<Overview />)

    const matches = await screen.findAllByText(/Something went wrong/)
    expect(matches.length).toBeGreaterThan(0)
  })
})

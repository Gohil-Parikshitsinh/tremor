import { screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { apiClient } from '../api/client'
import { renderWithProviders } from '../test/renderWithProviders'
import { StoryDetail } from './StoryDetail'

vi.mock('../api/client', () => ({
  apiClient: { GET: vi.fn(), POST: vi.fn() },
}))

const SAMPLE_STORY = {
  id: 's1',
  title: 'Water contamination rumour',
  summary: 'An unconfirmed claim spreading from Anand.',
  centroid: [],
  area: [72.9, 22.5],
  district: 'Anand',
  first_seen: '2026-01-01T00:00:00Z',
  last_seen: '2026-01-02T00:00:00Z',
  item_count: 2,
}

const SAMPLE_ITEM = {
  id: 'i1',
  source_id: 'src1',
  source_type: 'reddit',
  source_name: 'r/gujarat',
  external_id: 'ext-1',
  url: 'https://example.test/1',
  text: 'Is the water really contaminated?',
  language: 'en',
  published_at: '2026-01-01T12:00:00Z',
  collected_at: '2026-01-01T12:05:00Z',
}

const SAMPLE_SIGNAL = {
  id: 'sig1',
  story_id: 's1',
  type: 'spike',
  score: 0.9,
  window_start: '2026-01-01T00:00:00Z',
  window_end: '2026-01-01T06:00:00Z',
  details: {},
}

const SAMPLE_ALERT = {
  id: 'a1',
  story_id: 's1',
  risk_score: 0.78,
  severity: 'high',
  category: 'rumour',
  status: 'pending',
  reasoning: [],
  evidence: [],
  created_at: '2026-01-01T06:00:00Z',
  reviewed_by: null,
  reviewed_at: null,
}

function mockGet(overrides: Partial<Record<string, unknown>> = {}) {
  vi.mocked(apiClient.GET).mockImplementation(async (path: string) => {
    if (path === '/v1/stories/{story_id}') {
      return { data: overrides.story ?? SAMPLE_STORY, error: undefined } as never
    }
    if (path === '/v1/stories/{story_id}/items') {
      return {
        data: overrides.items ?? { items: [SAMPLE_ITEM], total: 1, limit: 100, offset: 0 },
        error: undefined,
      } as never
    }
    if (path === '/v1/stories/{story_id}/signals') {
      return { data: overrides.signals ?? [SAMPLE_SIGNAL], error: undefined } as never
    }
    if (path === '/v1/alerts') {
      return {
        data: overrides.alerts ?? { items: [SAMPLE_ALERT], total: 1, limit: 200, offset: 0 },
        error: undefined,
      } as never
    }
    return { data: undefined, error: { detail: 'not mocked' } } as never
  })
}

describe('StoryDetail', () => {
  it('shows a loading state', () => {
    vi.mocked(apiClient.GET).mockImplementation(() => new Promise(() => {}) as never)
    renderWithProviders(<StoryDetail />, { route: '/stories/s1', path: '/stories/:storyId' })
    expect(screen.getByText(/Loading story/)).toBeInTheDocument()
  })

  it('shows an error state when the story fails to load', async () => {
    vi.mocked(apiClient.GET).mockResolvedValue({
      data: undefined,
      error: { detail: 'boom' },
    } as never)
    renderWithProviders(<StoryDetail />, { route: '/stories/s1', path: '/stories/:storyId' })
    expect(await screen.findByText(/Something went wrong/)).toBeInTheDocument()
  })

  it('renders items (never an author name), signals and linked alerts', async () => {
    mockGet()
    renderWithProviders(<StoryDetail />, { route: '/stories/s1', path: '/stories/:storyId' })

    expect(await screen.findByText('Is the water really contaminated?')).toBeInTheDocument()
    expect(screen.getByText(/reddit/)).toBeInTheDocument()
    expect(screen.queryByText(/author/i)).not.toBeInTheDocument()
    expect(screen.getByText(/Spike/)).toBeInTheDocument()
  })

  it('shows empty states for items and linked alerts', async () => {
    mockGet({
      items: { items: [], total: 0, limit: 100, offset: 0 },
      alerts: { items: [], total: 0, limit: 200, offset: 0 },
    })
    renderWithProviders(<StoryDetail />, { route: '/stories/s1', path: '/stories/:storyId' })

    expect(await screen.findByText('No items yet')).toBeInTheDocument()
    expect(await screen.findByText('No alerts linked to this story yet')).toBeInTheDocument()
  })
})

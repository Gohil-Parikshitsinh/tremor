import { screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { apiClient } from '../api/client'
import { renderWithProviders } from '../test/renderWithProviders'
import { MapPage } from './MapPage'

vi.mock('../api/client', () => ({
  apiClient: { GET: vi.fn(), POST: vi.fn() },
}))

describe('MapPage', () => {
  it('shows a loading state', () => {
    vi.mocked(apiClient.GET).mockImplementation(() => new Promise(() => {}) as never)
    renderWithProviders(<MapPage />)
    expect(screen.getByText(/Loading hotspots/)).toBeInTheDocument()
  })

  it('shows the map and an accessible list of hotspots', async () => {
    vi.mocked(apiClient.GET).mockResolvedValue({
      data: [
        {
          story_id: 's1',
          title: 'Market vendor dispute',
          lon: 70.8,
          lat: 22.3,
          district: 'Rajkot',
          item_count: 17,
          risk_score: 0.55,
          severity: 'medium',
          category: 'tension',
        },
      ],
      error: undefined,
    } as never)

    renderWithProviders(<MapPage />)

    expect(await screen.findByText('Hotspots (list view)')).toBeInTheDocument()
    expect(await screen.findByText('Market vendor dispute')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Market vendor dispute/ })).toHaveAttribute(
      'href',
      '/stories/s1',
    )
  })

  it('shows an empty state when there are no hotspots', async () => {
    vi.mocked(apiClient.GET).mockResolvedValue({ data: [], error: undefined } as never)
    renderWithProviders(<MapPage />)
    expect(await screen.findByText(/No hotspots yet/)).toBeInTheDocument()
  })

  it('shows an error state when hotspots fail to load', async () => {
    vi.mocked(apiClient.GET).mockResolvedValue({
      data: undefined,
      error: { detail: 'boom' },
    } as never)
    renderWithProviders(<MapPage />)
    expect(await screen.findByText(/Something went wrong/)).toBeInTheDocument()
  })
})

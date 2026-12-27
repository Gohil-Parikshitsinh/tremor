import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { apiClient } from '../../api/client'
import type { LabelItem, ProgressResponse } from '../types'
import { LabellingScreen } from './LabellingScreen'

vi.mock('../../api/client', () => ({
  apiClient: { GET: vi.fn(), POST: vi.fn(), DELETE: vi.fn() },
}))

function makeItem(id: string, overrides: Partial<LabelItem> = {}): LabelItem {
  return {
    id,
    source_id: 'source-1',
    source_type: 'rss',
    external_id: `ext-${id}`,
    url: null,
    text: `Item text for ${id}`,
    language: 'en',
    published_at: '2026-01-05T06:00:00Z',
    collected_at: '2026-01-05T06:05:00Z',
    ...overrides,
  }
}

function makeProgress(overrides: Partial<ProgressResponse> = {}): ProgressResponse {
  return {
    scope: 10,
    labelled: 0,
    remaining: 10,
    by_label: { rumour: 0, tension: 0, normal: 0 },
    by_language: {},
    by_source_type: {},
    sample: null,
    sample_total: null,
    sample_remaining: null,
    ...overrides,
  }
}

function renderWithClient(ui: ReactNode) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>)
}

describe('LabellingScreen', () => {
  beforeEach(() => {
    vi.mocked(apiClient.GET).mockReset()
    vi.mocked(apiClient.POST).mockReset()
    vi.mocked(apiClient.DELETE).mockReset()
    vi.mocked(apiClient.GET).mockImplementation(async (path: string, options?: unknown) => {
      if (path === '/v1/labels/progress') {
        return { data: makeProgress(), error: undefined, response: { status: 200, ok: true } } as never
      }
      if (path === '/v1/labels/next') {
        const exclude = (options as { params?: { query?: { exclude?: string } } })?.params?.query
          ?.exclude
        const excluded = new Set((exclude ?? '').split(',').filter(Boolean))
        const pool = ['item-1', 'item-2', 'item-3'].filter((id) => !excluded.has(id))
        if (pool.length === 0) {
          return {
            data: undefined,
            error: { detail: 'no unlabelled items remaining' },
            response: { status: 404, ok: false },
          } as never
        }
        return {
          data: makeItem(pool[0]!),
          error: undefined,
          response: { status: 200, ok: true },
        } as never
      }
      throw new Error(`unexpected GET ${path}`)
    })
  })

  it('submits a label via keyboard: 1 then h (rumour/high)', async () => {
    vi.mocked(apiClient.POST).mockResolvedValue({
      data: { id: 'label-1', item_id: 'item-1', label: 'rumour', severity: 'high', labeller: 'priya', notes: null, created_at: '2026-01-05T06:10:00Z' },
      error: undefined,
      response: { status: 201, ok: true },
    } as never)

    renderWithClient(<LabellingScreen labeller="priya" sample="" onChangeSetup={() => {}} />)

    await screen.findByText('Item text for item-1')
    fireEvent.keyDown(window, { key: '1' })
    expect(await screen.findByRole('status')).toHaveTextContent('Severity')
    fireEvent.keyDown(window, { key: 'h' })

    await waitFor(() => {
      expect(apiClient.POST).toHaveBeenCalledWith(
        '/v1/labels',
        expect.objectContaining({
          body: expect.objectContaining({
            item_id: 'item-1',
            label: 'rumour',
            severity: 'high',
            labeller: 'priya',
          }),
        }),
      )
    })

    // the queue advances to the next item after a successful submit
    await screen.findByText('Item text for item-2')
  })

  it('does not submit rumour/tension until a severity is chosen', async () => {
    renderWithClient(<LabellingScreen labeller="priya" sample="" onChangeSetup={() => {}} />)
    await screen.findByText('Item text for item-1')

    fireEvent.keyDown(window, { key: '1' })
    expect(apiClient.POST).not.toHaveBeenCalled()

    // pressing an unrelated key must not submit anything either
    fireEvent.keyDown(window, { key: 'x' })
    expect(apiClient.POST).not.toHaveBeenCalled()
  })

  it('submits normal immediately on 3 (no severity)', async () => {
    vi.mocked(apiClient.POST).mockResolvedValue({
      data: { id: 'label-2', item_id: 'item-1', label: 'normal', severity: null, labeller: 'priya', notes: null, created_at: '2026-01-05T06:10:00Z' },
      error: undefined,
      response: { status: 201, ok: true },
    } as never)

    renderWithClient(<LabellingScreen labeller="priya" sample="" onChangeSetup={() => {}} />)
    await screen.findByText('Item text for item-1')

    fireEvent.keyDown(window, { key: '3' })

    await waitFor(() => {
      expect(apiClient.POST).toHaveBeenCalledWith(
        '/v1/labels',
        expect.objectContaining({
          body: expect.objectContaining({ item_id: 'item-1', label: 'normal', severity: undefined }),
        }),
      )
    })
  })

  it('skip (s) moves to the next item without posting a label', async () => {
    renderWithClient(<LabellingScreen labeller="priya" sample="" onChangeSetup={() => {}} />)
    await screen.findByText('Item text for item-1')

    fireEvent.keyDown(window, { key: 's' })

    await screen.findByText('Item text for item-2')
    expect(apiClient.POST).not.toHaveBeenCalled()
  })

  it('undo (u) deletes the last label and restores the item', async () => {
    vi.mocked(apiClient.POST).mockResolvedValue({
      data: { id: 'label-3', item_id: 'item-1', label: 'normal', severity: null, labeller: 'priya', notes: null, created_at: '2026-01-05T06:10:00Z' },
      error: undefined,
      response: { status: 201, ok: true },
    } as never)
    vi.mocked(apiClient.DELETE).mockResolvedValue({
      data: undefined,
      error: undefined,
      response: { status: 204, ok: true },
    } as never)

    renderWithClient(<LabellingScreen labeller="priya" sample="" onChangeSetup={() => {}} />)
    await screen.findByText('Item text for item-1')

    fireEvent.keyDown(window, { key: '3' })
    await screen.findByText('Item text for item-2')

    fireEvent.keyDown(window, { key: 'u' })

    await waitFor(() => {
      expect(apiClient.DELETE).toHaveBeenCalledWith(
        '/v1/labels/{label_id}',
        expect.objectContaining({
          params: expect.objectContaining({
            path: { label_id: 'label-3' },
            query: { labeller: 'priya' },
          }),
        }),
      )
    })
    await screen.findByText('Item text for item-1')
  })

  it('shows an empty state when nothing is left', async () => {
    vi.mocked(apiClient.GET).mockImplementation(async (path: string) => {
      if (path === '/v1/labels/progress') {
        return { data: makeProgress({ labelled: 10, remaining: 0 }), error: undefined, response: { status: 200, ok: true } } as never
      }
      return {
        data: undefined,
        error: { detail: 'no unlabelled items remaining' },
        response: { status: 404, ok: false },
      } as never
    })

    renderWithClient(<LabellingScreen labeller="priya" sample="" onChangeSetup={() => {}} />)
    expect(await screen.findByText(/Nothing left to label/)).toBeInTheDocument()
  })

  it('shows an error state when the API is unreachable', async () => {
    vi.mocked(apiClient.GET).mockImplementation(async (path: string) => {
      if (path === '/v1/labels/progress') {
        return { data: makeProgress(), error: undefined, response: { status: 200, ok: true } } as never
      }
      return {
        data: undefined,
        error: { detail: 'boom' },
        response: { status: 500, ok: false },
      } as never
    })

    renderWithClient(<LabellingScreen labeller="priya" sample="" onChangeSetup={() => {}} />)
    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })

  it('never renders an inflammatory score, stratum or author field', async () => {
    renderWithClient(<LabellingScreen labeller="priya" sample="" onChangeSetup={() => {}} />)
    await screen.findByText('Item text for item-1')

    const bodyText = document.body.textContent ?? ''
    expect(bodyText.toLowerCase()).not.toContain('inflammatory')
    expect(bodyText.toLowerCase()).not.toContain('stratum')
    expect(bodyText.toLowerCase()).not.toContain('author')
    expect(bodyText.toLowerCase()).not.toContain('handle')
  })
})

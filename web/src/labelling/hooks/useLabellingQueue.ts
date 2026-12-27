import { useCallback, useEffect, useRef, useState } from 'react'
import { apiClient } from '../../api/client'
import type { LabelItem, LabelValue, LanguageFilter, Severity, SourceTypeFilter } from '../types'

export type QueueStatus = 'loading' | 'ready' | 'empty' | 'error'

interface UseLabellingQueueArgs {
  labeller: string
  sample: string
  language?: LanguageFilter | ''
  sourceType?: SourceTypeFilter | ''
  /** Called after every label submit/undo so the progress bar can refetch. */
  onChange?: () => void
}

async function fetchNext(args: {
  labeller: string
  sample: string
  language?: LanguageFilter | ''
  sourceType?: SourceTypeFilter | ''
  exclude: Set<string>
}): Promise<{ item: LabelItem | null; errorMessage?: string }> {
  const { data, error, response } = await apiClient.GET('/v1/labels/next', {
    params: {
      query: {
        labeller: args.labeller || undefined,
        sample: args.sample || undefined,
        language: args.language || undefined,
        source_type: args.sourceType || undefined,
        exclude: args.exclude.size ? Array.from(args.exclude).join(',') : undefined,
      },
    },
  })
  if (response.status === 404) {
    return { item: null }
  }
  if (error || !data) {
    return { item: null, errorMessage: 'Could not reach the API to load the next item.' }
  }
  return { item: data }
}

/** Drives "one item at a time, next one already loaded" labelling.
 *
 * Never pre-fills or hints a label: this hook only ever hands the UI the raw
 * `LabelItem` the API returned (no score, no stratum — the API's `LabelItem`
 * schema doesn't carry either), and only ever acts on what the labeller
 * explicitly submits, skips or undoes.
 */
export function useLabellingQueue({
  labeller,
  sample,
  language,
  sourceType,
  onChange,
}: UseLabellingQueueArgs) {
  const excludedRef = useRef<Set<string>>(new Set())
  const preloadedRef = useRef<LabelItem | null>(null)
  const lastSubmittedRef = useRef<{ labelId: string; item: LabelItem } | null>(null)

  const [current, setCurrent] = useState<LabelItem | null>(null)
  const [status, setStatus] = useState<QueueStatus>('loading')
  const [error, setError] = useState<string | null>(null)
  const [canUndo, setCanUndo] = useState(false)

  const preloadNext = useCallback(
    async (excludeCurrentId?: string) => {
      const exclude = new Set(excludedRef.current)
      if (excludeCurrentId) exclude.add(excludeCurrentId)
      const { item } = await fetchNext({ labeller, sample, language, sourceType, exclude })
      preloadedRef.current = item
    },
    [labeller, sample, language, sourceType],
  )

  /** Fetches the current item (honouring `excludedRef`) and sets state —
   * shared by the first-ever load and by `advance()`'s fallback when nothing
   * was preloaded yet. Never touches `excludedRef`/`lastSubmittedRef`: those
   * must survive across this call so skip/undo history isn't lost mid-session.
   */
  const fetchCurrent = useCallback(async () => {
    setStatus('loading')
    setError(null)
    const { item, errorMessage } = await fetchNext({
      labeller,
      sample,
      language,
      sourceType,
      exclude: excludedRef.current,
    })
    if (errorMessage) {
      setStatus('error')
      setError(errorMessage)
      return
    }
    if (!item) {
      setCurrent(null)
      setStatus('empty')
      return
    }
    setCurrent(item)
    setStatus('ready')
    void preloadNext(item.id)
  }, [labeller, sample, language, sourceType, preloadNext])

  useEffect(() => {
    // Whenever the scope (labeller/sample/filters) changes, this is a brand
    // new queue: reset everything before fetching the first item for it.
    excludedRef.current = new Set()
    preloadedRef.current = null
    lastSubmittedRef.current = null
    setCanUndo(false)
    void fetchCurrent()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [labeller, sample, language, sourceType])

  const advance = useCallback(
    async (skippedId?: string) => {
      if (skippedId) excludedRef.current.add(skippedId)
      const preloaded = preloadedRef.current
      if (preloaded) {
        preloadedRef.current = null
        setCurrent(preloaded)
        setStatus('ready')
        void preloadNext(preloaded.id)
      } else {
        await fetchCurrent()
      }
    },
    [preloadNext, fetchCurrent],
  )

  const submit = useCallback(
    async (label: LabelValue, severity: Severity | null, notes: string) => {
      if (!current) return
      const { data, error: submitError } = await apiClient.POST('/v1/labels', {
        body: {
          item_id: current.id,
          label,
          severity: severity ?? undefined,
          labeller,
          notes: notes.trim() ? notes.trim() : undefined,
        },
      })
      if (submitError || !data) {
        setStatus('error')
        setError('Could not save that label. Nothing was lost — try again.')
        return
      }
      lastSubmittedRef.current = { labelId: data.id, item: current }
      setCanUndo(true)
      onChange?.()
      await advance()
    },
    [current, labeller, advance, onChange],
  )

  const skip = useCallback(async () => {
    if (!current) return
    await advance(current.id)
  }, [current, advance])

  const undo = useCallback(async () => {
    const last = lastSubmittedRef.current
    if (!last) return
    const { response } = await apiClient.DELETE('/v1/labels/{label_id}', {
      params: { path: { label_id: last.labelId }, query: { labeller } },
    })
    if (!response.ok) {
      setStatus('error')
      setError('Could not undo that label.')
      return
    }
    excludedRef.current.delete(last.item.id)
    if (current) {
      preloadedRef.current = current
    }
    setCurrent(last.item)
    setStatus('ready')
    lastSubmittedRef.current = null
    setCanUndo(false)
    onChange?.()
  }, [current, labeller, onChange])

  return { status, current, error, submit, skip, undo, canUndo }
}

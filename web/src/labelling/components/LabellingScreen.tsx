import { useCallback, useEffect, useRef, useState } from 'react'
import { useLabellingQueue } from '../hooks/useLabellingQueue'
import { useProgress } from '../hooks/useProgress'
import type { LabelValue, LanguageFilter, Severity, SourceTypeFilter } from '../types'
import { GuidePanel } from './GuidePanel'
import { HelpOverlay } from './HelpOverlay'
import { ItemCard } from './ItemCard'
import { ProgressBar } from './ProgressBar'

function severityForKey(key: string): Severity | null {
  if (key === 'l') return 'low'
  if (key === 'm') return 'medium'
  if (key === 'h') return 'high'
  return null
}

interface LabellingScreenProps {
  labeller: string
  sample: string
  onChangeSetup: () => void
}

export function LabellingScreen({ labeller, sample, onChangeSetup }: LabellingScreenProps) {
  const [language, setLanguage] = useState<LanguageFilter | ''>('')
  const [sourceType, setSourceType] = useState<SourceTypeFilter | ''>('')
  const [pendingLabel, setPendingLabel] = useState<Extract<LabelValue, 'rumour' | 'tension'> | null>(
    null,
  )
  const [notes, setNotes] = useState('')
  const [notesOpen, setNotesOpen] = useState(false)
  const [helpOpen, setHelpOpen] = useState(false)
  const notesRef = useRef<HTMLTextAreaElement | null>(null)

  const progress = useProgress(labeller, sample)
  const { status, current, error, submit, skip, undo, canUndo } = useLabellingQueue({
    labeller,
    sample,
    language,
    sourceType,
    onChange: () => void progress.refetch(),
  })

  const resetPendingInput = useCallback(() => {
    setPendingLabel(null)
    setNotes('')
    setNotesOpen(false)
  }, [])

  const submitNow = useCallback(
    (label: LabelValue, severity: Severity | null) => {
      void submit(label, severity, notes)
      resetPendingInput()
    },
    [submit, notes, resetPendingInput],
  )

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null
      const isTyping = target instanceof HTMLTextAreaElement || target instanceof HTMLInputElement

      if (event.key === 'Escape') {
        if (helpOpen) {
          setHelpOpen(false)
          return
        }
        if (notesOpen) {
          setNotesOpen(false)
          notesRef.current?.blur()
          return
        }
        if (pendingLabel) {
          setPendingLabel(null)
          return
        }
        return
      }

      if (isTyping) return

      // Undo and help don't need a current item (e.g. right after labelling
      // the last item in a sample, status is 'empty' but the last label is
      // still undoable), so they're exempt from the "must be ready" gate.
      if (event.key === 'u') {
        event.preventDefault()
        if (canUndo) void undo()
        return
      }
      if (event.key === '?') {
        event.preventDefault()
        setHelpOpen((open) => !open)
        return
      }

      if (status !== 'ready') return

      switch (event.key) {
        case '1':
          event.preventDefault()
          setPendingLabel('rumour')
          break
        case '2':
          event.preventDefault()
          setPendingLabel('tension')
          break
        case '3':
          event.preventDefault()
          submitNow('normal', null)
          break
        case 'l':
        case 'm':
        case 'h': {
          const severity = severityForKey(event.key)
          if (pendingLabel && severity) {
            event.preventDefault()
            submitNow(pendingLabel, severity)
          }
          break
        }
        case 'n':
          event.preventDefault()
          setNotesOpen(true)
          queueMicrotask(() => notesRef.current?.focus())
          break
        case 's':
          event.preventDefault()
          void skip()
          resetPendingInput()
          break
        default:
          break
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [status, pendingLabel, notesOpen, helpOpen, canUndo, skip, undo, submitNow, resetPendingInput])

  return (
    <main className="mx-auto flex max-w-3xl flex-col gap-4 p-6">
      <header className="flex items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-gray-900">Tremor labelling</h1>
          <p className="text-sm text-gray-500">
            {labeller}
            {sample && <> · sample {sample}</>}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void undo()}
            disabled={!canUndo}
            className="rounded border border-gray-300 px-2 py-1 text-sm disabled:cursor-not-allowed disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none"
          >
            u Undo last
          </button>
          <button
            type="button"
            onClick={() => setHelpOpen(true)}
            aria-label="Show keyboard shortcuts"
            className="rounded border border-gray-300 px-2 py-1 text-sm focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none"
          >
            ? Help
          </button>
          <button
            type="button"
            onClick={onChangeSetup}
            className="rounded border border-gray-300 px-2 py-1 text-sm focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none"
          >
            Change labeller/sample
          </button>
        </div>
      </header>

      <ProgressBar progress={progress.data} />

      <div className="flex flex-wrap gap-2 text-sm">
        <label className="flex items-center gap-1">
          Language
          <select
            className="rounded border border-gray-300 px-2 py-1"
            value={language}
            onChange={(event) => setLanguage(event.target.value as LanguageFilter | '')}
          >
            <option value="">any</option>
            <option value="en">en</option>
            <option value="hi">hi</option>
            <option value="gu">gu</option>
            <option value="hinglish">hinglish</option>
          </select>
        </label>
        <label className="flex items-center gap-1">
          Source type
          <select
            className="rounded border border-gray-300 px-2 py-1"
            value={sourceType}
            onChange={(event) => setSourceType(event.target.value as SourceTypeFilter | '')}
          >
            <option value="">any</option>
            <option value="rss">rss</option>
            <option value="reddit">reddit</option>
            <option value="youtube">youtube</option>
            <option value="telegram">telegram</option>
            {/* --- Phase A2 --- */}
            <option value="gdelt">gdelt</option>
            <option value="bluesky">bluesky</option>
            {/* --- end Phase A2 --- */}
          </select>
        </label>
      </div>

      {status === 'loading' && <p className="text-gray-500">Loading next item…</p>}
      {status === 'error' && (
        <p role="alert" className="text-red-600">
          {error ?? 'Something went wrong.'}
        </p>
      )}
      {status === 'empty' && (
        <p className="text-gray-700">
          Nothing left to label{sample && <> in sample {sample}</>} for {labeller}. 🎉
        </p>
      )}

      {status === 'ready' && current && (
        <>
          <ItemCard item={current} />

          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Label actions">
            <button
              type="button"
              onClick={() => setPendingLabel('rumour')}
              aria-pressed={pendingLabel === 'rumour'}
              className="rounded bg-amber-100 px-3 py-2 text-sm font-semibold text-amber-900 focus-visible:ring-2 focus-visible:ring-amber-500 focus-visible:outline-none"
            >
              1 Rumour
            </button>
            <button
              type="button"
              onClick={() => setPendingLabel('tension')}
              aria-pressed={pendingLabel === 'tension'}
              className="rounded bg-orange-100 px-3 py-2 text-sm font-semibold text-orange-900 focus-visible:ring-2 focus-visible:ring-orange-500 focus-visible:outline-none"
            >
              2 Tension
            </button>
            <button
              type="button"
              onClick={() => submitNow('normal', null)}
              className="rounded bg-green-100 px-3 py-2 text-sm font-semibold text-green-900 focus-visible:ring-2 focus-visible:ring-green-500 focus-visible:outline-none"
            >
              3 Normal
            </button>

            {pendingLabel && (
              <span role="status" className="flex items-center gap-2 text-sm text-gray-700">
                Severity:
                {(['low', 'medium', 'high'] as const).map((severity) => (
                  <button
                    key={severity}
                    type="button"
                    onClick={() => submitNow(pendingLabel, severity)}
                    className="rounded border border-gray-300 px-2 py-1 focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none"
                  >
                    {severity[0]} {severity}
                  </button>
                ))}
                <button type="button" onClick={() => setPendingLabel(null)} className="text-gray-500 underline">
                  cancel
                </button>
              </span>
            )}

            <button
              type="button"
              onClick={() => {
                void skip()
                resetPendingInput()
              }}
              className="rounded border border-gray-300 px-3 py-2 text-sm focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none"
            >
              s Skip
            </button>
            <button
              type="button"
              onClick={() => {
                setNotesOpen((open) => !open)
                queueMicrotask(() => notesRef.current?.focus())
              }}
              aria-expanded={notesOpen}
              className="rounded border border-gray-300 px-3 py-2 text-sm focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:outline-none"
            >
              n {notesOpen ? 'Hide notes' : 'Add note'}
            </button>
          </div>

          {notesOpen && (
            <div className="flex flex-col gap-1">
              <label htmlFor="label-notes" className="text-sm font-medium text-gray-800">
                Notes{' '}
                <span className="font-normal text-gray-500">
                  (not sure? pick your best-judgement label above and explain why here)
                </span>
              </label>
              <textarea
                id="label-notes"
                ref={notesRef}
                value={notes}
                onChange={(event) => setNotes(event.target.value.slice(0, 1000))}
                maxLength={1000}
                rows={3}
                className="rounded border border-gray-300 px-3 py-2 text-sm focus:border-blue-500 focus:ring-2 focus:ring-blue-200 focus:outline-none"
              />
              <span className="text-right text-xs text-gray-400">{notes.length}/1000</span>
            </div>
          )}
        </>
      )}

      <GuidePanel />

      {helpOpen && <HelpOverlay onClose={() => setHelpOpen(false)} />}
    </main>
  )
}

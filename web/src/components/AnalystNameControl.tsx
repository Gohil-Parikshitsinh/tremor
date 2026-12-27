import { useId, useState } from 'react'
import { useAnalystName } from '../lib/analystName'

export function AnalystNameControl() {
  const [name, setName] = useAnalystName()
  const [draft, setDraft] = useState(name)
  const inputId = useId()

  return (
    <form
      className="flex items-center gap-2"
      onSubmit={(event) => {
        event.preventDefault()
        setName(draft.trim())
      }}
    >
      <label htmlFor={inputId} className="text-xs font-medium text-[var(--color-ink-muted)]">
        Analyst name
      </label>
      <input
        id={inputId}
        type="text"
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={() => setName(draft.trim())}
        placeholder="e.g. priya.shah"
        className="w-40 rounded border border-[var(--color-border-subtle)] bg-[var(--color-surface)] px-2 py-1 text-sm text-[var(--color-ink)]"
      />
    </form>
  )
}

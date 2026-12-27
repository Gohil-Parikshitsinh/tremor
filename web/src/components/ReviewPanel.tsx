import { useId, useState } from 'react'
import { useAnalystName } from '../lib/analystName'
import { Card } from './States'

const NOTE_MAX_LENGTH = 500

/**
 * Approve/Dismiss, with the analyst name and an optional note. Rendered only
 * on the alert detail screen, below the evidence and reasoning — never in
 * the queue table or on the map — so a review can't happen without first
 * seeing why the alert was raised.
 */
export function ReviewPanel({
  disabled,
  pending,
  onReview,
}: {
  disabled: boolean
  pending: boolean
  onReview: (input: { action: 'approve' | 'dismiss'; reviewedBy: string; note: string }) => void
}) {
  const [analystName, setAnalystName] = useAnalystName()
  const [note, setNote] = useState('')
  const noteId = useId()
  const nameId = useId()
  const nameMissing = analystName.trim().length === 0

  return (
    <Card className="p-4">
      <div className="space-y-3">
        <div>
          <label htmlFor={nameId} className="block text-xs font-medium text-[var(--color-ink-muted)]">
            Reviewer name
          </label>
          <input
            id={nameId}
            type="text"
            value={analystName}
            onChange={(event) => setAnalystName(event.target.value)}
            placeholder="e.g. priya.shah"
            className="mt-1 w-full rounded border border-[var(--color-border-subtle)] bg-[var(--color-surface)] px-2 py-1 text-sm"
          />
          {nameMissing && (
            <p className="mt-1 text-xs text-[var(--color-severity-high)]">
              Enter your name before approving or dismissing.
            </p>
          )}
        </div>

        <div>
          <label htmlFor={noteId} className="block text-xs font-medium text-[var(--color-ink-muted)]">
            Note (optional)
          </label>
          <textarea
            id={noteId}
            value={note}
            maxLength={NOTE_MAX_LENGTH}
            onChange={(event) => setNote(event.target.value)}
            rows={3}
            className="mt-1 w-full rounded border border-[var(--color-border-subtle)] bg-[var(--color-surface)] px-2 py-1 text-sm"
          />
          <p className="mt-1 text-right text-xs text-[var(--color-ink-muted)]">
            {note.length}/{NOTE_MAX_LENGTH}
          </p>
        </div>

        <div className="flex gap-2">
          <button
            type="button"
            disabled={disabled || pending || nameMissing}
            onClick={() => onReview({ action: 'approve', reviewedBy: analystName.trim(), note })}
            className="rounded bg-[var(--color-status-approved)] px-4 py-2 text-sm font-semibold text-white disabled:opacity-40"
          >
            Approve
          </button>
          <button
            type="button"
            disabled={disabled || pending || nameMissing}
            onClick={() => onReview({ action: 'dismiss', reviewedBy: analystName.trim(), note })}
            className="rounded bg-[var(--color-status-dismissed)] px-4 py-2 text-sm font-semibold text-white disabled:opacity-40"
          >
            Dismiss
          </button>
        </div>
      </div>
    </Card>
  )
}

import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import type { AlertCategory, AlertStatus, Severity } from '../api/hooks'
import { useAlertQueue } from '../api/hooks'
import { SeverityBadge, StatusBadge } from '../components/Badge'
import { EmptyState, ErrorState, LoadingState } from '../components/States'
import { relativeTime } from '../lib/relativeTime'

const PAGE_SIZE = 20

export function AlertQueue() {
  const [status, setStatus] = useState<AlertStatus | ''>('pending')
  const [severity, setSeverity] = useState<Severity | ''>('')
  const [category, setCategory] = useState<AlertCategory | ''>('')
  const [district, setDistrict] = useState('')
  const [offset, setOffset] = useState(0)

  const statusId = useId()
  const severityId = useId()
  const categoryId = useId()
  const districtId = useId()

  const queue = useAlertQueue({
    status: status || undefined,
    severity: severity || undefined,
    category: category || undefined,
    district: district || undefined,
    limit: PAGE_SIZE,
    offset,
  })

  function resetAndSet<T>(setter: (value: T) => void) {
    return (value: T) => {
      setOffset(0)
      setter(value)
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Alert queue</h1>

      <form className="flex flex-wrap items-end gap-4" aria-label="Filter the alert queue">
        <div>
          <label htmlFor={statusId} className="block text-xs font-medium text-[var(--color-ink-muted)]">
            Status
          </label>
          <select
            id={statusId}
            value={status}
            onChange={(event) => resetAndSet(setStatus)(event.target.value as AlertStatus | '')}
            className="rounded border border-[var(--color-border-subtle)] bg-[var(--color-surface-raised)] px-2 py-1 text-sm"
          >
            <option value="">All</option>
            <option value="pending">Pending</option>
            <option value="approved">Approved</option>
            <option value="dismissed">Dismissed</option>
          </select>
        </div>
        <div>
          <label htmlFor={severityId} className="block text-xs font-medium text-[var(--color-ink-muted)]">
            Severity
          </label>
          <select
            id={severityId}
            value={severity}
            onChange={(event) => resetAndSet(setSeverity)(event.target.value as Severity | '')}
            className="rounded border border-[var(--color-border-subtle)] bg-[var(--color-surface-raised)] px-2 py-1 text-sm"
          >
            <option value="">All</option>
            <option value="low">Low</option>
            <option value="medium">Medium</option>
            <option value="high">High</option>
          </select>
        </div>
        <div>
          <label htmlFor={categoryId} className="block text-xs font-medium text-[var(--color-ink-muted)]">
            Category
          </label>
          <select
            id={categoryId}
            value={category}
            onChange={(event) => resetAndSet(setCategory)(event.target.value as AlertCategory | '')}
            className="rounded border border-[var(--color-border-subtle)] bg-[var(--color-surface-raised)] px-2 py-1 text-sm"
          >
            <option value="">All</option>
            <option value="rumour">Rumour</option>
            <option value="tension">Tension</option>
          </select>
        </div>
        <div>
          <label htmlFor={districtId} className="block text-xs font-medium text-[var(--color-ink-muted)]">
            District
          </label>
          <input
            id={districtId}
            type="text"
            value={district}
            onChange={(event) => resetAndSet(setDistrict)(event.target.value)}
            placeholder="e.g. Anand"
            className="w-36 rounded border border-[var(--color-border-subtle)] bg-[var(--color-surface-raised)] px-2 py-1 text-sm"
          />
        </div>
      </form>

      {queue.isPending && <LoadingState label="Loading the alert queue" />}
      {queue.isError && (
        <ErrorState message={(queue.error as Error).message} onRetry={() => queue.refetch()} />
      )}
      {queue.data && queue.data.items.length === 0 && (
        <EmptyState title="No alerts match these filters" hint="Try widening the filters above." />
      )}
      {queue.data && queue.data.items.length > 0 && (
        <>
          <table className="w-full border-collapse overflow-hidden rounded-lg border border-[var(--color-border-subtle)] text-sm">
            <caption className="sr-only">Alert queue, sorted pending first then by risk score</caption>
            <thead className="bg-[var(--color-surface)] text-left text-xs uppercase text-[var(--color-ink-muted)]">
              <tr>
                <th scope="col" className="p-3">Story</th>
                <th scope="col" className="p-3">District</th>
                <th scope="col" className="p-3">Category</th>
                <th scope="col" className="p-3">Severity</th>
                <th scope="col" className="p-3">Status</th>
                <th scope="col" className="p-3">Created</th>
              </tr>
            </thead>
            <tbody>
              {queue.data.items.map((alert) => (
                <tr
                  key={alert.id}
                  className="relative border-t border-[var(--color-border-subtle)] hover:bg-[var(--color-surface)]"
                >
                  <td className="p-3 font-medium text-[var(--color-ink)]">
                    <Link to={`/alerts/${alert.id}`} className="static focus:outline-none">
                      <span className="absolute inset-0" aria-hidden="true" />
                      {alert.story_title}
                    </Link>
                  </td>
                  <td className="p-3 text-[var(--color-ink-muted)]">{alert.story_district ?? '—'}</td>
                  <td className="p-3 capitalize text-[var(--color-ink-muted)]">{alert.category}</td>
                  <td className="p-3">
                    <SeverityBadge severity={alert.severity} />
                  </td>
                  <td className="p-3">
                    <StatusBadge status={alert.status} />
                  </td>
                  <td className="p-3 text-[var(--color-ink-muted)]">{relativeTime(alert.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <div className="flex items-center justify-between text-sm text-[var(--color-ink-muted)]">
            <span>
              Showing {offset + 1}–{Math.min(offset + PAGE_SIZE, queue.data.total)} of {queue.data.total}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                className="rounded border border-[var(--color-border-subtle)] px-3 py-1 disabled:opacity-40"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={offset + PAGE_SIZE >= queue.data.total}
                onClick={() => setOffset(offset + PAGE_SIZE)}
                className="rounded border border-[var(--color-border-subtle)] px-3 py-1 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  )
}

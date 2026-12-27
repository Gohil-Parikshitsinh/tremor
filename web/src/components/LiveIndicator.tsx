import type { SocketStatus } from '../lib/useAlertsSocket'

const META: Record<SocketStatus, { label: string; color: string }> = {
  connecting: { label: 'Connecting…', color: 'var(--color-severity-medium)' },
  live: { label: 'Live', color: 'var(--color-status-approved)' },
  reconnecting: { label: 'Reconnecting…', color: 'var(--color-severity-medium)' },
}

export function LiveIndicator({ status }: { status: SocketStatus }) {
  const meta = META[status]
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--color-ink-muted)]" aria-live="polite">
      <span
        aria-hidden="true"
        className="inline-block h-2 w-2 rounded-full"
        style={{ backgroundColor: meta.color }}
      />
      {meta.label}
    </span>
  )
}

import type { Signal } from '../api/hooks'
import { Card } from './States'

const TYPE_LABEL: Record<Signal['type'], string> = {
  spike: 'Spike',
  fast_spread: 'Fast spread',
  provocative_language: 'Provocative language',
  new_claim: 'New claim',
}

const CHART_HEIGHT_PX = 128

/** A simple, accessible score-over-time view: a bar per signal (scaled by
 * score) plus a real `<table>` with the same data, so the chart's
 * information is never canvas/colour-only. */
export function SignalChart({ signals }: { signals: Signal[] }) {
  if (signals.length === 0) {
    return <p className="text-sm text-[var(--color-ink-muted)]">No signals recorded yet.</p>
  }

  const chronological = [...signals].sort(
    (a, b) => new Date(a.window_start).getTime() - new Date(b.window_start).getTime(),
  )

  return (
    <Card className="p-4">
      <div
        className="flex items-end gap-2"
        style={{ height: CHART_HEIGHT_PX }}
        role="presentation"
      >
        {chronological.map((signal) => (
          <div key={signal.id} className="flex flex-1 flex-col items-center justify-end gap-1">
            <div
              className="w-full rounded-t bg-[var(--color-accent)]"
              style={{
                height: Math.round(
                  CHART_HEIGHT_PX * (Math.max(4, signal.score * 100) / 100),
                ),
              }}
            />
            <span className="text-[10px] text-[var(--color-ink-muted)]">
              {new Date(signal.window_end).toLocaleTimeString([], {
                hour: '2-digit',
                minute: '2-digit',
              })}
            </span>
          </div>
        ))}
      </div>

      <table className="mt-4 w-full text-left text-sm">
        <caption className="sr-only">Signals over time, with score and window</caption>
        <thead className="text-xs uppercase text-[var(--color-ink-muted)]">
          <tr>
            <th scope="col" className="pr-4">Type</th>
            <th scope="col" className="pr-4">Score</th>
            <th scope="col">Window</th>
          </tr>
        </thead>
        <tbody>
          {chronological.map((signal) => (
            <tr key={signal.id} className="border-t border-[var(--color-border-subtle)]">
              <td className="pr-4 py-1">{TYPE_LABEL[signal.type]}</td>
              <td className="pr-4 py-1">{signal.score.toFixed(2)}</td>
              <td className="py-1 text-[var(--color-ink-muted)]">
                {new Date(signal.window_start).toLocaleString()} –{' '}
                {new Date(signal.window_end).toLocaleString()}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  )
}

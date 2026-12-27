import type { components } from '../api/schema'
import { Card } from './States'

type Evidence = components['schemas']['Evidence']

function supportLabel(supports: boolean | null | undefined): { label: string; glyph: string } {
  if (supports === true) return { label: 'Supports', glyph: '✓' }
  if (supports === false) return { label: 'Contradicts', glyph: '✕' }
  return { label: 'Unclear', glyph: '?' }
}

export function EvidenceList({ evidence }: { evidence: Evidence[] }) {
  if (evidence.length === 0) {
    return (
      <p className="text-sm text-[var(--color-ink-muted)]">
        No evidence was gathered for this alert.
      </p>
    )
  }

  return (
    <ul className="space-y-3">
      {evidence.map((item, index) => {
        const support = supportLabel(item.supports)
        return (
          <li key={`${item.source}-${index}`}>
            <Card className="p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium text-[var(--color-ink)]">{item.source}</span>
                <span className="inline-flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-[var(--color-ink-muted)]">
                  <span aria-hidden="true">{support.glyph}</span>
                  {support.label}
                </span>
              </div>
              <p className="mt-1 text-sm text-[var(--color-ink)]">{item.snippet}</p>
              {item.url && (
                <a
                  href={item.url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="mt-1 inline-block text-sm text-[var(--color-accent)] underline"
                >
                  Open source
                </a>
              )}
            </Card>
          </li>
        )
      })}
    </ul>
  )
}

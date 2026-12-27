import { Link } from 'react-router-dom'
import type { Hotspot } from '../api/hooks'
import { SeverityBadge } from './Badge'
import { Card } from './States'

/** An accessible, keyboard-reachable list of the same hotspots shown on the
 * map, so the map's information isn't only available by pointing at canvas
 * markers. */
export function HotspotList({ hotspots }: { hotspots: Hotspot[] }) {
  return (
    <Card>
      <ul className="divide-y divide-[var(--color-border-subtle)]">
        {hotspots.map((hotspot) => (
          <li key={hotspot.story_id} className="p-3">
            <Link
              to={`/stories/${hotspot.story_id}`}
              className="flex flex-wrap items-center justify-between gap-2 rounded px-1 py-0.5 hover:underline"
            >
              <span className="font-medium text-[var(--color-ink)]">{hotspot.title}</span>
              <span className="flex items-center gap-2 text-sm text-[var(--color-ink-muted)]">
                {hotspot.district ?? 'Unknown district'} · {hotspot.item_count} items
                {hotspot.severity && <SeverityBadge severity={hotspot.severity} />}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  )
}

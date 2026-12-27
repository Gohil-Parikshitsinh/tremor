import { Link } from 'react-router-dom'
import { SeverityBadge } from '../components/Badge'
import { HotspotMap } from '../components/HotspotMap'
import { StatCard } from '../components/StatCard'
import { Card, EmptyState, ErrorState, LoadingState } from '../components/States'
import { useAlertQueue, useHotspots, useOverview } from '../api/hooks'
import { relativeTime } from '../lib/relativeTime'

export function Overview() {
  const overview = useOverview()
  const hotspots = useHotspots()
  const newestPendingHigh = useAlertQueue({
    status: 'pending',
    severity: 'high',
    limit: 5,
    offset: 0,
  })

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Overview</h1>

      {overview.isPending && <LoadingState label="Loading overview" />}
      {overview.isError && (
        <ErrorState
          message={(overview.error as Error).message}
          onRetry={() => overview.refetch()}
        />
      )}
      {overview.data && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <StatCard label="Pending alerts" value={overview.data.alerts_by_status.pending ?? 0} />
          <StatCard label="High severity alerts" value={overview.data.alerts_by_severity.high ?? 0} />
          <StatCard label="Stories active (24h)" value={overview.data.stories_active_24h} />
          <StatCard label="Items collected (24h)" value={overview.data.items_collected_24h} />
        </div>
      )}

      {overview.data && overview.data.top_districts.length > 0 && (
        <Card className="p-4">
          <h2 className="mb-2 text-lg font-semibold text-[var(--color-ink)]">
            Top districts by pending alerts
          </h2>
          <ul className="flex flex-wrap gap-2">
            {overview.data.top_districts.map((entry) => (
              <li
                key={entry.district}
                className="rounded border border-[var(--color-border-subtle)] px-3 py-1 text-sm"
              >
                {entry.district} — {entry.pending_count}
              </li>
            ))}
          </ul>
        </Card>
      )}

      <section aria-labelledby="overview-map-heading">
        <h2 id="overview-map-heading" className="mb-2 text-lg font-semibold text-[var(--color-ink)]">
          Hotspots
        </h2>
        {hotspots.isPending && <LoadingState label="Loading hotspots" />}
        {hotspots.isError && (
          <ErrorState message={(hotspots.error as Error).message} onRetry={() => hotspots.refetch()} />
        )}
        {hotspots.data && hotspots.data.length === 0 && (
          <EmptyState title="No hotspots yet" hint="Hotspots appear once a story has a known location." />
        )}
        {hotspots.data && hotspots.data.length > 0 && (
          <HotspotMap hotspots={hotspots.data} heightClassName="h-72" />
        )}
      </section>

      <section aria-labelledby="overview-queue-heading">
        <h2 id="overview-queue-heading" className="mb-2 text-lg font-semibold text-[var(--color-ink)]">
          Newest pending high-severity alerts
        </h2>
        {newestPendingHigh.isPending && <LoadingState label="Loading alerts" />}
        {newestPendingHigh.isError && (
          <ErrorState
            message={(newestPendingHigh.error as Error).message}
            onRetry={() => newestPendingHigh.refetch()}
          />
        )}
        {newestPendingHigh.data && newestPendingHigh.data.items.length === 0 && (
          <EmptyState title="Nothing urgent" hint="No pending high-severity alerts right now." />
        )}
        {newestPendingHigh.data && newestPendingHigh.data.items.length > 0 && (
          <Card>
            <ul className="divide-y divide-[var(--color-border-subtle)]">
              {newestPendingHigh.data.items.map((alert) => (
                <li key={alert.id} className="p-3">
                  <Link
                    to={`/alerts/${alert.id}`}
                    className="flex flex-wrap items-center justify-between gap-2 rounded px-1 py-0.5 hover:underline"
                  >
                    <span className="font-medium text-[var(--color-ink)]">{alert.story_title}</span>
                    <span className="flex items-center gap-2 text-sm text-[var(--color-ink-muted)]">
                      <SeverityBadge severity={alert.severity} />
                      {relativeTime(alert.created_at)}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </section>
    </div>
  )
}

import { Link, useParams } from 'react-router-dom'
import { useStory, useStoryAlerts, useStoryItems, useStorySignals } from '../api/hooks'
import { SeverityBadge, StatusBadge } from '../components/Badge'
import { SignalChart } from '../components/SignalChart'
import { Card, EmptyState, ErrorState, LoadingState } from '../components/States'
import { relativeTime } from '../lib/relativeTime'

const LANGUAGE_LABEL: Record<string, string> = {
  en: 'English',
  hi: 'Hindi',
  gu: 'Gujarati',
  hinglish: 'Hinglish',
}

export function StoryDetail() {
  const { storyId } = useParams<{ storyId: string }>()
  const story = useStory(storyId)
  const items = useStoryItems(storyId)
  const signals = useStorySignals(storyId)
  const alerts = useStoryAlerts(storyId)

  if (story.isPending) return <LoadingState label="Loading story" />
  if (story.isError) {
    return <ErrorState message={(story.error as Error).message} onRetry={() => story.refetch()} />
  }
  const data = story.data

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-[var(--color-ink)]">{data.title}</h1>
      <Card className="p-4">
        <p className="text-sm text-[var(--color-ink)]">{data.summary}</p>
        <p className="mt-2 text-sm text-[var(--color-ink-muted)]">
          {data.district ?? 'Unknown district'} · {data.item_count} items · first seen{' '}
          {relativeTime(data.first_seen)} · last seen {relativeTime(data.last_seen)}
        </p>
      </Card>

      <section aria-labelledby="signals-heading">
        <h2 id="signals-heading" className="mb-2 text-lg font-semibold text-[var(--color-ink)]">
          Signals over time
        </h2>
        {signals.isPending && <LoadingState label="Loading signals" />}
        {signals.isError && (
          <ErrorState message={(signals.error as Error).message} onRetry={() => signals.refetch()} />
        )}
        {signals.data && <SignalChart signals={signals.data} />}
      </section>

      <section aria-labelledby="linked-alerts-heading">
        <h2 id="linked-alerts-heading" className="mb-2 text-lg font-semibold text-[var(--color-ink)]">
          Linked alerts
        </h2>
        {alerts.isPending && <LoadingState label="Loading linked alerts" />}
        {alerts.isError && (
          <ErrorState message={(alerts.error as Error).message} onRetry={() => alerts.refetch()} />
        )}
        {alerts.data && alerts.data.length === 0 && (
          <EmptyState title="No alerts linked to this story yet" />
        )}
        {alerts.data && alerts.data.length > 0 && (
          <Card>
            <ul className="divide-y divide-[var(--color-border-subtle)]">
              {alerts.data.map((alert) => (
                <li key={alert.id} className="p-3">
                  <Link
                    to={`/alerts/${alert.id}`}
                    className="flex flex-wrap items-center justify-between gap-2 rounded px-1 py-0.5 hover:underline"
                  >
                    <span className="flex items-center gap-2">
                      <SeverityBadge severity={alert.severity} />
                      <StatusBadge status={alert.status} />
                    </span>
                    <span className="text-sm text-[var(--color-ink-muted)]">
                      {relativeTime(alert.created_at)}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </section>

      <section aria-labelledby="items-heading">
        <h2 id="items-heading" className="mb-2 text-lg font-semibold text-[var(--color-ink)]">
          Items timeline
        </h2>
        {items.isPending && <LoadingState label="Loading items" />}
        {items.isError && (
          <ErrorState message={(items.error as Error).message} onRetry={() => items.refetch()} />
        )}
        {items.data && items.data.items.length === 0 && <EmptyState title="No items yet" />}
        {items.data && items.data.items.length > 0 && (
          <Card>
            <ul className="divide-y divide-[var(--color-border-subtle)]">
              {items.data.items.map((item) => (
                <li key={item.id} className="p-3">
                  <p className="text-sm text-[var(--color-ink)]">{item.text}</p>
                  <p className="mt-1 text-xs text-[var(--color-ink-muted)]">
                    {item.source_type} · {LANGUAGE_LABEL[item.language] ?? item.language} ·{' '}
                    {relativeTime(item.published_at)}
                  </p>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </section>
    </div>
  )
}

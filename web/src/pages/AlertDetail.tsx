import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useAlert, useReviewAlert, useStory } from '../api/hooks'
import { SeverityBadge, StatusBadge } from '../components/Badge'
import { EvidenceList } from '../components/EvidenceList'
import { HotspotMap } from '../components/HotspotMap'
import { ReasoningTimeline } from '../components/ReasoningTimeline'
import { ReviewPanel } from '../components/ReviewPanel'
import { Card, ErrorState, LoadingState } from '../components/States'

export function AlertDetail() {
  const { alertId } = useParams<{ alertId: string }>()
  const alert = useAlert(alertId)
  const story = useStory(alert.data?.story_id)
  const review = useReviewAlert()
  const [reviewError, setReviewError] = useState<string | null>(null)
  const [reviewDone, setReviewDone] = useState<'approve' | 'dismiss' | null>(null)

  if (alert.isPending) return <LoadingState label="Loading alert" />
  if (alert.isError) {
    return <ErrorState message={(alert.error as Error).message} onRetry={() => alert.refetch()} />
  }
  const data = alert.data
  const storyData = story.data
  const storyArea = storyData?.area

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Alert detail</h1>
        <Link to="/alerts" className="text-sm text-[var(--color-accent)] underline">
          Back to queue
        </Link>
      </div>

      <Card className="p-4">
        <div className="flex flex-wrap items-center gap-3">
          <SeverityBadge severity={data.severity} />
          <StatusBadge status={data.status} />
          <span className="text-sm text-[var(--color-ink-muted)]">
            Risk score {data.risk_score.toFixed(2)} · {data.category}
          </span>
        </div>
        {storyData && (
          <h2 className="mt-2 text-lg font-semibold text-[var(--color-ink)]">
            {storyData.title}{' '}
            <span className="text-sm font-normal text-[var(--color-ink-muted)]">
              {storyData.district ? `· ${storyData.district}` : ''}
            </span>
          </h2>
        )}
        <p className="mt-1 text-sm">
          <Link
            to={`/stories/${data.story_id}`}
            className="font-medium text-[var(--color-accent)] underline"
          >
            View full story
          </Link>
        </p>
        {data.reviewed_by && (
          <p className="mt-2 text-sm text-[var(--color-ink-muted)]">
            Reviewed by {data.reviewed_by}
            {data.reviewed_at ? ` on ${new Date(data.reviewed_at).toLocaleString()}` : ''}
          </p>
        )}
        {storyArea && storyData && (
          <div className="mt-3">
            <HotspotMap
              heightClassName="h-48"
              hotspots={[
                {
                  story_id: storyData.id,
                  title: storyData.title,
                  lon: storyArea.at(0) ?? 0,
                  lat: storyArea.at(1) ?? 0,
                  district: storyData.district ?? null,
                  item_count: storyData.item_count,
                  risk_score: data.risk_score,
                  severity: data.severity,
                  category: data.category,
                },
              ]}
            />
          </div>
        )}
      </Card>

      <section aria-labelledby="evidence-heading">
        <h2 id="evidence-heading" className="mb-2 text-lg font-semibold text-[var(--color-ink)]">
          Evidence
        </h2>
        <EvidenceList evidence={data.evidence ?? []} />
      </section>

      <section aria-labelledby="reasoning-heading">
        <h2 id="reasoning-heading" className="mb-2 text-lg font-semibold text-[var(--color-ink)]">
          Agent reasoning
        </h2>
        <ReasoningTimeline steps={data.reasoning ?? []} />
      </section>

      {reviewDone && (
        <p role="status" className="text-sm font-medium text-[var(--color-status-approved)]">
          Alert {reviewDone === 'approve' ? 'approved' : 'dismissed'}.
        </p>
      )}
      {reviewError && <ErrorState message={reviewError} />}

      <section aria-labelledby="review-heading">
        <h2 id="review-heading" className="mb-2 text-lg font-semibold text-[var(--color-ink)]">
          Review
        </h2>
        <ReviewPanel
          disabled={data.status !== 'pending'}
          pending={review.isPending}
          onReview={({ action, reviewedBy, note }) => {
            if (!alertId) return
            setReviewError(null)
            review.mutate(
              { alertId, action, reviewedBy, note: note || undefined },
              {
                onSuccess: () => {
                  setReviewDone(action)
                },
                onError: (error) => {
                  setReviewError((error as Error).message)
                },
              },
            )
          }}
        />
      </section>
    </div>
  )
}

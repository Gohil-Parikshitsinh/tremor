import { useHotspots } from '../api/hooks'
import { HotspotList } from '../components/HotspotList'
import { HotspotMap } from '../components/HotspotMap'
import { EmptyState, ErrorState, LoadingState } from '../components/States'

export function MapPage() {
  const hotspots = useHotspots()

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Map</h1>

      {hotspots.isPending && <LoadingState label="Loading hotspots" />}
      {hotspots.isError && (
        <ErrorState message={(hotspots.error as Error).message} onRetry={() => hotspots.refetch()} />
      )}
      {hotspots.data && hotspots.data.length === 0 && (
        <EmptyState
          title="No hotspots yet"
          hint="A story needs a known location before it appears here."
        />
      )}
      {hotspots.data && hotspots.data.length > 0 && (
        <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
          <HotspotMap hotspots={hotspots.data} heightClassName="h-[32rem]" />
          <div>
            <h2 className="mb-2 text-lg font-semibold text-[var(--color-ink)]">
              Hotspots (list view)
            </h2>
            <HotspotList hotspots={hotspots.data} />
          </div>
        </div>
      )}
    </div>
  )
}

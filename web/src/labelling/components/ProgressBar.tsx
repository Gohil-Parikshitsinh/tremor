import type { ProgressResponse } from '../types'

export function ProgressBar({ progress }: { progress: ProgressResponse | undefined }) {
  if (!progress) {
    return <p className="text-sm text-gray-500">Loading progress…</p>
  }

  const total = progress.sample_total ?? progress.scope
  const done = progress.labelled
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0

  return (
    <div role="group" aria-label="Labelling progress" className="flex flex-col gap-1">
      <div className="flex items-center justify-between text-sm text-gray-700">
        <span>
          {done} / {total} labelled
          {progress.sample && <> (sample {progress.sample})</>}
        </span>
        <span className="flex gap-3 text-xs text-gray-500">
          <span>rumour {progress.by_label.rumour}</span>
          <span>tension {progress.by_label.tension}</span>
          <span>normal {progress.by_label.normal}</span>
        </span>
      </div>
      <div
        className="h-2 w-full overflow-hidden rounded bg-gray-200"
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div className="h-full bg-blue-600 transition-all" style={{ width: `${pct}%` }} />
      </div>
    </div>
  )
}

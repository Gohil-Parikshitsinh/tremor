import { useState } from 'react'

interface SetupScreenProps {
  initialLabeller: string
  initialSample: string
  onStart: (labeller: string, sample: string) => void
}

/** Asked once per browser: labeller name (kept in localStorage) and which
 * sample file to work from. An empty sample means "no sample filter" — the
 * labeller works straight through every item, oldest first. */
export function SetupScreen({ initialLabeller, initialSample, onStart }: SetupScreenProps) {
  const [labeller, setLabeller] = useState(initialLabeller)
  const [sample, setSample] = useState(initialSample)

  const canStart = labeller.trim().length > 0

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-6 p-6">
      <div>
        <h1 className="text-2xl font-semibold text-gray-900">Tremor labelling</h1>
        <p className="mt-1 text-sm text-gray-600">
          Label items as <strong>rumour</strong>, <strong>tension</strong> or{' '}
          <strong>normal</strong> per docs/LABELLING_GUIDE.md.
        </p>
      </div>

      <form
        className="flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault()
          if (canStart) onStart(labeller.trim(), sample.trim())
        }}
      >
        <label className="flex flex-col gap-1 text-sm font-medium text-gray-800">
          Your name
          <input
            autoFocus
            className="rounded border border-gray-300 px-3 py-2 text-base focus:border-blue-500 focus:ring-2 focus:ring-blue-200 focus:outline-none"
            value={labeller}
            onChange={(event) => setLabeller(event.target.value)}
            placeholder="e.g. priya"
            aria-required="true"
          />
        </label>

        <label className="flex flex-col gap-1 text-sm font-medium text-gray-800">
          Sample to work from (optional)
          <input
            className="rounded border border-gray-300 px-3 py-2 text-base focus:border-blue-500 focus:ring-2 focus:ring-blue-200 focus:outline-none"
            value={sample}
            onChange={(event) => setSample(event.target.value)}
            placeholder="e.g. v1 — leave blank to label everything"
          />
          <span className="text-xs font-normal text-gray-500">
            Matches a file written by <code>make label-sample NAME=&lt;name&gt;</code>.
          </span>
        </label>

        <button
          type="submit"
          disabled={!canStart}
          className="rounded bg-blue-600 px-4 py-2 font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
        >
          Start labelling
        </button>
      </form>
    </main>
  )
}

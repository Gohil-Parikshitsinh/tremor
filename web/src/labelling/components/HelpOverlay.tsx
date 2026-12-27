const SHORTCUTS: [string, string][] = [
  ['1', 'Label rumour (then choose severity)'],
  ['2', 'Label tension (then choose severity)'],
  ['3', 'Label normal (no severity)'],
  ['l / m / h', 'Severity: low / medium / high'],
  ['n', 'Open/focus notes'],
  ['s', 'Skip (comes back later, not lost)'],
  ['u', 'Undo last label'],
  ['?', 'Toggle this help'],
  ['Esc', 'Cancel pending severity choice / close notes or help'],
]

export function HelpOverlay({ onClose }: { onClose: () => void }) {
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Keyboard shortcuts"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-sm rounded-lg bg-white p-6 shadow-lg"
        onClick={(event) => event.stopPropagation()}
      >
        <h2 className="mb-4 text-lg font-semibold text-gray-900">Keyboard shortcuts</h2>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
          {SHORTCUTS.map(([key, description]) => (
            <div key={key} className="contents">
              <dt>
                <kbd className="rounded border border-gray-300 bg-gray-50 px-1.5 py-0.5 font-mono">
                  {key}
                </kbd>
              </dt>
              <dd className="text-gray-700">{description}</dd>
            </div>
          ))}
        </dl>
        <button
          type="button"
          autoFocus
          onClick={onClose}
          className="mt-5 w-full rounded bg-gray-100 px-3 py-2 text-sm font-medium text-gray-800"
        >
          Close
        </button>
      </div>
    </div>
  )
}

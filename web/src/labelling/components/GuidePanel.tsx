import { useState } from 'react'

const FULL_GUIDE_URL =
  'https://github.com/Gohil-Parikshitsinh/tremor/blob/main/docs/LABELLING_GUIDE.md'

/** A collapsible summary of docs/LABELLING_GUIDE.md, kept in the labelling UI
 * so a labeller doesn't have to alt-tab to a second window for the common
 * cases. The full guide (with every worked example) is one link away. */
export function GuidePanel() {
  const [open, setOpen] = useState(false)

  return (
    <aside className="rounded-lg border border-gray-200 bg-white text-sm">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-controls="guide-panel-body"
        className="flex w-full items-center justify-between px-4 py-3 text-left font-semibold text-gray-800"
      >
        <span>Labelling guide (summary)</span>
        <span aria-hidden="true">{open ? '−' : '+'}</span>
      </button>

      {open && (
        <div id="guide-panel-body" className="flex flex-col gap-3 border-t border-gray-100 px-4 py-3 text-gray-700">
          <div>
            <p className="font-semibold">Rumour</p>
            <p>
              Unverified/false hazard claim presented as fact or urgent warning, no credible named
              source. Severity: low (isolated) / medium (spreading, alarmed) / high (fast wide
              spread, incitement language, or confirmed confrontation).
            </p>
          </div>
          <div>
            <p className="font-semibold">Tension</p>
            <p>
              A real or plausible escalating conflict between people/groups — the risk is the
              conflict itself, not a disputed fact. Severity scales the same way.
            </p>
          </div>
          <div>
            <p className="font-semibold">Normal</p>
            <p>Routine news/civic/weather/sport/culture. No severity.</p>
          </div>
          <div>
            <p className="font-semibold">Edge cases</p>
            <ul className="list-disc space-y-1 pl-5">
              <li>Satire is normal, unless people are reacting as if it were real.</li>
              <li>
                Old news re-shared as if current is a rumour about the false &quot;this is
                happening now&quot; implication.
              </li>
              <li>An official denial doesn&apos;t make a rumour normal.</li>
              <li>An opinion/prediction with no falsifiable claim is normal.</li>
            </ul>
          </div>
          <div>
            <p className="font-semibold">Ethics</p>
            <p>
              Label the claim and the risk, never an identity (religion, caste, community,
              party). If you can&apos;t label without naming a group, write that in notes instead
              of guessing.
            </p>
          </div>
          <div>
            <p className="font-semibold">Not sure?</p>
            <p>
              Never leave an item unlabelled. Pick your best-judgement label and press{' '}
              <kbd>n</kbd> to add a note explaining the uncertainty (e.g. &quot;uncertain
              translation&quot;) so a reviewer can double-check later.
            </p>
          </div>
          <a
            href={FULL_GUIDE_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="text-blue-600 underline"
          >
            Read the full guide ↗
          </a>
        </div>
      )}
    </aside>
  )
}

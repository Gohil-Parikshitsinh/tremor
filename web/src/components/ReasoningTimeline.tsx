import { useState } from 'react'
import type { components } from '../api/schema'
import { Card } from './States'

type AgentStep = components['schemas']['AgentStep']

function StepDetails({ step }: { step: AgentStep }) {
  const [open, setOpen] = useState(false)
  const hasDetails =
    Object.keys(step.input ?? {}).length > 0 || Object.keys(step.output ?? {}).length > 0

  return (
    <li className="relative border-l-2 border-[var(--color-border-subtle)] pb-4 pl-4 last:pb-0">
      <span
        aria-hidden="true"
        className="absolute -left-[5px] top-1 h-2.5 w-2.5 rounded-full bg-[var(--color-accent)]"
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium text-[var(--color-ink)]">
          {step.agent} · {step.action}
        </span>
        <time className="text-xs text-[var(--color-ink-muted)]" dateTime={step.timestamp}>
          {new Date(step.timestamp).toLocaleString()}
        </time>
      </div>
      {hasDetails && (
        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
          className="mt-1 text-xs font-medium text-[var(--color-accent)] underline"
        >
          {open ? 'Hide details' : 'Show details'}
        </button>
      )}
      {open && (
        <pre className="mt-2 overflow-x-auto rounded bg-[var(--color-surface)] p-2 text-xs text-[var(--color-ink)]">
          {JSON.stringify({ input: step.input, output: step.output }, null, 2)}
        </pre>
      )}
    </li>
  )
}

export function ReasoningTimeline({ steps }: { steps: AgentStep[] }) {
  if (steps.length === 0) {
    return (
      <p className="text-sm text-[var(--color-ink-muted)]">
        No agent reasoning was recorded for this alert.
      </p>
    )
  }

  return (
    <Card className="p-4">
      <ol className="space-y-0">
        {steps.map((step, index) => (
          <StepDetails key={`${step.agent}-${step.action}-${index}`} step={step} />
        ))}
      </ol>
    </Card>
  )
}

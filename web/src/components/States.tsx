import type { ReactNode } from 'react'

export function LoadingState({ label }: { label: string }) {
  return (
    <div
      role="status"
      aria-busy="true"
      className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-surface-raised)] p-6 text-sm text-[var(--color-ink-muted)]"
    >
      {label}…
    </div>
  )
}

export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="rounded-lg border border-dashed border-[var(--color-border-subtle)] bg-[var(--color-surface-raised)] p-6 text-center">
      <p className="font-medium text-[var(--color-ink)]">{title}</p>
      {hint && <p className="mt-1 text-sm text-[var(--color-ink-muted)]">{hint}</p>}
    </div>
  )
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div
      role="alert"
      className="rounded-lg border border-[var(--color-severity-high)] bg-[var(--color-severity-high-bg)] p-6"
    >
      <p className="font-medium text-[var(--color-severity-high)]">Something went wrong</p>
      <p className="mt-1 text-sm text-[var(--color-severity-high)]">{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 rounded border border-current px-3 py-1 text-sm font-medium text-[var(--color-severity-high)] hover:bg-white/40"
        >
          Retry
        </button>
      )}
    </div>
  )
}

export function Card({ children, className = '' }: { children: ReactNode; className?: string }) {
  return (
    <div
      className={`rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-surface-raised)] shadow-sm ${className}`}
    >
      {children}
    </div>
  )
}

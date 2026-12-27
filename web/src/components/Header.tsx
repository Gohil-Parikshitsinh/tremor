import { NavLink } from 'react-router-dom'
import { AnalystNameControl } from './AnalystNameControl'
import { LiveIndicator } from './LiveIndicator'
import type { SocketStatus } from '../lib/useAlertsSocket'
import { useTheme } from '../lib/theme'

const NAV_ITEMS = [
  { to: '/', label: 'Overview', end: true },
  { to: '/map', label: 'Map' },
  { to: '/alerts', label: 'Alerts' },
]

function navClassName({ isActive }: { isActive: boolean }) {
  const base = 'rounded px-3 py-1.5 text-sm font-medium'
  return isActive
    ? `${base} bg-[var(--color-accent)] text-[var(--color-accent-ink)]`
    : `${base} text-[var(--color-ink-muted)] hover:text-[var(--color-ink)]`
}

export function Header({ socketStatus }: { socketStatus: SocketStatus }) {
  const [theme, toggleTheme] = useTheme()

  return (
    <header className="sticky top-0 z-10 border-b border-[var(--color-border-subtle)] bg-[var(--color-surface-raised)]">
      <div className="mx-auto flex max-w-screen-2xl flex-wrap items-center gap-4 px-4 py-3 md:px-6">
        <span className="text-lg font-semibold text-[var(--color-ink)]">Tremor</span>
        <nav aria-label="Main" className="flex items-center gap-1">
          {NAV_ITEMS.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} className={navClassName}>
              {item.label}
            </NavLink>
          ))}
          <a
            href="/label.html"
            className="rounded px-3 py-1.5 text-sm font-medium text-[var(--color-ink-muted)] hover:text-[var(--color-ink)]"
          >
            Labelling tool
          </a>
        </nav>
        <div className="ml-auto flex items-center gap-4">
          <LiveIndicator status={socketStatus} />
          <AnalystNameControl />
          <button
            type="button"
            onClick={toggleTheme}
            aria-pressed={theme === 'dark'}
            className="rounded border border-[var(--color-border-subtle)] px-2 py-1 text-xs font-medium text-[var(--color-ink-muted)] hover:text-[var(--color-ink)]"
          >
            {theme === 'dark' ? 'Light mode' : 'Dark mode'}
          </button>
        </div>
      </div>
      <p className="mx-auto max-w-screen-2xl px-4 pb-2 text-xs text-[var(--color-ink-muted)] md:px-6">
        There is no login yet — the analyst name above is stored only in this browser and is used
        to record who reviewed each alert.
      </p>
    </header>
  )
}

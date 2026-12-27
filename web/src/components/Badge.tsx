import type { AlertStatus, Severity } from '../api/hooks'

const SEVERITY_META: Record<Severity, { label: string; glyph: string; cls: string }> = {
  low: { label: 'Low', glyph: '○', cls: 'severity-low' },
  medium: { label: 'Medium', glyph: '▲', cls: 'severity-medium' },
  high: { label: 'High', glyph: '■■', cls: 'severity-high' },
}

const STATUS_META: Record<AlertStatus, { label: string; glyph: string; cls: string }> = {
  pending: { label: 'Pending', glyph: '◷', cls: 'status-pending' },
  approved: { label: 'Approved', glyph: '✓', cls: 'status-approved' },
  dismissed: { label: 'Dismissed', glyph: '✕', cls: 'status-dismissed' },
}

const COLOR_VARS: Record<string, string> = {
  'severity-low': 'var(--color-severity-low)',
  'severity-medium': 'var(--color-severity-medium)',
  'severity-high': 'var(--color-severity-high)',
  'status-pending': 'var(--color-status-pending)',
  'status-approved': 'var(--color-status-approved)',
  'status-dismissed': 'var(--color-status-dismissed)',
}
const BG_VARS: Record<string, string> = {
  'severity-low': 'var(--color-severity-low-bg)',
  'severity-medium': 'var(--color-severity-medium-bg)',
  'severity-high': 'var(--color-severity-high-bg)',
  'status-pending': 'var(--color-status-pending-bg)',
  'status-approved': 'var(--color-status-approved-bg)',
  'status-dismissed': 'var(--color-status-dismissed-bg)',
}

/** Severity or status, always shown as a glyph + text label so colour is
 * never the only carrier of meaning (contrast-checked, AA). */
function BadgeBase({ label, glyph, cls }: { label: string; glyph: string; cls: string }) {
  return (
    <span
      className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-semibold tracking-wide uppercase"
      style={{ color: COLOR_VARS[cls], backgroundColor: BG_VARS[cls] }}
    >
      <span aria-hidden="true">{glyph}</span>
      {label}
    </span>
  )
}

export function SeverityBadge({ severity }: { severity: Severity }) {
  const meta = SEVERITY_META[severity] ?? SEVERITY_META.low
  return <BadgeBase label={meta.label} glyph={meta.glyph} cls={meta.cls} />
}

export function StatusBadge({ status }: { status: AlertStatus }) {
  const meta = STATUS_META[status] ?? STATUS_META.pending
  return <BadgeBase label={meta.label} glyph={meta.glyph} cls={meta.cls} />
}

# Dashboard design (Phase C)

A calm, information-dense analyst console. The job on every screen is to let
someone triage quickly without missing why an alert was raised.

## Layout

- A fixed top header (nav: Overview / Map / Alerts / height ~56px) across
  every screen, with the live-connection indicator and the Analyst-name
  control on the right.
- Below it, a `max-w-screen-2xl` content area with consistent `p-4 md:p-6`
  padding. Tables and the alert queue use the full width; detail screens use
  a two-column layout (content + a narrower evidence/review rail) above
  `lg`, stacking to one column below it.
- Cards: `rounded-lg border border-neutral-200 dark:border-neutral-800 bg-white
  dark:bg-neutral-900 shadow-sm`.

## Type scale

| Token | Size/weight | Use |
|---|---|---|
| `display` | 1.5rem / 600 | Screen titles |
| `heading` | 1.125rem / 600 | Card/section titles |
| `body` | 0.9375rem / 400 | Default text |
| `small` | 0.8125rem / 400 | Metadata, timestamps |
| `mono-tiny` | 0.75rem / 500, tracking-wide, uppercase | Badges |

Font: system UI stack (no webfont download dependency, keeps the demo robust
offline). Line height 1.5 for body text, 1.25 for headings.

## Colour tokens

Defined as Tailwind theme tokens (`web/src/index.css`, `@theme`) so light and
dark mode derive from the same names:

- `surface` / `surface-raised` — page / card background
- `ink` / `ink-muted` — primary / secondary text
- `border-subtle`
- `accent` — brand/interactive (links, primary buttons, focus ring)
- Severity (always paired with a non-colour cue, never colour alone):
  - `severity-low` — slate, cue: a single outlined circle "○"
  - `severity-medium` — amber, cue: a half-filled triangle "▲"
  - `severity-high` — red, cue: a filled double-bar "▮▮" / "!!"
- Status:
  - `status-pending` — blue, cue: a clock glyph + "PENDING" text
  - `status-approved` — green, cue: a check glyph + "APPROVED" text
  - `status-dismissed` — neutral grey, cue: an x glyph + "DISMISSED" text

All badges render as **glyph + uppercase text label**, colour is decoration
only; verified by the axe colour-contrast rule (AA) plus manual review (no
rule catches "colour-only meaning", hence the glyph+text policy applied to
every badge component).

Dark mode: Tailwind `dark:` variant driven by a `dark` class on `<html>`,
toggled by `prefers-color-scheme` initially and (future) a user toggle; all
tokens have a `dark:` pair so no screen is "forgotten".

## Components

- `Badge` (severity/status) — glyph + label, shared by queue, detail, map popup.
- `StatCard` — big number + label + optional trend caption (Overview).
- `DataTable` semantics via a real `<table>` (Alert queue) — not a `<div>`
  grid — for native keyboard/AT support; row is a `<tr>` with a single
  focusable control spanning it (button role) so Enter/Space opens detail.
- `HotspotMap` — Leaflet map, marker radius scaled by `item_count`
  (sqrt scale, clamped), colour by highest severity, **and** a shape/count
  badge on each marker (never colour alone).
- `EvidenceList` — each item: source, snippet, link (if present), and a
  supports/contradicts/unclear badge.
- `ReasoningTimeline` — vertical timeline of `AgentStep`s (agent, action,
  timestamp, expandable input/output).
- `ReviewPanel` — analyst name (from the shared setting, editable), optional
  note (max 500 chars, counted), Approve / Dismiss buttons. Rendered **only**
  on the Alert detail screen, below evidence + reasoning.
- `LiveIndicator` — small dot + text: "live" (green dot) / "reconnecting…"
  (amber dot, animated) / "offline" (red dot) — dot is decorative, text is
  the real signal.

## Accessibility rules applied everywhere

- Every actionable element is a real `<button>`/`<a>`, reachable by Tab, with
  a visible `:focus-visible` ring (`outline` token, not `outline: none`).
- All form controls have a `<label>` (filters, analyst name, note).
- Live regions: the "live/reconnecting" indicator and toast-style save
  confirmations use `aria-live="polite"`.
- Map markers are also listed in an accessible sibling list (hotspot table)
  so map content isn't keyboard/screen-reader-only-via-canvas.
- Target: zero serious/critical axe violations on every screen.

## Empty / loading / error

Every data-fetching screen has three extra states besides the happy path:
a skeleton/spinner with `aria-busy`, a neutral empty-state card with
guidance text (never blank), and an error card with the message and a retry
button. No screen fakes data to avoid an empty state.

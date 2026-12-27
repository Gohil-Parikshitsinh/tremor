import type { LabelItem } from '../types'

const LANG_NAMES: Record<string, string> = {
  en: 'English',
  hi: 'Hindi',
  gu: 'Gujarati',
  hinglish: 'Hinglish',
}

const LANG_TAG: Record<string, string> = {
  en: 'en',
  hi: 'hi',
  gu: 'gu',
  hinglish: 'hi-Latn',
}

function formatPublishedAt(iso: string): string {
  try {
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: 'medium',
      timeStyle: 'short',
    }).format(new Date(iso))
  } catch {
    return iso
  }
}

/** Shows exactly what a labeller needs and nothing a model or the sampling
 * design chose for them: no inflammatory_score, no stratum, no author. The
 * `LabelItem` type this renders has no author field at all (see
 * api/src/api/schemas/labels.py's `LabelItem`), so there's nothing to
 * accidentally leak here. */
export function ItemCard({ item }: { item: LabelItem }) {
  return (
    <article
      aria-label="Item to label"
      className="rounded-lg border border-gray-200 bg-white p-6 shadow-sm"
    >
      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs font-medium text-gray-500 uppercase">
        <span className="rounded bg-gray-100 px-2 py-0.5">
          {LANG_NAMES[item.language] ?? item.language}
        </span>
        <span className="rounded bg-gray-100 px-2 py-0.5">{item.source_type}</span>
        <span>{formatPublishedAt(item.published_at)}</span>
      </div>

      <p
        lang={LANG_TAG[item.language] ?? undefined}
        className="labelling-item-text text-xl leading-relaxed whitespace-pre-wrap text-gray-900"
      >
        {item.text}
      </p>

      {item.url && (
        <a
          href={item.url}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-4 inline-block text-sm text-blue-600 underline"
        >
          Open original ↗
        </a>
      )}
    </article>
  )
}

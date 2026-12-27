# fixtures/

Synthetic data only. No real people's posts, names, phone numbers or usernames are
collected or committed here; every post, handle and outlet name below is invented.

## `gazetteer_gujarat.csv`

All 33 Gujarat districts plus a selection of well-known cities and towns, in
English, Hindi and Gujarati, with approximate coordinates. Columns:

| column     | meaning                                              |
|------------|-------------------------------------------------------|
| `name`     | canonical English name                                 |
| `name_hi`  | Hindi (Devanagari) name                                |
| `name_gu`  | Gujarati name                                          |
| `aliases`  | `;`-separated alternate names (e.g. `Vadodara;Baroda`) |
| `kind`     | `state` \| `district` \| `city` \| `town` \| `area`    |
| `district` | the district this place belongs to (itself, for a `district` row) |
| `lat`, `lon` | WGS84 coordinates                                    |

Coordinates for the major cities (Ahmedabad, Surat, Vadodara, Rajkot, Bhavnagar,
Jamnagar, Gandhinagar, Junagadh, Anand, Mehsana, Bharuch, Navsari, Porbandar) are
well-known and used as-is. Coordinates for the remaining, smaller district
headquarters and towns are best-effort approximations (rounded from general
knowledge, not a surveyed source) — see `docs/DECISIONS.md` (P0-004) before
relying on their precision for anything beyond this skeleton.

## `synthetic_items.jsonl`

~200 synthetic posts across 4 invented source types (`rss`, `reddit`, `youtube`,
`telegram`) and 4 languages (`en`, `hi` in Devanagari, `gu` in Gujarati script,
`hinglish`), spread over a 48-hour window starting 2026-01-05 06:00 UTC. One
line per post, each with: `source_type`, `source_name`, `external_id`, `url`,
`author_handle`, `text`, `language`, `published_at`. This is exactly what
`contracts.fakes.FakeConnector.from_jsonl` reads.

It contains:

- **One planted rumour story** (`external_id` `syn-0001`..`syn-0047`): an invented,
  false claim that the municipal water supply is contaminated, starting in Anand
  and spreading to Vadodara, Nadiad and Bharuch with rising volume over ~20
  hours, followed by an official denial (`syn-0047` — the last rumour-story
  post is the Anand Municipal Corporation's statement).
- **One genuine tension story** (`syn-0048`..`syn-0064`): an invented local
  dispute — vendors arguing over market-stall placement in Rajkot — escalating
  into more inflammatory language and a police response over several hours.
- **The rest** (`syn-0065`..`syn-0200`): routine civic updates, weather, sports
  and culture chatter across Gujarat's cities, unrelated to either planted
  story.

(These boundaries were off by one — `syn-0048` was originally documented and
coded as the rumour story's last item, but it's actually the tension story's
first — until Phase B's real `Geocoder` correctly geocoded it into the
rumour-story query during Wave 1 integration and the mismatch surfaced; see
`docs/DECISIONS.md` P0-005 and `docs/COORDINATION.md`.)

`api/scripts/seed.py` loads this file, and knows the two ranges above well
enough to also create the matching `stories`, `story_items`, `signals` and
`alerts` rows directly when run with `SEED_PLANTED=1` (`make seed-demo`;
plain `make seed` no longer plants them — see `docs/DETECTION.md`) — it does
**not** run any fake through the text to discover them. Don't expect `FakeEmbedder` +
`FakeStoryDetector` to cluster the 47 rumour posts into one story if you run
them over this file yourself: `FakeEmbedder`'s vectors are derived from each
text's hash, with no semantic relationship between paraphrases of the same
claim, so cosine similarity between two posts about the same planted story is
no higher than between two unrelated posts. That's expected — the fakes exist
to prove the wiring compiles and runs, not to approximate real clustering —
but if you're sanity-checking a real `StoryDetector` against this fixture,
construct `EnrichedItem`s with embeddings you control (e.g. a shared vector
for the "same story" group) rather than feeding raw text through the fakes.

Regenerate with the (uncommitted) generator script described in
`docs/DECISIONS.md` (P0-005) if the dataset ever needs to change; keep the
`syn-0001`..`syn-0047` / `syn-0048`..`syn-0064` ranges if you do, since
`seed.py` and `eval/enrichment/run_eval.py` depend on them.

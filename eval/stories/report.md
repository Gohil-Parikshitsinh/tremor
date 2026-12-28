# Phase E2 story/signal detection evaluation (final)
Generated: 2026-12-28

**These are synthetic-data numbers, not a measure of real-world performance.**
v1 (`fixtures/synthetic_items.jsonl`, 200 posts/48h) is the tuning set; v2
(`fixtures/synthetic_eval_v2.jsonl`, 574 posts/72h) is held-out data, frozen
before any Phase E2 tuning began (docs/DECISIONS.md PE2-001) and never used
to pick a threshold. Both runs below use the real `bge-m3` embedder and the
real `textdetox/xlmr-large-toxicity-classifier` (`EMBEDDER=bge-m3
TOXICITY_CLASSIFIER=real`), unlike Phase E's original report, which used the
fake toxicity classifier.

Reproduce with `EMBEDDER=bge-m3 TOXICITY_CLASSIFIER=real make eval-stories`
(v1) and `EMBEDDER=bge-m3 TOXICITY_CLASSIFIER=real DATASET=v2 make
eval-stories` (v2, writes `eval/stories/report_v2.md`); "Phase E baseline"
rows below were produced by overriding every Phase E2 setting back to Phase
E's own values via environment variables (`STORY_DISTRICT_BOOST=0.03
STORY_TIME_DECAY_HALF_LIFE_HOURS=0 STORY_ANTI_CHAIN_MIN_MEMBER_SIMILARITY=-1.0
SIGNAL_MIN_DISTINCT_AUTHORS=0 SIGNAL_MIN_STORY_ITEMS=1`), not a different
checkout, so the comparison is exactly "same code, old vs. new
`detection.config.Settings` defaults".

## Before/after

| Dataset | Version | B-cubed P | R | F1 | Planted events detected | Background with signal | Spam burst fired |
|---|---|---|---|---|---|---|---|
| v1 (tuning) | Phase E baseline | 0.365 | 0.940 | 0.526 | 2/2 (rumour 85.1%, tension 100%) | 4/9 (44.4%) | n/a (no spam burst in v1) |
| v1 (tuning) | E2 tuned | 0.390 | 0.972 | 0.557 | 2/2 (rumour 93.6%, tension 100%) | 4/14 (28.6%) | n/a |
| v2 (held-out) | Phase E baseline | 0.724 | 0.982 | 0.833 | 4/4 (see below) | 25/26 (96.2%) | **YES (target missed)** |
| v2 (held-out) | E2 tuned | 0.801 | 0.931 | 0.861 | 2/4 (see below) | 27/31 (87.1%) | **YES (target missed)** |

(v1's held-out-second-half numbers: baseline P=0.129 R=1.000 F1=0.228 ->
tuned P=0.157 R=1.000 F1=0.272. v2's held-out second half: baseline P=0.827
R=1.000 F1=0.906 -> tuned P=0.827 R=1.000 F1=0.906, unchanged — the harder
cases in v2's held-out half happen not to be sensitive to the settings that
changed.)

### v2 planted events, baseline vs tuned

| Event | Baseline share | Baseline signals | Tuned share | Tuned signals |
|---|---|---|---|---|
| `rumour_toll_tax` (4+ districts, en/hi/gu/hinglish paraphrase) | 85.0% | new_claim, spike | **40.0%** | spike |
| `rumour_school_closure` (2 districts) | 100.0% | spike | 100.0% | spike |
| `tension_market_dispute` | 100.0% | new_claim, spike | 100.0% | new_claim, spike |
| `tension_land_dispute` | 100.0% | spike | 100.0% | new_claim, spike |

## Targets: honest assessment

- **B-cubed precision >= 0.60 with recall >= 0.70 (v2, held-out): MET.**
  Tuned v2 full-window P=0.801 R=0.931; held-out-half P=0.827 R=1.000. Both
  comfortably clear the bar, and both improve over the Phase E baseline's
  full-window P=0.724.
- **All planted rumours/tensions detected (share >= 70%) with >= 1 signal:
  NOT MET on v2 (2 of 4).** Both tension events hit 100% share both before
  and after tuning. `rumour_school_closure` (2 districts) hits 100% both
  ways. **`rumour_toll_tax` — the hardest planted event, deliberately built
  as the "4+ districts, paraphrased across en/hi/gu/hinglish" hard positive —
  regresses from 85.0% to 40.0% share after tuning.** This is the same
  precision/recall tension PE-001 already documented on v1 (a single
  cross-language join floor can't perfectly separate "the same story,
  paraphrased" from "an unrelated item"), biting harder here because v2's
  rumour is deliberately a harder version of that exact case (more
  districts, more languages, more paraphrase distance per hop) than v1's.
  The v1-only tuning in `eval/stories/experiments.md` improved precision and
  the background false-signal rate on v1 without visibly costing v1's own
  (easier) rumour; it does cost this harder one. **Not fixed by further
  tuning**: the brief forbids tuning on v2, and `eval/stories/experiments.md`
  (rows 04/06/10) already show that raising the join threshold enough to fix
  this specific case breaks the easier rumour's recall on v1 instead — the
  same tradeoff, just which case wins flips between the two datasets.
- **Background events with any signal <= 10%: NOT MET, badly (27/31,
  87.1%).** Root cause, confirmed by inspecting the actual model stories
  that fired (not guessed): the great majority of these are **correctly,
  purely clustered single real background events that organically grow to a
  dozen-plus items over the 72h window** (e.g. a single `bg_routine_*` event
  reaching 10-27 items, 100% pure by true `event_id`) — clustering precision
  is not the problem here. The problem is that `spike`/`new_claim` as
  currently defined cannot distinguish "this specific mundane local event is
  gaining real coverage over time" from "this is an alarming surge": a
  story's own early members are its spike baseline, so *any* event that
  starts at zero and organically grows past `SIGNAL_SPIKE_MIN_COUNT` within
  an hour looks "spiky" by this ratio, and `new_claim` fires for the same
  reason (every brand-new story is, by definition, dissimilar to whatever
  existed before it). **v1 never exercised this limitation**: its background
  chatter is 136 single-post, unrelated items with no organic growth at all,
  so this failure mode was invisible to v1-only tuning — a real gap in Phase
  E's original fixture that v2's size-1-to-30 background events (built for
  exactly this reason — see the brief) were right to add. This is a genuine,
  structural limitation of the current signal definitions, not something
  `SIGNAL_MIN_STORY_ITEMS`/`SIGNAL_MIN_DISTINCT_AUTHORS` can fix (these
  stories *are* large and *do* have many distinct real authors/sources —
  that's exactly why they're real, correctly-clustered events, and exactly
  why the distinct-author gate doesn't and shouldn't suppress them). Recorded
  as a known limitation below and in `docs/DETECTION.md`, not patched by
  tuning against the held-out set.
- **Spam burst fires nothing: NOT MET, on both the baseline and the tuned
  run.** Diagnosed directly (not guessed): `spam_burst_claim`'s 15 posts
  (one author) get merged into the same model story as 12-27 items of
  `rumour_toll_tax`, because **the invented spam text deliberately reuses
  the same alarmist phrasing** ("share…", "spread the word", "before it is
  deleted") as the planted rumour's own text — a fixture-content mistake on
  my part, not a difference between the baseline and tuned detector (both
  show the identical contamination). Once merged with a 12+ distinct-author
  real story, the `SIGNAL_MIN_DISTINCT_AUTHORS` gate correctly does not
  suppress the signal, because the *merged* story genuinely has many
  distinct authors — it just also, wrongly, contains the spam burst.
  **This is a bug in `fixtures/synthetic_eval_v2.jsonl`'s content, not in the
  detector**, found after freezing v2; per the brief's own rule ("if you find
  a bug in it, regenerate with a new version name (v3) ... never quietly
  change v2"), v2 is left exactly as frozen and this is recorded here and in
  `docs/DECISIONS.md` as a known defect to fix in a `v3` generator (give the
  spam burst's claim its own distinct vocabulary, not shared with any planted
  rumour) in a future phase, rather than editing v2 or tuning the detector to
  paper over one fixture's specific wording collision.

**Honest summary**: the Phase E2 changes measurably improve precision, the
background false-signal rate, and planted-event share on the tuning set
(v1), and measurably improve B-cubed precision on the held-out set (v2,
meeting that target with room to spare) — but on v2, 3 of 4 remaining
numeric targets are not met, for two different, now-diagnosed reasons: one
real structural limitation of the current signal definitions (background
events that are large *because they are real* still look "spiky"), and one
content bug in v2 itself (the spam burst's wording overlaps a planted
rumour's). Neither was fixed by touching v2 or by tuning against it.

## Changes kept (measured on v1 — see `eval/stories/experiments.md` for the
full experiment log)

- `story_district_boost` 0.03 -> 0.12: same-district match is exactly what
  `fast_spread` needs to see a story spreading across districts; a bigger
  (still additive-only, never a penalty) boost took both v1 planted events
  to 100% share without lowering the global join floor.
- `story_time_decay_half_life_hours` (new, 24h): a candidate story's
  similarity is discounted the longer it's been quiet; raised v1's held-out
  precision (0.129 -> 0.157-0.171) and lowered the background false-signal
  rate, with no recall cost.
- Anti-chaining (`story_anti_chain_min_member_similarity=0.45`,
  `story_anti_chain_members_checked=5`): an item must also match one of a
  candidate story's actual (most-central) members, not just its centroid. No
  measurable effect on v1 at this floor (documented honestly in
  `experiments.md`) — kept as a general anti-drift safety net motivated by
  the brief's design argument and exercised more by v2's harder cases.
- Short-text join threshold (`story_short_text_max_chars=80`,
  `story_join_threshold_short_text=0.55`): not exercised by v1 (no
  headline-only posts there); added for v2/real GDELT-style headlines.
- `story_merge_min_cohesion=0.35` floor on the merge pass (PE2-004):
  unit-tested directly, not exercised by the in-memory eval replay (the
  merge pass is periodic, not part of per-item assignment).
- `story_join_threshold` left at 0.60 — every attempt to raise it (with or
  without the above) cost the v1 rumour's recall; see experiments.md rows
  04/06/10.
- `signal_min_story_items=3`, `signal_min_distinct_authors=2`: no effect on
  v1's own numbers (its false positives are themselves large, multi-author
  merged clusters, not small/single-author stories) but directly implement
  the brief's requirement and are the mechanism the v2 spam burst needs (see
  "Spam burst" above for why it still fired — a fixture bug, not a gap in
  this mechanism: the gate correctly judged the *merged* story's actual
  author diversity).

## Caveat (unchanged from Phase E)

`provocative_language` depends on `inflammatory_score`, a blend of the
lexicon score and the toxicity model's output; both runs above use the real
toxicity classifier (`TOXICITY_CLASSIFIER=real`), unlike Phase E's original
evaluation.

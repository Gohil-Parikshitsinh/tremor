# eval/

Empty in Phase 0. This is where Phase H's evaluation suite lives once Phases
A, B, agents and D exist to produce something to score.

## What it will do

Compare the pipeline's output against human ground truth:

- **Label agreement** — for every `raw_items` row that also has a `labels`
  row (from Phase D's labelling tool), compare the human `label`/`severity`
  against whatever the pipeline would have predicted for that item (via
  `Enricher`'s `inflammatory_score`/`toxicity_score` and whichever story/alert
  it ended up part of). Standard classification metrics: precision/recall/F1
  per label, confusion matrix.
- **Alert quality** — for every `alerts` row, whether a human reviewer
  approved or dismissed it (`status`, `reviewed_by`) is the ground truth for
  whether the agents' `AlertCandidate` was right; track the approve/dismiss
  rate by `category` and `severity`, and false-positive rate (alerts raised
  for stories a labeller marked `normal`).
- **Story clustering quality** — whether items a labeller gave the same
  claim/event to actually ended up in the same `stories` row (cluster purity),
  once Phase B's real `StoryDetector` exists.
- **Latency** — time from `raw_items.published_at` to an `alerts` row existing
  for its story, for the stories that got one.

## Why it isn't built yet

It needs real output to score: Phase A's real connectors, Phase B's real
enrichment/clustering, agents' real verification, and Phase D's real human
labels. Phase 0 only ships the `contracts.fakes` that let those phases be
*built* in parallel — there's nothing meaningful for an eval suite to measure
until at least one of them has real implementations running against real or
representative data.

## Before building this

Read `docs/LABELLING_GUIDE.md` (what a label means) and `docs/CONTRACTS.md`
(the `Label` and `Alert` models this suite will query).

# Phase E2 story/signal detection evaluation — dataset v2
Generated: 2026-12-28T05:12:24.723753+00:00
**These are synthetic-data numbers, not a measure of real-world performance.** v2 is frozen, held-out data (docs/DECISIONS.md PE2-001) never used to pick a threshold.
- `EMBEDDER=bge-m3`, `TOXICITY_CLASSIFIER=real`, `DATASET=v2` (574 items)

## Clustering (B-cubed)
- Full window (574 items): P=0.801 R=0.931 F1=0.861
- Held-out second half (191 items): P=0.827 R=1.000 F1=0.906

## Planted events

### rumour_toll_tax
- Share of items in its single largest model story: 40.0%
- Signals fired: ['spike']
- Time-to-first-signal: 103.5 minutes (event time)

### tension_market_dispute
- Share of items in its single largest model story: 100.0%
- Signals fired: ['new_claim', 'spike']
- Time-to-first-signal: 21.0 minutes (event time)

### rumour_school_closure
- Share of items in its single largest model story: 54.5%
- Signals fired: ['spike']
- Time-to-first-signal: 479.6 minutes (event time)

### tension_land_dispute
- Share of items in its single largest model story: 100.0%
- Signals fired: ['new_claim', 'spike']
- Time-to-first-signal: 156.0 minutes (event time)

- **2 of 4 planted events detected** (largest-story share ≥ 70% and at least one signal)

## Spam burst
- Share of spam-burst items in its single largest model story: 100.0%
- Signals fired on that story: ['new_claim', 'spike']
- Spam burst fired a signal: YES (target missed)

## False signals
- Background (non-planted, non-spam) model stories with any signal: 27 of 31 (87.1%)
  - 987fe8e2-77d6-4946-bd91-dc2edf84e7aa: ['spike']
  - d174eb06-68ac-4f0a-b44d-254bb27cff01: ['new_claim', 'spike']
  - 74343d61-2189-4a6a-97ae-8c1a39b0f89b: ['new_claim', 'spike']
  - 78f4da3a-b595-4357-8182-7b5baca58837: ['spike']
  - 340c7070-09e3-4696-bdbc-af9333a125d0: ['new_claim', 'spike']
  - e9615430-e6ad-4adc-9b49-b1af934168f6: ['new_claim', 'spike']
  - 5ebff5ee-c2f3-4629-afb0-ffcc6b06c330: ['new_claim', 'spike']
  - 203890fe-9f81-4b80-a1f6-f671fceaeb8a: ['spike']
  - 24c87c72-35b4-475e-b77b-6a5caf3ab5aa: ['new_claim']
  - 0806ac98-5d18-42b6-8212-64169254a200: ['spike']

## Caveat

TOXICITY_CLASSIFIER=real: `provocative_language` depends on `inflammatory_score`, which blends the lexicon score with the toxicity model's output. With the fake toxicity classifier this signal is real but weaker/less calibrated than it would be with the real model; re-run with `TOXICITY_CLASSIFIER=real` for a fully real-model signal evaluation.

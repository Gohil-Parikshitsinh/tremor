# Phase E story/signal detection evaluation
Generated: 2026-12-27T18:56:08.239523+00:00
**These are synthetic-data numbers (200 invented posts), not a measure of real-world performance.** Thresholds were calibrated on the first 24h of this same file (docs/DECISIONS.md PE-001); the numbers below are the evaluation, not the calibration.
- `EMBEDDER=bge-m3`, `TOXICITY_CLASSIFIER=fake`

## Clustering (B-cubed)
- Full 48h (200 items): P=0.365 R=0.940 F1=0.526
- Held-out second 24h (70 items): P=0.129 R=1.000 F1=0.228

## Planted stories

### Rumour story
- Share of items in its single largest model story: 85.1%
- Signals fired: ['fast_spread', 'new_claim', 'spike']
- Time-to-first-signal: 137.0 minutes (event time)

### Tension story
- Share of items in its single largest model story: 100.0%
- Signals fired: ['new_claim', 'spike']
- Time-to-first-signal: 111.0 minutes (event time)

## False signals
- Background (non-planted) model stories with any signal: 4 of 9
  - 5b43d3ce-ce47-4e79-93d9-2ce87d936b45: ['fast_spread', 'new_claim', 'spike']
  - 4c5840b2-9fa8-407c-93b4-69b2172fd039: ['fast_spread', 'new_claim', 'spike']
  - 32bf47de-6a89-4f08-a90e-867d0b1987c3: ['fast_spread', 'new_claim', 'spike']
  - cd3d117c-9179-4417-ab42-de0fe18c976c: ['fast_spread', 'new_claim', 'spike']

## Caveat

TOXICITY_CLASSIFIER=fake: `provocative_language` depends on `inflammatory_score`, which blends the lexicon score with the toxicity model's output. With the fake toxicity classifier this signal is real but weaker/less calibrated than it would be with the real model; re-run with `TOXICITY_CLASSIFIER=real` for a fully real-model signal evaluation.

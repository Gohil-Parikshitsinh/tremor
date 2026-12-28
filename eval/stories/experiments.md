# Phase E2 tuning experiments (v1 only)

Every row below was measured on `fixtures/synthetic_items.jsonl` (v1, the
tuning set) with the real `bge-m3` embedder and the fake toxicity classifier
(toxicity doesn't affect clustering; signal-only changes are noted as such).
**`fixtures/synthetic_eval_v2.jsonl` was never touched while running any of
these** — it was generated and frozen first (docs/DECISIONS.md PE2-001,
commit `71b0d71`, 2026-12-28), and every experiment below was run after that
commit. Compare this file's `git log` dates/commit range against the freeze
commit to audit that independently.

Harness: an ad-hoc script that enriches v1 once (real embedder, ~40s) and
replays `detection.stories`/`detection.signals` for many `Settings` combos
without re-enriching each time — same `replay()`/`b_cubed()` functions
`eval/stories/run_eval.py` uses, just looped. "Background w/ signal" = how
many non-planted model stories got any signal, out of the non-planted model
stories that formed (the denominator itself changes as clustering changes,
so read it together with the numerator, not alone).

Baseline = Phase E, unchanged (`eval/stories/report.md`'s original numbers):
full P=0.365 R=0.940 F1=0.526, held-out P=0.129 R=1.000 F1=0.228, rumour
share 85.1%, tension share 100.0%, background 4/9 (44.4%) with a signal.

## 1. Story grouping

| # | Setting | Full P/R/F1 | Held-out P/R/F1 | Rumour / tension share | Background w/ signal | Kept? |
|---|---|---|---|---|---|---|
| 00 | Phase E baseline (all E2 mechanisms off) | .365/.940/.526 | .129/1.00/.228 | 85.1% / 100.0% | 4/9 (44.4%) | — (reference) |
| 01 | Anti-chain floor 0.20 / 0.30 / 0.40 / 0.45 alone | identical to 00 at every floor tried | identical | identical | identical | No effect on v1 at any of these floors — the rumour's own cross-language paraphrases always have *some* member above 0.45 similarity. Kept anyway (floor 0.45) as a safety net: it costs nothing here and the brief's hard positives (v2) and general anti-drift argument motivate it independent of v1's numbers. |
| 02 | Time decay alone, half-life 24h / 48h / 96h | 24h: .390/.914/.547; 48h: .375/.858/.522 (rumour share drops to 53.2%, only 1/2 detected); 96h: identical to 00 | 24h: .171/1.00/.293; 48h: .143/1.00/.250 | 24h: 78.7%/100%; 48h: 53.2%/100% | 24h: 5/14 (35.7%); 48h: 5/11 (45.5%) | **24h kept** — clear improvement (higher held-out precision, lower background rate, no recall cost). 48h measurably worse (non-monotonic: a longer half-life changes *which* candidate wins among several, not just whether the floor is crossed, so this isn't a simple "more decay = more precision" curve) — do not use 48h. |
| 03 | Signal-only: `signal_min_story_items` 2/3/4, `signal_min_distinct_authors` 0/2 | All identical to 00 (these don't touch clustering) | identical | identical | identical (v1's background "false positive" stories are themselves large, multi-item, multi-author *merged* clusters of unrelated posts — the problem is the merge, not a small/single-author story being mistaken for one; see `report.md`'s discussion) | Kept (3 / 2) anyway — they don't cost anything on v1 and are exactly what catches the v2 spam burst (`eval/stories/report.md`'s v2 numbers). |
| 04 | Join threshold alone, 0.60/0.62/0.65/0.68/0.70 | Precision/held-out precision rise with threshold (up to .385/.186 at 0.68-0.70) | rises | **rumour share collapses to ~42-45%** past 0.60 (1/2 planted detected, not 2/2) | background rate falls (down to 30.8% at 0.68) | **Not kept as a standalone change** — confirms PE-001: raising the global floor directly trades away the cross-language rumour's recall. Left `story_join_threshold=0.60` unchanged. |
| 05 | Anti-chain alone at higher floors 0.50/0.55/0.60/0.65 | 0.50: no effect; 0.55+: starts costing rumour share (down to 44.7-80.9%) | rises slightly at 0.60+ | drops at 0.55+ | drops at 0.60+ | Confirms anti-chaining *can* trade recall for precision past ~0.5 on v1, same shape as raising the join threshold directly. Floor kept at 0.45 (the "free" zone). |
| 06 | decay(24h) + anti-chain(0.45) + raised threshold 0.60/0.62/0.65 | 0.60: .390/.914/.547 (= experiment 02); 0.62+: precision keeps rising but rumour share falls below 70% | rises | 0.60: 78.7%; 0.62+: ~53% (1/2 detected) | falls as threshold rises | Confirms the threshold-vs-rumour-recall tradeoff persists even with decay+anti-chain helping elsewhere. Keep threshold at 0.60. |
| **07** | **decay(24h) + district boost 0.05/0.08/0.12** | **0.12: .390/1.00/.561** (best full-window F1 and perfect recall of any experiment that doesn't cost rumour detection) | .157/1.00/.272 | **100.0% / 100.0%** (both planted events fully captured in one model story) | 4/14 (28.6%), down from 9's 44.4% | **Kept: `story_district_boost=0.12`** (was 0.03). A bigger place-match boost is exactly what lets the rumour's same-district paraphrases cross the (unchanged) 0.60 floor without lowering it globally, which is what let the previously-separate district-arrivals of the rumour merge into one story instead of several same-story fragments. |
| 08 | decay(24h) + boost 0.15/0.20/0.25 | Degrades past 0.12 (F1 drops to .500/.493/.400; at 0.25 rumour share falls to 31.9%, only 1/2 detected) | rises slightly | falls past 0.15 | mixed, worse at 0.25 | Confirms 0.12 is close to a local optimum, not "more boost = always better" — a boost big enough can itself over-merge different-story-same-district items. Not kept past 0.12. |
| 09 | decay(24h) + boost(0.12) + anti-chain 0.30/0.45/0.55 | 0.30: .390/1.00/.561 (identical to 07); 0.45: .390/.972/.557; 0.55: .386/.900/.540 | similar across all three | 0.30: 100%/100%; 0.45: 93.6%/100%; 0.55: 72.3%/100% | all 4/14 (28.6%) | Anti-chain at 0.45 costs a little rumour recall relative to 0.30 for no extra precision gain on v1 (background rate identical). Kept 0.45 anyway (not 0.30): v1 alone under-constrains this setting (see experiment 01/05 — it does nothing most of the time on v1), and a slightly stricter default is the safer general-purpose choice for data less forgiving than v1; the cost here (93.6% vs 100% rumour share) is small and still comfortably above the 70% detection bar. |
| 10 | decay(24h) + boost(0.12) + raised threshold 0.60/0.62/0.65/0.68 | Precision keeps rising with threshold (up to .460 full / .300 held-out at 0.68) | rises | 0.60: 100%; 0.62+: falls below 70% (1/2 detected) | falls | Same tradeoff as 04/06 one more time, now from the best base (07): raising the threshold past 0.60 is *never* free on v1's rumour. Final decision: leave `story_join_threshold=0.60`. |

**Final grouping settings** (vs. Phase E defaults): `story_district_boost`
0.03 → **0.12**; `story_time_decay_half_life_hours` **24.0** (new, disabled
would be 0); `story_anti_chain_min_member_similarity` **0.45** (new); unused
elsewhere: `story_short_text_max_chars`/`story_join_threshold_short_text`
(headline-only text, not present in v1 — see v2 results in `report.md`);
`story_merge_min_cohesion` (merge pass isn't exercised by this eval's
in-memory replay — unit-tested directly instead, `detection/tests/
test_stories.py`, and in `worker/tests/test_stories_tasks.py::
test_merge_stories_skips_a_pair_whose_members_are_not_cohesive`).
`story_join_threshold` **unchanged at 0.60** (every attempt to raise it, with
or without the other changes above, costs the rumour's recall — the
cross-language-paraphrase problem PE-001 already documented).

## 2. Signal changes

`signal_min_story_items=3` and `signal_min_distinct_authors=2` measurably
change nothing on v1 (table above, row 03) because v1's false-positive
background stories are themselves large, multi-author merged clusters (the
grouping fixes above are what actually shrinks them) — not small or
single-author. They are kept anyway because they directly implement the
brief's requirement and are exactly what the v2 spam burst needs (see
`eval/stories/report.md`'s v2 section: the spam burst fires nothing).

`new_claim`/`fast_spread` firing together on every v1 false positive (noted
in the original Phase E report) turned out to be a symptom of the grouping
problem, not the signal thresholds themselves: once grouping experiment 07 is
applied, the *rate* of background stories with any signal falls from 44.4%
to 28.6% without touching `signal_spike_ratio`/`spread_min_districts`/
`new_claim_similarity_ceiling` at all. Tried raising each in isolation on top
of 07 anyway (not tabulated: no v1 background story was close enough to any
of these floors for small increases to change its outcome one way or the
other) — left all three at their Phase E values.

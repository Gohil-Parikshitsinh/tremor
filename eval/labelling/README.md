# eval/labelling/

Phase D's labelling tool: the scripts and files behind building and labelling
a 400-item evaluation set, plus checking two labellers' agreement on it. The
labelling screen itself is `web/label.html` (`web/src/labelling/`); this
directory is everything around it that isn't a web page.

```
eval/labelling/
  sample.py      # make label-sample NAME=v1 SIZE=400
  agreement.py   # make label-agreement SAMPLE=v1 [A=alice B=bob]
  export.py      # make label-export SAMPLE=v1
  samples/       # <name>.txt files: item ids + stratum only — committed
  exports/       # <sample>-<date>.jsonl|csv — git-ignored, never committed
  tests/         # unit tests for sample.py and agreement.py
```

Read `docs/LABELLING_GUIDE.md` first — it's the definition of what a label
means; this README is only about the mechanics of producing and checking the
dataset.

## Why a stratified sample, not a plain random one

`rumour` and `tension` items are rare in real data — the planted fixture
story aside, most routine content is `normal`. A pure random sample of 400
items from a real feed would likely contain only a handful of positives,
which makes alert precision (the resume metric) a near-meaningless ratio of
small numbers. `sample.py` draws two strata instead:

- **random** — a uniform sample over every item not already pulled into the
  flagged stratum, stratified by `(source_type, language)` with a minimum
  count per cell (so a thin language/source combination like `telegram`+`gu`
  still gets at least a couple of items, rather than being swamped by a
  majority `rss`+`en` pool). This stratum represents the real population; its
  label distribution should look like whatever the real content actually is.
- **flagged** — the items most likely to contain a positive: ranked by
  `enrichments.inflammatory_score` once Phase B has run, or — before that —
  by a small, documented keyword list of panic/call-to-action phrasing
  (`contaminated`, `avoid`, `mob`, `boycott`, `curfew`, `police deployed`, …;
  see `sample.py`'s `DEFAULT_KEYWORDS`). This stratum exists purely to put
  more positives in front of labellers so precision/recall have enough
  signal to be worth computing; it is **not** a representative sample and
  must never be treated as one on its own.

Default split is 60% random / 40% flagged (`--random-frac 0.6`), both
configurable. Every parameter (including the fixed random seed) is written
into the sample file's header comment, so re-running `sample.py` with the
same arguments against an unchanged database reproduces the exact same file.

**Ethics**: the keyword fallback is deliberately *never* an identity term
(no religion/caste/community/party word) — only panic/urgency/call-to-action
phrasing drawn straight from `docs/LABELLING_GUIDE.md`'s own worked examples.
It's a coarse proxy for "might be a positive", not a classifier, and it will
both over- and under-select — that's fine, because its only job is to enrich
the pool labellers see, never to pre-judge an item's label (see the next
section).

## Why the labeller never sees the score or the stratum

`GET /v1/labels/next` returns a plain item (text, language, source type,
published time, link) — never `inflammatory_score`, never which stratum the
item came from. If a labeller could see "the model thinks this is 0.92
inflammatory", their label would be anchored toward the model's own opinion,
and the resulting "human" labels would partly just be restating what the
model already believed — which would make alert precision, measured against
those labels, dishonestly high. The sampling design and the labelling screen
are deliberately decoupled for this reason.

## Re-weighting when Phase H computes precision/recall

This is the part that matters most to get right, and the part most likely to
be silently skipped:

**Do not compute precision/recall over the raw 400-item labelled set as if it
were a simple random sample.** The flagged stratum oversamples likely
positives on purpose, so a positive rate computed directly over the combined
400 items will be inflated relative to the real population, and any metric
that depends on the *overall* positive rate (recall, prevalence, base rates
for a confusion matrix) will be biased.

The fix is standard stratified-sampling re-weighting (Horvitz–Thompson-style
inverse-probability weighting), applied per stratum:

- Let `N_random` = the number of items `sample.py` drew the random stratum
  from (i.e. total items at generation time, minus however many were already
  pulled into the flagged stratum — see the sample file's header), and
  `n_random` = how many of those were actually sampled (the file's
  `random_count`). Each **random**-stratum item gets weight
  `w = N_random / n_random` when estimating a population total or rate (e.g.
  "what fraction of all content is actually a rumour").
- The **flagged** stratum is a *purposive* pool (ranked by score or keyword
  hits), not a probability sample — there's no well-defined inclusion
  probability for "ranked in the top `flagged_count`", so it has no valid
  population weight. Never extrapolate a population-level rate from the
  flagged stratum alone.
- In practice this means:
  1. **Alert precision** (did an item the pipeline actually alerted on turn
     out to be a real rumour/tension, per the human label?) conditions on
     "the pipeline alerted on it" — it doesn't need stratum re-weighting at
     all, as long as every alerted item that's in the 400-item sample got a
     label. Just join `alerts` to `labels` by item and compute the ratio
     directly.
  2. **Recall / overall prevalence** (of all the real rumours/tension out
     there, how many did the pipeline catch?) *does* need re-weighting:
     compute it using only the random stratum's weighted counts (apply
     `w = N_random / n_random` to each random-stratum item before summing),
     and report it as a separate, labelled number from anything computed over
     the flagged stratum. Do not pool flagged + random counts into one
     unweighted recall estimate.
  3. When reporting *any* number that mixes both strata (e.g. "how many
     rumours did we find in the eval set, total"), report the random and
     flagged counts **separately**, not summed — the flagged count tells you
     nothing about prevalence, only about how good the proxy score/keywords
     were at finding positives.
- Until Phase B ships a real `inflammatory_score`, the flagged stratum used
  the keyword fallback, which is a weaker, English-leaning proxy — treat any
  recall estimate that leans on flagged-stratum coverage from that period as
  an upper bound, not a measured number, and re-generate the sample (or a
  fresh one) once real `enrichments` exist if the numbers need to be solid.

## Running a labelling session

1. `make up` (or run Postgres/Redis + `uv run uvicorn api.main:app --app-dir
   api/src` directly) and `make seed` so there's something to label.
2. Build a sample: `make label-sample NAME=v1 SIZE=400` (defaults to a fixed
   seed and 60/40 split — see `sample.py --help` for every override).
   `eval/labelling/samples/v1.txt` is committed — it has item ids and strata
   only, never any collected text.
3. Open `http://localhost:5173/label.html` (or wherever `vite`/`vite preview`
   serves it). Enter your name and `v1` as the sample. The screen is fully
   keyboard-driven (`1`/`2`/`3` for label, `l`/`m`/`h` for severity, `n` for
   notes, `s` to skip, `u` to undo, `?` for help) — see the in-page guide
   panel for the condensed rules, or `docs/LABELLING_GUIDE.md` for the full
   version with worked examples.
4. Progress (done/remaining, counts per label) is shown live from
   `GET /v1/labels/progress?labeller=<you>&sample=v1`.

## Target counts

For a 400-item sample at the default 60/40 split: 240 random-stratum items,
160 flagged-stratum items. There's no fixed target for how many of those end
up `rumour`/`tension` versus `normal` — that's an output of labelling, not an
input — but the whole point of the flagged stratum is to make it likely that
a meaningful fraction of the 160 are positives, so alert precision isn't
computed on a handful of items.

## Second-labeller pass (inter-rater agreement)

To measure how consistent labelling is, have a second person label some or
all of the same sample:

1. Have them open `http://localhost:5173/label.html`, enter **their own
   name** and the **same sample name** (`v1`). `GET /v1/labels/next` with a
   `labeller` param serves the next item *that labeller* hasn't labelled yet
   — so the second pass naturally covers the same items without either
   person needing to track which ones that is by hand.
2. Once both have labelled some overlap, run:
   `make label-agreement SAMPLE=v1 A=<labeller-one> B=<labeller-two>`
   (`A`/`B` are optional — omitted, it auto-picks whichever two labellers
   share the most labelled items in that sample).
3. This prints raw agreement and Cohen's kappa, both overall and per
   `language`, plus every item they disagreed on — use that list as the basis
   for a short discussion to tighten up ambiguous cases in
   `docs/LABELLING_GUIDE.md`'s edge cases, rather than silently picking one
   person's label as "correct".

A common rule of thumb: kappa above ~0.6 is "substantial" agreement, above
~0.8 is "near-perfect"; below ~0.4 means the guide (or the labellers'
understanding of it) likely needs tightening before the labels are trusted as
ground truth.

## Exporting

`make label-export SAMPLE=v1` (or `--format csv`) writes
`eval/labelling/exports/v1-<date>.jsonl`: one row per label, with item id,
text, language, source type, label, severity, labeller, notes, created_at
and sampling stratum — **never** an author field, by construction (the API's
export endpoint doesn't select one; see `api/src/api/services/labels.py`'s
`export_rows`).

**`eval/labelling/exports/` is git-ignored and must never be committed** —
unlike the id-only sample files in `samples/`, an export contains real
collected post text. Only commit `samples/*.txt`.

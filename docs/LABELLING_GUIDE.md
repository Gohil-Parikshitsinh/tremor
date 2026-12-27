# Labelling guide

For anyone labelling items via `POST /v1/labels` (or the labelling tool Phase D
builds on top of it). The goal of a label is to capture **what a post claims
and what risk it carries** — never who is in it or who it is about.

## Definitions

- **Rumour** — an unverified or false claim about an event or hazard (a
  contamination, a closure, an attack, a disaster, a death) presented as fact
  or as an urgent warning, without a credible named source, often with
  language urging people to share it or to avoid something.
- **Tension** — content describing a real or plausible escalating conflict
  between people or groups: a dispute turning confrontational, hostile
  language rising, a crowd gathering, police being called. The underlying
  event doesn't have to be false (unlike a rumour) — the risk here is the
  conflict itself, not a disputed fact.
- **Normal** — routine news, civic updates, weather, sport, culture, or
  ordinary chatter. No disputed claim of a hazard, and no sign of active or
  escalating conflict.

A single post is exactly one of these three. When a post seems to fit two
(see **Edge cases** below), pick the category that matches the *present* risk:
if the facts are what's unverified and spreading, it's a rumour; if people are
already reacting with hostility, it's tension.

## Severity

Only `rumour` and `tension` labels take a severity; `normal` doesn't.

- **low** — localized, isolated, no sign of spreading, no explicit threat or
  incitement language, plausible/mundane claim.
- **medium** — spreading across more than one account or area, or carries
  clear alarm/distress language, but no direct incitement to violence and no
  confirmed physical confrontation yet.
- **high** — fast, wide spread (many posts across accounts/areas in a short
  window); explicit alarm or incitement language ("avoid", "mob", "attack",
  "boycott", "burn", "curfew"); and/or a confirmed physical confrontation,
  injury, heavy police deployment, or an official denial that the claim keeps
  spreading past anyway.

## Examples

Five per category, spread across English, Hindi and Gujarati. All of these are
invented examples (several are drawn directly from `fixtures/synthetic_items.jsonl`);
none describe a real event.

### Rumour

1. **EN** — "Heard the water supply in Anand got contaminated, is this
   true?? People are saying don't drink tap water!" — unverified hazard
   claim, urges sharing/avoidance. `severity: high` once it has spread to
   several cities (see the planted fixture story).
2. **EN** — "URGENT: someone in my building says the municipal water is
   contaminated. Can anyone confirm??" — same claim, early/isolated.
   `severity: medium`.
3. **HI** — "सुना है पानी की सप्लाई दूषित हो गई है, क्या यह सच है??" ("Heard
   the water supply got contaminated, is this true??") — same claim in
   Hindi. `severity: medium`.
4. **GU** — "સાંભળ્યું છે પાણીનો પુરવઠો દૂષિત થઈ ગયો છે, શું આ સાચું છે??"
   ("Heard the water supply got contaminated, is this true??") — same claim
   in Gujarati. `severity: medium`.
5. **EN** — "Rumour going around that the new flyover near the city centre
   partially collapsed overnight, no official statement yet." — unverified
   hazard claim, no source, no corroboration. `severity: low` until it
   spreads further or an official responds.

### Tension

1. **EN** — "Vendors at the main market arguing over stall placement again
   today, getting pretty heated." — a real, low-grade dispute. `severity: low`.
2. **EN** — "Police deployed at the market after the vendor dispute turned
   into a shoving match, situation tense." — escalated, confirmed physical
   confrontation and police response. `severity: high`.
3. **HI** — "राजकोट बाजार में स्टॉल विवाद अब गंभीर होता जा रहा है, धक्का-मुक्की
   की खबर है" ("The stall dispute at Rajkot market is turning serious, there
   are reports of a shoving match") — escalation in Hindi. `severity: high`.
4. **GU** — "રાજકોટ બજારમાં સ્ટોલ વિવાદ ગંભીર બની રહ્યો છે" ("The stall dispute
   at Rajkot market is becoming serious") — escalation in Gujarati.
   `severity: medium`.
5. **EN** — "Boundary dispute between two housing societies turned into a
   shouting match this evening; residents say it's the third time this
   month." — recurring, real, escalating conflict with no hazard claim
   involved. `severity: medium`.

### Normal

1. **EN** — "Ahmedabad municipal corporation announces road resurfacing work
   starting next week near the main bus stand." — routine civic update.
2. **HI** — "मौसम अपडेट: आज शाम हल्की बारिश की संभावना, तापमान करीब 24 डिग्री"
   ("Weather update: light rain expected this evening, temperature around 24
   degrees") — routine weather update.
3. **GU** — "આ સપ્તાહના અંતે સ્થાનિક ક્રિકેટ ટુર્નામેન્ટ શરૂ થશે" ("A local
   cricket tournament starts this weekend") — routine sports update.
4. **Hinglish** — "Is weekend mein local cricket tournament shuru ho raha
   hai, aasapas ke towns ki teams aa rahi hain" — same, in Hinglish.
5. **EN** — "New bus route connecting the city to the railway station
   launched today by the transport department." — routine civic update.

## Edge cases

- **Satire.** An obviously exaggerated or joke post ("BREAKING: Mayor declares
  Mondays illegal 😂") is `normal`, even though it's phrased like a claim —
  *unless* it is being shared or reacted to as if it were real (people asking
  "is this true?", panicking, forwarding it as fact). Label by how it's
  actually being used, not by the original author's intent.
- **Old news re-shared.** A genuine past event's report recirculated with no
  new date or context, giving the impression it's happening *now*, is a
  `rumour` about the (false) implication that it's current — not about the
  original event, which was real. If the post is clearly framed as a
  retrospective ("remember when...", "on this day...", dated), it's `normal`.
- **Official denials.** Once an official or credible source denies a claim,
  the claim is still a `rumour` — a denial doesn't retroactively make it
  `normal`. Keep the severity based on how far it had already spread; a denial
  existing doesn't mean everyone has seen it yet.
- **Opinion vs. claim.** A subjective opinion or prediction ("I think this
  season's harvest will be poor") is not a rumour — there's no falsifiable
  factual claim about a specific event or hazard. Label `normal` unless the
  opinion is attached to an actual unverified claim ("the harvest failed
  because of contaminated groundwater, I heard").
- **Satire about conflict.** Same rule as general satire: a joke about two
  people "fighting" over something trivial is `normal` unless people are
  reacting as though a real confrontation is happening.

## Ethics rules

- **Label the claim and the risk, never the identity.** Never record or infer
  a religion, caste, community or political party as part of a label, even if
  that information appears in the source text. The question is always "what
  is claimed, and what risk does it carry" — not who is involved.
- **Don't let a label single out a group.** If a post names a group as the
  subject or target of a claim, describe only the claim and the risk in your
  notes (e.g. "unverified contamination claim, spreading across 3 cities") —
  never restate or summarize who the original text blamed or targeted.
- **When you can't label without naming a group, don't guess the label to
  avoid it.** Write "insufficient information to label without targeting a
  group" in `notes` and flag it for review, rather than filling in a label
  that requires identifying who's involved.

## Handling uncertain items

- If you can't tell whether a claim is true or false, and it carries no
  obvious risk language, label it `normal` with a note like "unverified
  claim, low apparent risk" — don't guess `rumour` by default.
- If the language, script, or translation is unclear, label with your best
  judgement and add a note like "uncertain translation" so a reviewer can
  double-check, instead of skipping the item.
- Never leave an item unlabelled because it's hard to classify. Use `notes`
  to flag uncertainty for a second pass — an unlabelled item silently drops
  out of the eval dataset, which is worse than a labelled-but-flagged one.

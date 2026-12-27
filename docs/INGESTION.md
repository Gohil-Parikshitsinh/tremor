# Ingestion (Phase A)

How Tremor collects public posts and articles, turns them into
`contracts.models.RawItem`s, and hands new ones to enrichment. Code lives in
`worker/src/worker/ingestion/` and `worker/src/worker/tasks/ingest.py`; tests
in `worker/tests/ingestion/` and `worker/tests/fixtures/ingestion/`.

## Pipeline shape

```
connector.fetch(since) -> [raw text, ...]
    -> normalise_text (strip HTML, collapse whitespace, redact @mentions)
    -> detect_language (-> en | hi | gu | hinglish, or dropped)
    -> compute_content_hash / hash_author_handle
    -> RawItem
    -> store.insert_raw_items (de-duplicated by the DB's own UNIQUE constraints)
    -> worker.tasks.enrich_item(item_id) per newly-inserted row
```

Every connector builds its `RawItem`s through the single shared
`worker.ingestion.build.build_raw_item` function, so this pipeline runs
identically regardless of source type.

## Connectors

| Connector | Source | Auth | Disabled when |
|---|---|---|---|
| `RssConnector` | one RSS/Atom feed URL | none | — (always enabled; per-feed timeout, conditional GET) |
| `RedditConnector` | one subreddit's new posts + top-level comments | OAuth2 client-credentials (script app, read-only) | `REDDIT_CLIENT_ID`/`REDDIT_CLIENT_SECRET` unset |
| `YouTubeConnector` | a channel's or search query's recent videos + top-level comments | API key | `YOUTUBE_API_KEY` unset |
| `TelegramConnector` | one **public** channel's recent messages | Telethon user session (`api_id`/`api_hash`/session string) | any of `TELEGRAM_API_ID`/`TELEGRAM_API_HASH`/`TELEGRAM_SESSION_STRING` unset |
| `FixtureConnector` | `fixtures/synthetic_items.jsonl` | none | — (always enabled; this is the no-API-keys demo path) |
| `GdeltConnector` (Phase A2) | GDELT DOC 2.0 article search, filtered to India + one language | none | — (always enabled; rate-limited, not key-gated) |
| `BlueskyConnector` (Phase A2) | one Bluesky author feed, or (with credentials) one keyword search | none for an author feed; app password for search | search only: `BLUESKY_HANDLE`/`BLUESKY_APP_PASSWORD` unset (author feeds always run) |
| `ReferenceFeedConnector` (Phase A2) | one fact-checker/official-source RSS feed | none | — (always enabled; writes to `reference_articles`, not `raw_items` — see below) |

A disabled connector logs one line (`"... connector ... disabled: ... not set"`)
and returns `[]`; nothing else breaks, and `worker.tasks.ingest.ingest_source`
records no error for it.

### Reddit / YouTube Data API / X status (December 2026)

Verified by the owner: **Reddit** closed self-service API key creation in
November 2025, stopped accepting new API requests on 31 October 2026, and
ended RSS feeds on 13 November 2026 — `RedditConnector` stays exactly as
Phase A built it (for existing/approved credentials; a comment in
`config/sources.yaml` records this), but no new key can be obtained today.
**YouTube Data API v3** needs Google Cloud billing the owner can't currently
set up. **X's API** is paid. None of this changes any connector's code —
Phase A2 only *adds* key-less alternatives (below) alongside them.

## Phase A2: free sources

The sources below need no API key (GDELT, Google News RSS, YouTube channel
RSS, reference feeds) or at most a free account's app password (Bluesky
search). Every URL/channel id/account handle in `config/sources.yaml` was
fetched or resolved live and confirmed real before being added.

### GDELT DOC 2.0 API (`GdeltConnector`)

Article search over GDELT's global news index (`api.gdeltproject.org`,
`mode=ArtList`, JSON), filtered to India (`sourcecountry:IN`) and to one of
English/Hindi/Gujarati (`sourcelang:...`). GDELT returns article
**metadata only** — title, URL, domain, language, seen date — never the
article body; `text` is the title alone, and this connector never fetches
the linked publisher page. GDELT's own `language` field (a full name like
`"Hindi"`) is mapped to the contract's `Language`; anything else is
dropped.

- **Rate limit:** at most one request every 5 seconds (`GDELT_MIN_INTERVAL_SECONDS`,
  default `5.0`), enforced by a Redis-backed shared limiter
  (`ingestion/ratelimit.RedisRateLimiter`) so this holds across every Celery
  worker process, not just within one.
- **Adding queries:** edit `config/sources.yaml`'s `gdelt:` entries — `query`
  is a GDELT query string (district/city names plus topic terms, combined
  with `OR`/`AND`), `gdelt_language` is `en`/`hi`/`gu`. Add a new entry
  (ideally per language, since one `sourcelang:` applies per request) and
  re-run `make sources-sync`.
- **Not verified live in this sandbox**: GDELT's own server was reachable
  but flaky — most connection attempts reset mid-TLS-handshake, though one
  real request/response round trip did complete (a genuine `429 Too Many
  Requests`, proving reachability) during this phase's own `make
  ingest-once-free` run. See docs/DECISIONS.md PA2-004.

### Google News RSS search (through `RssConnector`, no new connector)

`config/sources.yaml`'s `rss:` entries pointing at
`https://news.google.com/rss/search?q=...&hl=<locale>-IN&gl=IN&ceid=IN:<lang>`
(verified live for `en`/`hi`/`gu`). `clean_google_news_titles: true` strips
the `" - <Publisher Name>"` suffix Google always appends to each entry's
title (a per-source opt-in flag — every other RSS source is unaffected);
the outbound `<link>` (Google's own redirect link, which resolves to the
original publisher article) is kept as-is. `RssConnector` also follows
redirects now (`follow_redirects=True`) since the Hindi-locale query
302-redirects before serving the feed.

- **Adding queries:** edit the `q=` parameter (URL-encode it) to add more
  cities/keywords, or add a new entry per language/topic; re-run
  `make sources-sync`.

### YouTube channel RSS feeds (through `RssConnector`, no key)

`https://www.youtube.com/feeds/videos.xml?channel_id=<id>` — video title and
description only, no key, no quota, **no comments** (unlike the key-gated
`YouTubeConnector` above, which fetches comments via the Data API). Marked
with `config.platform: youtube_rss` (a provenance marker only, no code
branches on it). Five channels verified live by name match in this phase:
VTV Gujarati News and Beyond, News18 Gujarati, ABP Asmita, TV9 Gujarati
(all Gujarati-language), and News18 Hindi.

- **Adding a channel:** find its `channel_id` (`UC...`) — e.g. from the
  channel's page source or a trusted third-party lookup — then verify it
  yourself by actually fetching `https://www.youtube.com/feeds/videos.xml
  ?channel_id=<id>` and confirming the `<title>` matches the channel before
  adding it to `config/sources.yaml`; never guess a channel id.

### Bluesky (`BlueskyConnector`)

Author feeds of configured public accounts (`actor:` in `config/sources.yaml`)
need no login and always run, via the public AppView
(`public.api.bsky.app`). Keyword search (`search_query:`) needs a free
account's app password (`BLUESKY_HANDLE`/`BLUESKY_APP_PASSWORD` — create one
at <https://bsky.app> → Settings → App passwords) and is a clean no-op
without it. Only the post author's **DID** is ever hashed into
`author_handle_hash`; handle, display name and avatar are read and
discarded (never stored) — see docs/DECISIONS.md PA2-005 for why `url` is
left unset and `external_id` uses the post's `cid` rather than its AT-proto
`uri` (which structurally embeds the author's DID).

- **Adding an account:** verify the handle resolves to a real, intended
  account first (e.g. `https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile?actor=<handle>`)
  — a custom-domain handle (like `boomlive.in`) is a strong authenticity
  signal (Bluesky only grants it to an account that's proven DNS control of
  that domain). Then add `actor: "<handle-or-did>"` under `bluesky:` and
  re-run `make sources-sync`.

### Fact-checker / official-source reference feeds (`ReferenceFeedConnector`)

RSS from Indian fact-checkers and official sources (Alt News, BOOM Live,
Factly, PIB), marked `role: reference` on an ordinary `rss:` entry (**not**
a new source type). **These are evidence for the verification agents, not
content to detect stories in**: `ReferenceFeedConnector` writes straight to
a new `reference_articles` table, never `raw_items` — never enriched, never
clustered, never sampled for labelling (see docs/CONTRACTS.md). A future
agents-phase `EvidenceSearch` implementation is expected to query this
table (today still `contracts.fakes.FakeEvidenceSearch`).

- **Adding a feed:** verify the feed URL live first (fetch it, confirm it
  parses as RSS/Atom and the `<title>`/items look right), then add it under
  `rss:` with `role: reference`; re-run `make sources-sync`.
- Sends a descriptive `User-Agent` (`INGESTION_CONTACT_URL`) since several
  of these sites' WAFs reject a generic library `User-Agent` outright (see
  docs/DECISIONS.md PA2-010); one site (PIB) rejects several *other*
  User-Agent conventions too (PA2-011) — this is isolated per-source like
  any other connector failure, not a blocker for the rest.

### `make ingest-once-free`

One live cycle over only the key-less sources (GDELT, Google News RSS,
YouTube channel RSS, Bluesky author feeds, reference feeds) — no API keys
needed at all (Bluesky search still needs its app password). Unlike
`ingest-once`, it isolates one source's live failure from the rest so a
single provider issue doesn't abort the whole report.

## Required environment variables

See `.env.example` for the full list with defaults. Summary:

| Variable | Used by | Required? |
|---|---|---|
| `AUTHOR_HASH_SALT` | every connector (salts `author_handle_hash`) | **Yes**, outside tests — the process raises at the first real use if it's missing |
| `ENRICH_ON_INGEST` | hand-off to `worker.tasks.enrich_item` | No (default `true`) |
| `INGEST_INTERVAL_MINUTES` | Celery beat's `ingest-all` schedule | No (default `10`) |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT` | `RedditConnector` | Only to enable Reddit |
| `YOUTUBE_API_KEY`, `YOUTUBE_DAILY_QUOTA_LIMIT` | `YouTubeConnector` | Only to enable YouTube |
| `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_SESSION_STRING` | `TelegramConnector` | Only to enable Telegram |
| `INGESTION_CONTACT_URL` | `GdeltConnector`, `ReferenceFeedConnector` (User-Agent) | No (default is a placeholder; set it to your own project URL) |
| `GDELT_MIN_INTERVAL_SECONDS` | `GdeltConnector`'s shared rate limiter | No (default `5.0`) |
| `BLUESKY_HANDLE`, `BLUESKY_APP_PASSWORD` | `BlueskyConnector` (keyword search only) | Only to enable Bluesky keyword search; author feeds need neither |

### Getting each API key

**Reddit** (OAuth script app, read-only):
1. Log in to reddit.com, go to <https://www.reddit.com/prefs/apps>.
2. Click "create app" / "create another app" at the bottom.
3. Choose type **script**, give it any name, leave "redirect uri" as
   `http://localhost:8000` (unused for script apps' client-credentials flow).
4. After creating it, the client id is the string under the app's name; the
   client secret is labelled "secret".
5. Set `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`. `REDDIT_USER_AGENT` should
   identify your app, e.g. `tremor-ingestion/0.1 (by /u/your-reddit-username)`
   — Reddit's API policy requires a descriptive, unique user agent.
6. This connector authenticates with the `client_credentials` grant (app-only,
   read-only access to public listings) — no separate Reddit account
   username/password is stored anywhere.

**YouTube Data API v3**:
1. Go to <https://console.cloud.google.com/>, create (or pick) a project.
2. APIs & Services -> Library -> enable "YouTube Data API v3".
3. APIs & Services -> Credentials -> Create credentials -> API key.
4. (Recommended) restrict the key to the YouTube Data API v3.
5. Set `YOUTUBE_API_KEY`. The default daily quota for a new project is
   10,000 units; `YOUTUBE_DAILY_QUOTA_LIMIT` (default 9000) is the
   connector's own self-imposed ceiling, kept a bit under the real quota as a
   safety margin. `search.list` costs 100 units/call, `commentThreads.list`
   costs 1 unit/call (Google's published costs as of this writing — check
   <https://developers.google.com/youtube/v3/determine_quota_cost> if they've
   changed). The connector stops issuing further calls for the rest of the
   (UTC) day once the next call would exceed the limit.

**Telegram** (Telethon, public channels only):
1. Go to <https://my.telegram.org/apps>, log in with a phone number, create an
   application to get an `api_id` and `api_hash`.
2. Generate a **session string** once, out-of-band (never interactively
   inside a worker process or CI): run this locally, enter the phone number
   and login code it asks for, and copy the printed string into
   `TELEGRAM_SESSION_STRING`:
   ```python
   from telethon.sync import TelegramClient
   from telethon.sessions import StringSession

   with TelegramClient(StringSession(), api_id=..., api_hash=...) as client:
       print(client.session.save())
   ```
3. Set `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_SESSION_STRING`.
4. Only **public** channels are ever read (`client.get_entity("@channel")` on
   a public username); this connector never joins a private group, never
   reads a DM, and never posts/sends anything.

## Rate limits and quotas

- **RSS**: no rate limit enforced by this connector beyond a 15s per-feed
  timeout; conditional GET (ETag/`If-Modified-Since`, stored in
  `sources.config`) means an unchanged feed costs the remote server a cheap
  304 response.
- **Reddit**: respects `x-ratelimit-remaining`/`x-ratelimit-reset` response
  headers (logs and backs off); a `429` stops that source's listing fetch for
  the current cycle rather than retrying in a hot loop.
- **YouTube**: see the quota tracking above (`ingestion/quota.py`). Known
  limitation (`docs/DECISIONS.md` PA-004): the counter lives in the Celery
  worker process's memory, so it resets if the process restarts.
- **Telegram**: Telethon's own flood-wait handling applies; a `FloodWaitError`
  propagates out of the connector (not swallowed) so
  `worker.tasks.ingest.ingest_source` records it as that source's `last_error`
  without crashing the rest of the fan-out.

## Privacy rules (enforced in code, not just by convention)

- `author_handle_hash = SHA-256(f"{AUTHOR_HASH_SALT}:{raw_handle}")` — the raw
  handle itself is never passed to a `RawItem` field, never logged, never
  written anywhere.
- Every connector passes only an **identifier** (a channel id, not a display
  name) into hashing where an API response offers both — see
  `YouTubeConnector`'s `authorChannelId` vs. the discarded
  `authorDisplayName`/`authorChannelUrl`.
- `normalise_text` rewrites every `@mention` in stored text to the fixed
  placeholder `@user`.
- No raw username, display name, profile URL, avatar URL or follower count is
  ever stored. `worker/tests/ingestion/test_reddit_connector.py`,
  `test_youtube_connector.py` and `test_telegram_connector.py` each include a
  "never leaks" test that asserts the invented raw handle/display name used in
  that connector's fixture never appears in any built `RawItem`'s JSON dump.
- **Phase A2:** `BlueskyConnector` hashes only the post author's DID (an
  opaque identifier, like `YouTubeConnector`'s `authorChannelId`) — handle,
  display name and avatar are read off the same API response and discarded.
  It goes one step further than every other connector: since there's no
  public Bluesky web link for a post that doesn't embed either the DID or
  the handle, `url` is left unset entirely and `external_id` uses the post's
  content-derived `cid` instead, so the DID never appears anywhere outside
  its own salted hash (see docs/DECISIONS.md PA2-005).
  `worker/tests/ingestion/test_bluesky_connector.py::
  test_bluesky_never_leaks_handle_displayname_or_avatar` and
  `test_bluesky_never_embeds_the_did_in_url_or_external_id` cover both.

## Language detection

`worker/src/worker/ingestion/language.py`: script detection (Devanagari ->
`hi`, Gujarati script -> `gu`) takes priority; otherwise a romanised
Hindi/Gujarati word-ratio threshold detects `hinglish`; otherwise a
confidence-margin check against `lingua`'s per-language scores decides
between `en` and dropping the item as "some other, unsupported language"
(see `docs/DECISIONS.md` PA-005 for why a plain top-1 pick isn't used).
Measured accuracy on `fixtures/synthetic_items.jsonl`'s 200 labelled posts:
see the Phase A final report (`worker/tests/ingestion/test_language.py::
test_accuracy_on_synthetic_fixtures` prints and asserts it).

## De-duplication

`content_hash = SHA-256` of the stored text, lower-cased, URLs stripped,
whitespace collapsed — computed in `ingestion/hashing.py`. `raw_items`' two
UNIQUE constraints (`content_hash`; `(source_id, external_id)`) are the actual
de-dup guard: `ingestion/store.insert_raw_items` issues a bare
`INSERT ... ON CONFLICT DO NOTHING RETURNING id`, which both skips any
conflicting row (whichever constraint it hits) and tells the caller exactly
which ids were newly inserted — nothing here ever raises on a duplicate.
`reference_articles` uses the same `content_hash` approach via its own
`content_hash` UNIQUE column and `ingestion/store.insert_reference_articles`
(a separate table, but the identical bare-`ON CONFLICT DO NOTHING` pattern).

**Phase A2:** `build_raw_item` now also guards `external_id` itself —
`raw_items.external_id` is `VARCHAR(300)`, and some real feeds' ids exceed
that (Google News RSS's opaque `<guid>` tokens, found by actually running
`make ingest-once-free` against the live feed, not a fixture). An
over-length `external_id` is replaced with a deterministic
`sha256:<hex>` string (`ingestion/hashing.safe_external_id`) before it ever
reaches a `RawItem`, so the same item always maps to the same stored id
across repeated fetches — see docs/DECISIONS.md PA2-009.

## Scheduling

- `worker.tasks.ingest_all` runs on Celery beat every `INGEST_INTERVAL_MINUTES`
  (see `worker/src/worker/app.py`'s Phase A section, and the `beat` service in
  `docker-compose.yml`). It fans out one `worker.tasks.ingest_source(source_id)`
  per active `sources` row.
- Each `ingest_source` call reads that source's `last_fetched_at` as `since`
  (defaulting to 48h ago for a never-fetched source), builds the matching
  connector, stores new items, and updates `last_fetched_at`/`last_error`/
  `fetch_count`.
- A transient error (`httpx.TimeoutException`/`ConnectError`/`ReadError`) is
  retried with exponential backoff up to 3 times before being recorded as
  `last_error`. Any other error (auth failure, bad config, a parsing bug) is
  recorded immediately without a retry. Either way, one source's failure never
  stops `ingest_all`'s fan-out to the rest.

## Adding a source

Add an entry to `config/sources.yaml` under the right source type, then run
`make sources-sync`:

```yaml
rss:
  - name: "Some Outlet"
    url: "https://example.com/feed.xml"   # verify it returns a real feed first
    language_hint: en                      # optional: en | hi | gu | hinglish
reddit:
  - name: "r/somewhere"
    subreddit: "somewhere"
youtube:
  - name: "A channel"
    channel_id: "UC..."                   # or: query: "some search terms"
telegram:
  - name: "A public channel"
    channel: "@public_channel_username"
# --- Phase A2 ---
gdelt:
  - name: "A GDELT query"
    query: "City OR District AND (topic1 OR topic2)"   # verify GDELT's query syntax
    gdelt_language: en                                  # en | hi | gu
bluesky:
  - name: "An author feed"
    actor: "handle.bsky.social"        # or a did:plc:... — verify it resolves first
  - name: "A keyword search"
    search_query: "some search terms"  # only runs with BLUESKY_HANDLE/BLUESKY_APP_PASSWORD
# A Google News RSS search or YouTube channel RSS feed is just another `rss:`
# entry (see the two sections above for the URL patterns and the
# `clean_google_news_titles`/`platform` config flags). A fact-checker/
# official-source feed is also an `rss:` entry, with `role: reference`.
# --- end Phase A2 ---
```

Each source gets a stable id derived from `(type, name)`
(`ingestion/store.source_id_for`), so re-running `make sources-sync` after
editing the file is always safe (upsert, never a duplicate row).

## Running it

- `make sources-sync` — upsert `config/sources.yaml` into `sources`.
- `make ingest-once` — one live cycle over every active source (hits real
  APIs; needs whichever credentials are configured — any without them are
  skipped, logged, harmless).
- `make ingest-once-free` — **Phase A2.** One live cycle over only the
  key-less sources (GDELT, Google News RSS, YouTube channel RSS, Bluesky
  author feeds, reference feeds); isolates one source's live failure from
  the rest.
- `make ingest-fixtures` — replay `fixtures/synthetic_items.jsonl` through the
  real pipeline; needs no API keys at all, safe to run repeatedly (idempotent).

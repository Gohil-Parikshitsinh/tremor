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

A disabled connector logs one line (`"... connector ... disabled: ... not set"`)
and returns `[]`; nothing else breaks, and `worker.tasks.ingest.ingest_source`
records no error for it.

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
```

Each source gets a stable id derived from `(type, name)`
(`ingestion/store.source_id_for`), so re-running `make sources-sync` after
editing the file is always safe (upsert, never a duplicate row).

## Running it

- `make sources-sync` — upsert `config/sources.yaml` into `sources`.
- `make ingest-once` — one live cycle over every active source (hits real
  APIs; needs whichever credentials are configured — any without them are
  skipped, logged, harmless).
- `make ingest-fixtures` — replay `fixtures/synthetic_items.jsonl` through the
  real pipeline; needs no API keys at all, safe to run repeatedly (idempotent).

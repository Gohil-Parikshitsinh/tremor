"""Phase A: the real ingestion layer.

Connectors collect public posts/articles (RSS, Reddit, YouTube, Telegram, plus a
fixture replay connector for demos with no API keys), normalise them into
`contracts.models.RawItem`, detect language, de-duplicate and store them in
`raw_items`, then hand each newly-stored item to enrichment via the
`worker.tasks.enrich_item` Celery task. See docs/INGESTION.md.
"""

from __future__ import annotations

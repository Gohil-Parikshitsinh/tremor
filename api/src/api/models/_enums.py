"""Named Postgres ENUM types shared by the ORM models.

Kept in one place so the same `sa.Enum` instance (and thus the same Postgres
type name) is reused everywhere a column needs it, instead of being redefined
per-column.
"""

from __future__ import annotations

import sqlalchemy as sa

source_type_enum = sa.Enum("rss", "reddit", "youtube", "telegram", name="source_type")
language_enum = sa.Enum("en", "hi", "gu", "hinglish", name="language")
place_kind_enum = sa.Enum("state", "district", "city", "town", "area", name="place_kind")
signal_type_enum = sa.Enum(
    "spike", "fast_spread", "provocative_language", "new_claim", name="signal_type"
)
severity_enum = sa.Enum("low", "medium", "high", name="severity")
alert_category_enum = sa.Enum("rumour", "tension", name="alert_category")
alert_status_enum = sa.Enum("pending", "approved", "dismissed", name="alert_status")
label_value_enum = sa.Enum("rumour", "tension", "normal", name="label_value")

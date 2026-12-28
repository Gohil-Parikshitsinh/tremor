"""SQLAlchemy ORM models for every table in docs/CONTRACTS.md's schema section.

Importing this module registers every model on `Base.metadata`, which is what
Alembic's `env.py` and the initial migration rely on.
"""

from api.db.base import Base
from api.models.alert import Alert
from api.models.audit_log import AuditLog
from api.models.enrichment import Enrichment
from api.models.gazetteer import GazetteerEntry
from api.models.label import Label
from api.models.raw_item import RawItem
from api.models.reference_article import ReferenceArticle  # --- Phase A2 ---
from api.models.signal import Signal
from api.models.source import Source
from api.models.story import Story, StoryItem
from api.models.verification_run import VerificationRun  # --- Phase F ---

__all__ = [
    "Alert",
    "AuditLog",
    "Base",
    "Enrichment",
    "GazetteerEntry",
    "Label",
    "RawItem",
    "ReferenceArticle",  # --- Phase A2 ---
    "Signal",
    "Source",
    "Story",
    "StoryItem",
    "VerificationRun",  # --- Phase F ---
]

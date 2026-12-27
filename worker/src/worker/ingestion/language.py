"""Language detection: maps normalised text to `contracts.models.Language`.

Priority (see docs/CONTRACTS.md / the Phase A brief):
1. Devanagari script present -> "hi".
2. Gujarati script present -> "gu".
3. Latin script: a romanised Hindi/Gujarati word-ratio above a threshold -> "hinglish".
4. Otherwise Latin script, confidently a *different* language (not English) -> dropped
   (returns `None`; the caller counts and discards these items).
5. Otherwise -> "en".

No model download at runtime: `lingua` bundles its n-gram language models as
package data (fetched once at `pip install` time, like any other dependency),
so detection itself never touches the network or a model registry (see
docs/DECISIONS.md PA-003).
"""

from __future__ import annotations

import re
from functools import lru_cache

from contracts.models import Language
from lingua import Language as LinguaLanguage
from lingua import LanguageDetector, LanguageDetectorBuilder

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_GUJARATI_RE = re.compile(r"[\u0A80-\u0AFF]")
_WORD_RE = re.compile(r"[A-Za-z']+")

# Romanised Hindi/Gujarati function words and common content words that rarely
# appear as ordinary English words (deliberately excludes collisions with
# common English words such as "the"/"main"/"ho"/"me"; see docs/DECISIONS.md PA-002
# for how this list and the threshold below were tuned against the synthetic
# fixtures).
_HINGLISH_WORDS = frozenset(
    [
        "hai", "hain", "nahi", "nahin", "kya", "kyun", "kyon", "kaise", "kaisi",
        "kaisa", "kahan", "kab", "kyunki", "kyuki", "raha", "rahi", "rahe",
        "rha", "rhi", "rhe", "tha", "thi", "thay", "ho", "hoga", "hogi",
        "honge", "hua", "hui", "hue", "mein", "mai", "mujhe", "tum", "tumhe",
        "aap", "aapko", "hum", "humein", "ye", "yeh", "woh", "wo", "ka", "ki",
        "ke", "ko", "se", "kar", "karo", "kiya", "kiye", "kijiye", "karte",
        "karta", "karti", "shuru", "shuruaat", "chalu", "gaya", "gayi",
        "gaye", "jaa", "achi", "acha", "ache", "bura", "buri", "achha",
        "accha", "thik", "theek", "sahi", "galat", "bilkul", "aaj", "kal",
        "subah", "shaam", "raat", "hafte", "hafta", "mahine", "abhi",
        "turant", "log", "logo", "logon", "sabhi", "sab", "koi", "kuch",
        "bhi", "yaar", "paani", "khana", "ghar", "bazar", "dukan", "sadak",
        "gaadi", "gali", "mohalla", "shehar", "confirm", "please", "sun",
        "suna", "suni", "pata", "pataa", "chaliye", "dekho", "dekha", "aisa",
        "aisi", "aise", "waisa", "waise", "itna", "itni", "itne", "kitna",
        "kitni", "kitne", "hogaya", "hogayi", "hogaye", "bola", "boli",
        "bole", "bolna", "poochna", "chhe", "chhay", "chhey", "karva",
        "karvu", "thayu", "thai", "gai", "chale", "karyu", "aapne", "unhone",
        "kahi",
    ]
)

# Threshold tuned against fixtures/synthetic_items.jsonl: >= 10% of a pure-Latin
# text's words being romanised Hindi/Gujarati function words is a strong signal
# of code-switching (the planted fixture's genuine "en" posts never cross it).
_HINGLISH_RATIO_THRESHOLD = 0.10

# A modest set of other languages that plausibly show up in Latin-script public
# posts (global Reddit/YouTube comments); anything lingua confidently assigns to
# one of these, instead of English, is "any other language" and gets dropped.
_OTHER_LATIN_LANGUAGES = (
    LinguaLanguage.FRENCH,
    LinguaLanguage.SPANISH,
    LinguaLanguage.GERMAN,
    LinguaLanguage.PORTUGUESE,
    LinguaLanguage.ITALIAN,
    LinguaLanguage.INDONESIAN,
    LinguaLanguage.MALAY,
    LinguaLanguage.TURKISH,
    LinguaLanguage.VIETNAMESE,
)


@lru_cache
def _detector() -> LanguageDetector:
    languages = (LinguaLanguage.ENGLISH, *_OTHER_LATIN_LANGUAGES)
    return LanguageDetectorBuilder.from_languages(*languages).build()


def _hinglish_ratio(words: list[str]) -> float:
    if not words:
        return 0.0
    hits = sum(1 for w in words if w in _HINGLISH_WORDS)
    return hits / len(words)


def detect_language(text: str) -> Language | None:
    """Detect `text`'s language, or `None` if it should be dropped (uncounted
    for storage, but the caller logs/counts the drop).

    `text` should already have gone through `normalise_text`.
    """
    stripped = text.strip()
    if not stripped:
        return None

    if _DEVANAGARI_RE.search(stripped):
        return "hi"
    if _GUJARATI_RE.search(stripped):
        return "gu"

    words = [w.lower() for w in _WORD_RE.findall(stripped)]
    if not words:
        # Emoji-only, digits-only, punctuation-only: nothing to classify.
        return None

    if _hinglish_ratio(words) >= _HINGLISH_RATIO_THRESHOLD:
        return "hinglish"

    return _classify_remaining_latin_text(stripped)


# For short, real-world posts (a reddit title, a one-line comment), lingua's
# confidence values are often close together (e.g. German 0.21 vs English
# 0.20) and its single top pick can land on the wrong one purely by chance; a
# low-margin "win" like that must not drop a routine English post. Only a
# clear, confident win for a different language drops the item; see
# docs/DECISIONS.md PA-004 for the values this was tuned against.
_OTHER_LANGUAGE_MIN_CONFIDENCE = 0.5
_OTHER_LANGUAGE_MIN_MARGIN_OVER_ENGLISH = 0.3


def _classify_remaining_latin_text(text: str) -> Language | None:
    confidences = {
        c.language: c.value for c in _detector().compute_language_confidence_values(text)
    }
    english_confidence = confidences.get(LinguaLanguage.ENGLISH, 0.0)
    top_language, top_confidence = max(confidences.items(), key=lambda kv: kv[1])

    if top_language == LinguaLanguage.ENGLISH:
        return "en"
    if (
        top_confidence >= _OTHER_LANGUAGE_MIN_CONFIDENCE
        and (top_confidence - english_confidence) >= _OTHER_LANGUAGE_MIN_MARGIN_OVER_ENGLISH
    ):
        return None
    # Ambiguous: default to English rather than silently dropping a routine
    # short post on a low-confidence guess.
    return "en"

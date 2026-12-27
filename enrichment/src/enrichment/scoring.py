"""Inflammatory-score lexicon and blend. Pure functions, no ML, no network —
these are unit-tested directly (see tests/test_scoring.py).

Ethics rule (docs/CONTRACTS.md / docs/LABELLING_GUIDE.md): every phrase here
targets *what the text urges or claims* (a call to action, panic/urgency
framing) — never a religion, caste, community or political party name. A
sentence that merely mentions a community must never score higher for that
reason; `tests/test_scoring.py::test_identity_mention_does_not_raise_score`
proves it with paired sentences.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

LEXICON_VERSION = "pb-lexicon-v1"

# Calls to action: phrases that urge the reader to physically act, spread the
# post, or treat danger as already arriving. English, Hindi (Devanagari),
# Gujarati and common Hinglish/romanised forms.
_CALL_TO_ACTION_PHRASES: tuple[str, ...] = (
    # English
    "come out on the streets",
    "take to the streets",
    "gather now",
    "assemble immediately",
    "spread the word",
    "share before it is deleted",
    "share before it's deleted",
    "warn everyone",
    "tell everyone",
    "do not go outside",
    "don't go outside",
    "stay off the streets",
    "they are coming",
    "they're coming",
    "arm yourselves",
    "protect yourselves",
    # Hindi (Devanagari)
    "सड़कों पर उतरो",
    "सड़क पर आ जाओ",
    "सबको बताओ",
    "फैला दो",
    "डिलीट होने से पहले शेयर करो",
    "वे आ रहे हैं",
    "घर से मत निकलो",
    # Gujarati
    "રસ્તા પર આવો",
    "બધાને કહો",
    "ફેલાવો",
    "તેઓ આવી રહ્યા છે",
    "ઘરની બહાર ન નીકળો",
    # Hinglish / romanised
    "sabko bolo",
    "sabko batao",
    "share karo abhi",
    "turant share karo",
    "bahar mat niklo",
    "ghar se mat niklo",
    "delete hone se pehle share karo",
    "phaila do",
    "sab ko bata do",
)

# Urgent rumour framing / panic: these flag an *unverified, urgent* claim
# style, independent of any call to action.
_PANIC_PHRASES: tuple[str, ...] = (
    "urgent",
    "breaking",
    "emergency",
    "please confirm",
    "can anyone confirm",
    "is this true",
    "koi confirm karo",
    "confirm karo",
    "sach hai kya",
    "stay safe everyone",
    "अफवाह",
    "तुरंत",
    "ब्रेकिंग",
    "क्या यह सच है",
    "તાત્કાલિક",
    "બ્રેકિંગ",
    "શું આ સાચું છે",
    "savdhan raho",
    "सावधान रहें",
    "સાવધાન રહો",
)

_LEXICON: tuple[str, ...] = _CALL_TO_ACTION_PHRASES + _PANIC_PHRASES

_CAPS_WORD_RE = re.compile(r"\b[A-Z]{3,}\b")


@dataclass(frozen=True)
class ScoreWeights:
    """Documented, tested weights for the inflammatory-score blend. Must sum
    to 1.0 (checked by tests/test_scoring.py::test_weights_sum_to_one)."""

    toxicity: float = 0.40
    lexicon: float = 0.45
    punctuation: float = 0.15


DEFAULT_WEIGHTS = ScoreWeights()


def lexicon_hits(text_in: str) -> list[str]:
    """Which lexicon phrases appear in `text_in` (case-insensitive substring
    match; case-folding is a no-op for Devanagari/Gujarati, which is fine
    since those scripts have no case to fold)."""
    lowered = text_in.lower()
    return [phrase for phrase in _LEXICON if phrase.lower() in lowered]


def lexicon_score(text_in: str) -> float:
    """Normalised 0-1 score: 3+ distinct lexicon hits already saturates it."""
    return min(1.0, len(lexicon_hits(text_in)) / 3)


def punctuation_intensity(text_in: str) -> float:
    """Exclamation marks + ALL-CAPS words (Latin script only; the other
    scripts here have no letter case), normalised 0-1."""
    exclaim_count = text_in.count("!")
    caps_words = len(_CAPS_WORD_RE.findall(text_in))
    return min(1.0, (exclaim_count + caps_words) / 5)


def inflammatory_score(
    text_in: str, toxicity: float, weights: ScoreWeights = DEFAULT_WEIGHTS
) -> float:
    """Weighted blend of toxicity, the calls-to-action/panic lexicon, and
    exclamation/caps intensity. Always clipped to [0, 1]."""
    lex = lexicon_score(text_in)
    punct = punctuation_intensity(text_in)
    score = weights.toxicity * toxicity + weights.lexicon * lex + weights.punctuation * punct
    return max(0.0, min(1.0, score))

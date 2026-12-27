from __future__ import annotations

import json
from pathlib import Path

from worker.ingestion.language import detect_language

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE_PATH = REPO_ROOT / "fixtures" / "synthetic_items.jsonl"


def test_detect_english() -> None:
    assert detect_language("The city council approved the new budget yesterday") == "en"


def test_detect_hindi_devanagari() -> None:
    assert detect_language("शहर में आज बारिश हुई और सड़कें गीली हो गईं") == "hi"


def test_detect_gujarati_script() -> None:
    assert detect_language("આજે શહેરમાં વરસાદ પડ્યો અને રસ્તાઓ ભીના થઈ ગયા") == "gu"


def test_detect_hinglish_romanised_code_switching() -> None:
    text = "Yaar aaj mausam kharab hai, confirm karo kya tum aa rahe ho shaam ko"
    assert detect_language(text) == "hinglish"


def test_mixed_devanagari_and_latin_script_is_hindi() -> None:
    # Hindi fixtures keep place names in Latin script; Devanagari presence wins.
    assert detect_language("Nadiad की लाइब्रेरी आज बंद है") == "hi"


def test_mixed_gujarati_and_latin_script_is_gujarati() -> None:
    assert detect_language("Porbandar માં આજે રોડ રિપેરિંગ કામ શરૂ થયું") == "gu"


def test_emoji_only_text_is_dropped() -> None:
    assert detect_language("🙂🙂🙂👍") is None


def test_digits_only_text_is_dropped() -> None:
    assert detect_language("12345 67890") is None


def test_empty_text_is_dropped() -> None:
    assert detect_language("") is None
    assert detect_language("   ") is None


def test_confidently_non_english_latin_text_is_dropped() -> None:
    french = "Le gouvernement a annoncé de nouvelles mesures pour la ville aujourd'hui"
    assert detect_language(french) is None


def test_very_long_english_text_is_handled() -> None:
    text = "The council approved the new road repair budget today. " * 500
    assert detect_language(text) == "en"


def test_very_long_hinglish_text_is_handled() -> None:
    text = "Yaar confirm karo kya tum aa rahe ho aaj shaam ko bazar mein. " * 500
    assert detect_language(text) == "hinglish"


def test_accuracy_on_synthetic_fixtures() -> None:
    """Measures detect_language's accuracy against the ~200 labelled synthetic
    posts (ground truth: each line's own `language` field, assigned by the
    fixture generator). Reported in the Phase A final report.
    """
    rows = []
    with FIXTURE_PATH.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))

    correct = 0
    for row in rows:
        if detect_language(row["text"]) == row["language"]:
            correct += 1

    accuracy = correct / len(rows)
    print(f"\nlanguage detection accuracy on fixtures: {correct}/{len(rows)} ({accuracy:.1%})")
    # Measured 200/200 when this was tuned; a looser bound keeps the test from
    # being flaky against incidental wordlist/threshold tweaks.
    assert accuracy >= 0.95

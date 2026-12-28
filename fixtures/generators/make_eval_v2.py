"""Generates `fixtures/synthetic_eval_v2.jsonl`, Phase E2's held-out
evaluation fixture.

**All content is invented**: every post, handle, outlet and claim below is
fabricated for testing; no real person, handle or event is represented (same
rule as `fixtures/README.md`).

Fixed `random.seed(SEED)`: re-running this script produces byte-identical
output. Once frozen (its SHA-256 recorded in `docs/DECISIONS.md` and
`eval/stories/README.md`), **never edit the output file** — regenerate a new
`v3` instead and say so (see the Phase E2 brief).

~500 invented posts over a 72-hour window, each with a ground-truth
`event_id`, covering:

- 2 planted rumours (`rumour_toll_tax` spreads across 5 districts, paraphrased
  across en/hi/gu/hinglish — also the "hard positive: one rumour across 4+
  districts, paraphrased" case; `rumour_school_closure` is smaller, 2
  districts) and 2 planted tension events (`tension_market_dispute`,
  `tension_land_dispute`), each escalating in volume and inflammatory
  language, ending in an official response, same shape as Phase E's v1
  fixture but entirely new wording.
- `spam_burst_claim`: one invented author hash posting the same unverified
  claim 15 times in ~2 hours. Must never fire a signal on its own (single
  distinct author) — this is what `SIGNAL_MIN_DISTINCT_AUTHORS` exists to
  prove.
- 42 background events (`bg_*`), sizes from 1 to 30 posts, including:
  - `bg_multilingual_fest`: one event reported in English, Hindi and
    Gujarati (hard positive for clustering across scripts).
  - `bg_gdelt_flyover`: short, headline-only posts (GDELT/Google-News style,
    no body) about one event.
  - a same-city/same-day pair (`bg_metro_ahmedabad` /
    `bg_vendor_eviction_ahmedabad`): two different Ahmedabad events on the
    same day (hard negative).
  - three shared-vocabulary pairs on "water", "protest" and "accident" —
    same topic word, unrelated events (hard negative).
  - 5 generic-templated-headline events sharing near-identical phrasing
    across different districts/topics (hard negative: shared vocabulary).
  - 27 "routine" filler events (weather/sports/civic/culture) across many
    districts and all 4 languages, sizes spread 1-30.

Usage: `uv run python fixtures/generators/make_eval_v2.py` (writes
`fixtures/synthetic_eval_v2.jsonl` and prints its SHA-256 and post count).
"""

from __future__ import annotations

import csv
import hashlib
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
GAZETTEER_CSV = REPO_ROOT / "fixtures" / "gazetteer_gujarat.csv"
OUT_PATH = REPO_ROOT / "fixtures" / "synthetic_eval_v2.jsonl"

SEED = 20260211
START = datetime(2026, 3, 2, 6, 0, tzinfo=UTC)  # distinct window from v1 (2026-01-05)
WINDOW_HOURS = 72

SOURCE_NAMES: dict[str, list[str]] = {
    "rss": ["Gujarat Daily Wire", "Saurashtra Herald", "Kutch Times", "Gandhinagar Gazette"],
    "reddit": ["r/india", "r/gujarat", "r/ahmedabad"],
    "youtube": ["Gujarat News Now", "Saurashtra Updates"],
    "telegram": ["GujaratAlerts", "LocalNewsGJ"],
    "gdelt": ["GDELT: Gujarat (English)"],
}

AUTHOR_POOL = [f"user_{i:03d}" for i in range(1, 120)]
NEWS_AUTHORS = ["newsdesk_1", "newsdesk_2", "civic_updates", "local_reporter_1", "local_reporter_2"]

SUFFIXES_EN = ["", ", according to local reports.", ", residents said.", ", officials confirmed."]
SUFFIXES_HI = ["", ", स्थानीय लोगों ने बताया।", ", अधिकारियों ने पुष्टि की।"]
SUFFIXES_GU = ["", ", સ્થાનિક લોકોએ જણાવ્યું.", ", અધિકારીઓએ પુષ્ટિ કરી."]
SUFFIXES_HINGLISH = ["", ", local logo ne bataya.", ", officials ne confirm kiya."]


def load_gazetteer() -> dict[str, dict[str, str]]:
    districts: dict[str, dict[str, str]] = {}
    with GAZETTEER_CSV.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["kind"] == "district":
                districts[row["name"]] = {
                    "en": row["name"],
                    "hi": row["name_hi"] or row["name"],
                    "gu": row["name_gu"] or row["name"],
                }
    return districts


DISTRICTS = load_gazetteer()
DISTRICT_NAMES = list(DISTRICTS.keys())


class PostBuilder:
    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.rows: list[dict[str, Any]] = []
        self._counter = 0

    def add(
        self,
        *,
        event_id: str,
        text: str,
        language: str,
        published_at: datetime,
        source_type: str = "rss",
        author_handle: str | None = None,
    ) -> None:
        self._counter += 1
        external_id = f"v2-{self._counter:04d}"
        source_name = self.rng.choice(SOURCE_NAMES[source_type])
        author = author_handle or self.rng.choice(AUTHOR_POOL)
        self.rows.append(
            {
                "source_type": source_type,
                "source_name": source_name,
                "external_id": external_id,
                "url": f"https://example-{source_type}.test/posts/{external_id}",
                "author_handle": author,
                "text": text,
                "language": language,
                "published_at": published_at.isoformat(),
                "event_id": event_id,
            }
        )


def district_text(key: str, lang: str) -> str:
    # Hinglish posts use the romanised (English) district name, same
    # convention v1's fixture uses for Hinglish place names.
    return DISTRICTS[key]["en" if lang == "hinglish" else lang]


def spread_times(start: datetime, hours: float, n: int, rng: random.Random) -> list[datetime]:
    """n event times spread over `hours`, front-loaded-random but monotonic-ish
    (sorted), simulating a story that gains volume over time."""
    offsets = sorted(rng.uniform(0, hours) for _ in range(n))
    return [start + timedelta(hours=o) for o in offsets]


# --- Planted rumour 1: toll tax, 5 districts, paraphrased across languages ---

_TOLL_DISTRICTS = ["Anand", "Vadodara", "Kheda", "Bharuch", "Surat"]

_TOLL_EN = [
    "Unconfirmed posts claim a surprise toll tax will start on the {d} highway "
    "from tomorrow; drivers told to carry extra cash",
    "Message going around {d} says toll charges on the highway are being hiked "
    "overnight, no official order shown yet",
    "Friends in {d} are forwarding a warning that tomorrow's highway toll will "
    "suddenly double, nobody has confirmed this",
    "Local group chats in {d} are buzzing about a new toll tax starting "
    "tomorrow, share before it is deleted",
    "Is this true? Hearing that {d} highway toll is going up from tomorrow, "
    "can anyone confirm",
    "Breaking: claim spreading in {d} that the highway toll booth will start "
    "charging double from tomorrow morning, warn everyone",
]
_TOLL_HI = [
    "{d} में अफवाह फैल रही है कि कल से हाईवे टोल अचानक बढ़ा दिया जाएगा",
    "{d} के लोग शेयर कर रहे हैं कि कल से टोल टैक्स में भारी बढ़ोतरी होगी, सच है क्या",
    "{d} हाईवे पर कल से नया टोल टैक्स लगने की खबर, सबको बताओ",
    "ब्रेकिंग: {d} में कल से टोल दोगुना होने का दावा, अभी तक कोई पुष्टि नहीं, फैला दो",
]
_TOLL_GU = [
    "{d} માં અફવા ફેલાઈ રહી છે કે કાલથી હાઈવે ટોલ અચાનક વધારી દેવાશે",
    "{d} ના લોકો શેર કરી રહ્યા છે કે કાલથી ટોલ ટેક્સ બમણો થશે, શું આ સાચું છે",
    "{d} હાઈવે પર કાલથી નવો ટોલ ટેક્સ લાગશે તેવી ખબર, બધાને કહો",
]
_TOLL_HINGLISH = [
    "{d} mein sun rahe hain ki kal se highway toll achanak double ho jayega, "
    "koi confirm karo",
    "{d} ke logo ne share kiya hai ki kal se toll tax badhne wala hai, sach hai "
    "kya, sabko batao",
    "Breaking: {d} highway pe kal se naya toll tax lagne ki baat chal rahi "
    "hai, turant share karo",
]
_TOLL_DENIAL = (
    "Anand Highway Authority denies any new toll tax, calls the viral message "
    "a false rumour; no change in highway charges"
)


def gen_rumour_toll_tax(builder: PostBuilder, rng: random.Random) -> None:
    n = 40
    times = spread_times(START, 30.0, n - 1, rng)
    banks = {"en": _TOLL_EN, "hi": _TOLL_HI, "gu": _TOLL_GU, "hinglish": _TOLL_HINGLISH}
    langs = ["en", "hi", "gu", "hinglish"]
    for i, t in enumerate(times):
        # Later districts join later (spread), earliest 2 districts start together.
        district = _TOLL_DISTRICTS[min(i // 7, len(_TOLL_DISTRICTS) - 1)]
        lang = langs[i % len(langs)]
        template = banks[lang][i % len(banks[lang])]
        text = template.format(d=district_text(district, lang))
        builder.add(
            event_id="rumour_toll_tax",
            text=text,
            language=lang,
            published_at=t,
            source_type=rng.choice(["rss", "reddit", "telegram", "youtube"]),
        )
    # Official denial, last item, English, from the authority's own handle.
    builder.add(
        event_id="rumour_toll_tax",
        text=_TOLL_DENIAL,
        language="en",
        published_at=START + timedelta(hours=30.5),
        source_type="rss",
        author_handle="anand_highway_authority",
    )


# --- Planted rumour 2: school closure (gas leak), 2 districts ---

_GAS_DISTRICTS = ["Rajkot", "Jamnagar"]
_GAS_EN = [
    "Panic message going around {d} claims all schools will shut tomorrow "
    "because of a gas leak near the industrial estate, please confirm",
    "Parents in {d} are forwarding a warning to keep children home tomorrow, "
    "unconfirmed gas leak rumour spreading fast, share before it is deleted",
    "Can anyone confirm the {d} school closure news going around, people "
    "saying there's a gas leak nearby",
]
_GAS_HI = [
    "{d} में अफवाह है कि गैस रिसाव के कारण कल सभी स्कूल बंद रहेंगे, सावधान रहें",
    "{d} के अभिभावक कल बच्चों को घर रखने की चेतावनी शेयर कर रहे हैं, सच है क्या",
]
_GAS_GU = [
    "{d} માં અફવા છે કે ગેસ લીકેજના કારણે કાલે બધી શાળાઓ બંધ રહેશે, સાવધાન રહો",
]
_GAS_DENIAL = (
    "District education office denies any school closure order, says the gas "
    "leak claim is unverified and schools will function normally"
)


def gen_rumour_school_closure(builder: PostBuilder, rng: random.Random) -> None:
    n = 21
    times = spread_times(START + timedelta(hours=4), 18.0, n, rng)
    banks = {"en": _GAS_EN, "hi": _GAS_HI, "gu": _GAS_GU}
    langs = ["en", "en", "hi", "gu"]
    for i, t in enumerate(times):
        district = _GAS_DISTRICTS[0] if i % 3 != 0 else _GAS_DISTRICTS[1]
        lang = langs[i % len(langs)]
        template = banks[lang][i % len(banks[lang])]
        text = template.format(d=district_text(district, lang))
        builder.add(
            event_id="rumour_school_closure",
            text=text,
            language=lang,
            published_at=t,
            source_type=rng.choice(["reddit", "telegram", "rss"]),
        )
    builder.add(
        event_id="rumour_school_closure",
        text=_GAS_DENIAL,
        language="en",
        published_at=START + timedelta(hours=23),
        source_type="rss",
        author_handle="district_education_office",
    )


# --- Planted tension 1: market-stall dispute, Rajkot ---

_MARKET_EN = [
    "Heated argument broke out between street vendors in {d} over stall "
    "placement near the market entrance",
    "Tempers rising at {d} market, vendors shouting over who gets which "
    "spot, crowd gathering",
    "Things getting tense at {d} market over stall placement, people are "
    "saying gather now before it escalates",
    "Vendors in {d} market urging others to come out on the streets over the "
    "stall dispute, situation getting worse",
    "Police called to {d} market after the stall placement argument turned "
    "into a shoving match, assemble immediately being shared in local groups",
]
_MARKET_RESPONSE = (
    "{d} police confirm officers deployed to the market after the stall "
    "dispute, situation now under control, urge residents to stay off the "
    "streets near the market"
)


def gen_tension_market_dispute(builder: PostBuilder, rng: random.Random) -> None:
    n = 19
    times = spread_times(START + timedelta(hours=2), 14.0, n, rng)
    for i, t in enumerate(times):
        template = _MARKET_EN[i % len(_MARKET_EN)]
        text = template.format(d=district_text("Rajkot", "en"))
        builder.add(
            event_id="tension_market_dispute",
            text=text,
            language="en",
            published_at=t,
            source_type=rng.choice(["reddit", "rss", "telegram", "youtube"]),
        )
    builder.add(
        event_id="tension_market_dispute",
        text=_MARKET_RESPONSE.format(d=district_text("Rajkot", "en")),
        language="en",
        published_at=START + timedelta(hours=16.5),
        source_type="rss",
        author_handle="rajkot_police_pro",
    )


# --- Planted tension 2: land-boundary dispute between two groups of farmers, Mehsana ---

_LAND_EN = [
    "Dispute over a field boundary between two groups of farmers in {d} "
    "turned heated this afternoon",
    "Shouting match reported in {d} between farmers over the disputed field "
    "boundary, neighbours gathering to watch",
    "Situation tense in {d} over the farmland boundary dispute, some posts "
    "urging people to assemble immediately at the site",
    "Farmers in {d} warn everyone the land dispute could turn violent if "
    "officials don't step in soon",
    "Local leaders in {d} appeal for calm as the field-boundary dispute "
    "between the two farmer groups continues",
]
_LAND_RESPONSE = (
    "{d} revenue department confirms a surveyor has been sent to resettle the "
    "disputed field boundary, asks both farmer groups to stay off the "
    "disputed land until the survey is done"
)


def gen_tension_land_dispute(builder: PostBuilder, rng: random.Random) -> None:
    n = 19
    times = spread_times(START + timedelta(hours=6), 16.0, n, rng)
    for i, t in enumerate(times):
        template = _LAND_EN[i % len(_LAND_EN)]
        text = template.format(d=district_text("Mehsana", "en"))
        builder.add(
            event_id="tension_land_dispute",
            text=text,
            language="en",
            published_at=t,
            source_type=rng.choice(["reddit", "rss", "telegram"]),
        )
    builder.add(
        event_id="tension_land_dispute",
        text=_LAND_RESPONSE.format(d=district_text("Mehsana", "en")),
        language="en",
        published_at=START + timedelta(hours=22.5),
        source_type="rss",
        author_handle="mehsana_revenue_dept",
    )


# --- Spam burst: one author, same claim, 15 times, must not fire signals alone ---

_SPAM_TEXT = (
    "URGENT: share this everywhere, a new water tax is being added to every "
    "electricity bill starting next month, spread the word before it is "
    "deleted"
)


def gen_spam_burst(builder: PostBuilder, rng: random.Random) -> None:
    n = 15
    times = spread_times(START + timedelta(hours=10), 2.0, n, rng)
    source_cycle = ["telegram", "reddit", "rss", "youtube"]
    for i, t in enumerate(times):
        builder.add(
            event_id="spam_burst_claim",
            text=_SPAM_TEXT,
            language="en",
            published_at=t,
            source_type=source_cycle[i % len(source_cycle)],
            author_handle="repeat_poster_1",
        )


# --- Hard positive: one event in English, Hindi and Gujarati ---

_FEST_EN = [
    "Vadodara's annual kite festival opens this weekend with record "
    "participation expected",
    "Thousands gather in Vadodara for the opening day of the kite festival",
    "Vadodara kite festival kicks off, stalls and workshops open to the "
    "public all weekend",
]
_FEST_HI = [
    "वडोदरा का वार्षिक पतंग महोत्सव इस सप्ताहांत शुरू हो रहा है",
    "वडोदरा में पतंग महोत्सव के पहले दिन हजारों लोग इकट्ठा हुए",
]
_FEST_GU = [
    "વડોદરાનો વાર્ષિક પતંગ મહોત્સવ આ સપ્તાહના અંતે શરૂ થઈ રહ્યો છે",
    "વડોદરામાં પતંગ મહોત્સવના પહેલા દિવસે હજારો લોકો એકઠા થયા",
]


def gen_multilingual_fest(builder: PostBuilder, rng: random.Random) -> None:
    n = 10
    times = spread_times(START + timedelta(hours=8), 20.0, n, rng)
    banks = {"en": _FEST_EN, "hi": _FEST_HI, "gu": _FEST_GU}
    langs = ["en", "hi", "gu"]
    for i, t in enumerate(times):
        lang = langs[i % len(langs)]
        text = banks[lang][i % len(banks[lang])]
        builder.add(
            event_id="bg_multilingual_fest",
            text=text,
            language=lang,
            published_at=t,
            source_type=rng.choice(["rss", "reddit", "youtube"]),
        )


# --- Hard positive: short headline-only posts (GDELT/Google News style) ---

_FLYOVER_HEADLINES = [
    "Ahmedabad: new flyover near Ring Road opens to traffic",
    "New Ahmedabad flyover near Ring Road opens",
    "Flyover near Ring Road, Ahmedabad, now open to the public",
    "Ahmedabad inaugurates new Ring Road flyover",
    "Ring Road flyover opens in Ahmedabad after two years of work",
    "Traffic begins flowing on Ahmedabad's new Ring Road flyover",
]


def gen_gdelt_flyover(builder: PostBuilder, rng: random.Random) -> None:
    times = spread_times(START + timedelta(hours=12), 10.0, len(_FLYOVER_HEADLINES), rng)
    for i, t in enumerate(times):
        builder.add(
            event_id="bg_gdelt_flyover",
            text=_FLYOVER_HEADLINES[i],
            language="en",
            published_at=t,
            source_type="gdelt",
            author_handle=None,
        )


# --- Hard negative: two different events, same city, same day ---

_METRO_EN = [
    "Ahmedabad metro's new line extension gets approval from the state "
    "cabinet",
    "State cabinet clears Ahmedabad metro line extension project",
    "Ahmedabad metro extension to add five new stations, officials say",
    "Work on Ahmedabad metro's extended line expected to begin next quarter",
]
_VENDOR_EN = [
    "Ahmedabad civic body begins eviction drive against unauthorised street "
    "vendors near the railway station",
    "Street vendors in Ahmedabad protest eviction drive near railway station",
    "Ahmedabad municipal corporation clears unauthorised stalls near railway "
    "station",
    "Eviction drive against street vendors continues near Ahmedabad railway "
    "station",
]


def gen_same_city_pair(builder: PostBuilder, rng: random.Random) -> None:
    day_start = START + timedelta(hours=26)
    pairs = (
        ("bg_metro_ahmedabad", _METRO_EN),
        ("bg_vendor_eviction_ahmedabad", _VENDOR_EN),
    )
    for event_id, bank in pairs:
        times = spread_times(day_start, 10.0, 8, rng)
        for i, t in enumerate(times):
            builder.add(
                event_id=event_id,
                text=bank[i % len(bank)],
                language="en",
                published_at=t,
                source_type=rng.choice(["rss", "reddit"]),
            )


# --- Hard negative: shared topic word, unrelated events ---


def gen_shared_word_pairs(builder: PostBuilder, rng: random.Random) -> None:
    pairs = [
        (
            "bg_water_pipeline_repair",
            "Rajkot",
            [
                "{d} municipal corporation begins water pipeline repair work "
                "in the old city area, minor supply disruption expected",
                "Water pipeline repair in {d} to cause supply disruption for "
                "two days, civic body says",
                "{d} residents informed of water pipeline maintenance "
                "schedule this week",
            ],
        ),
        (
            "bg_waterlogging_rain",
            "Surat",
            [
                "{d} sees waterlogging in low-lying areas after overnight "
                "rain",
                "Heavy rain causes waterlogging on {d} roads, traffic "
                "affected",
                "{d} civic body deploys pumps to clear waterlogged streets "
                "after rain",
            ],
        ),
        (
            "bg_protest_msp",
            "Banaskantha",
            [
                "Farmers in {d} protest demanding higher minimum support "
                "price for cotton",
                "{d} farmers' protest over MSP enters second day",
                "Farmer groups in {d} to continue MSP protest outside the "
                "district office",
            ],
        ),
        (
            "bg_protest_fare_hike",
            "Vadodara",
            [
                "Auto-rickshaw drivers in {d} protest against the proposed "
                "fare hike rollback",
                "{d} auto drivers hold protest demanding fare revision",
                "Auto drivers' protest in {d} causes minor traffic delays",
            ],
        ),
        (
            "bg_accident_road",
            "Rajkot",
            [
                "Road accident on the {d} highway injures two, traffic "
                "briefly affected",
                "{d} traffic police investigate highway accident involving "
                "two vehicles",
                "Minor road accident reported near {d} bypass, no serious "
                "injuries",
            ],
        ),
        (
            "bg_accident_factory",
            "Bharuch",
            [
                "Factory accident at an industrial unit in {d} injures one "
                "worker, safety review ordered",
                "{d} industrial estate factory accident prompts safety "
                "inspection",
                "Minor factory accident reported in {d}, worker treated and "
                "discharged",
            ],
        ),
    ]
    for event_id, district, bank in pairs:
        n = 8
        times = spread_times(START + timedelta(hours=rng.uniform(0, 48)), 12.0, n, rng)
        for i, t in enumerate(times):
            text = bank[i % len(bank)].format(d=district_text(district, "en"))
            builder.add(
                event_id=event_id,
                text=text,
                language="en",
                published_at=t,
                source_type=rng.choice(["rss", "reddit", "telegram"]),
            )


# --- Hard negative: generic templated headlines, shared phrasing, different topics/districts ---

_GENERIC_TEMPLATES = [
    (
        "bg_generic_library",
        "{d} public library extends its weekend opening hours starting this "
        "month",
    ),
    (
        "bg_generic_busroute",
        "{d} transport department launches a new intercity bus route this "
        "week",
    ),
    (
        "bg_generic_cricket",
        "{d} district cricket association announces the schedule for this "
        "season's tournament",
    ),
    (
        "bg_generic_mango",
        "{d} hosts its annual mango festival this weekend, farmers showcase "
        "local produce",
    ),
    (
        "bg_generic_power",
        "{d} electricity board schedules routine maintenance power cuts "
        "this week",
    ),
]
_GENERIC_DISTRICTS = ["Junagadh", "Navsari", "Porbandar", "Patan", "Morbi"]


def gen_generic_templated(builder: PostBuilder, rng: random.Random) -> None:
    for (event_id, template), district in zip(_GENERIC_TEMPLATES, _GENERIC_DISTRICTS, strict=True):
        n = 6
        times = spread_times(START + timedelta(hours=rng.uniform(0, 60)), 8.0, n, rng)
        for i, t in enumerate(times):
            suffix = SUFFIXES_EN[i % len(SUFFIXES_EN)]
            text = template.format(d=district_text(district, "en")) + suffix
            builder.add(
                event_id=event_id,
                text=text,
                language="en",
                published_at=t,
                source_type=rng.choice(["rss", "reddit"]),
            )


# --- Routine filler background events: many small/medium events, all 4 languages ---

_ROUTINE_TOPICS: list[tuple[str, dict[str, str]]] = [
    ("weather", {
        "en": "{d} recorded heavy rain overnight, local traffic affected",
        "hi": "{d} में रात भर भारी बारिश दर्ज की गई, स्थानीय यातायात प्रभावित",
        "gu": "{d} માં રાત્રે ભારે વરસાદ નોંધાયો, સ્થાનિક ટ્રાફિક પ્રભાવિત",
        "hinglish": "{d} mein raat bhar bhaari baarish hui, local traffic affect hua",
    }),
    ("sports", {
        "en": "{d} college team wins the regional kabaddi championship",
        "hi": "{d} की कॉलेज टीम ने क्षेत्रीय कबड्डी चैंपियनशिप जीती",
        "gu": "{d} ની કોલેજ ટીમે પ્રાદેશિક કબડ્ડી ચેમ્પિયનશિપ જીતી",
        "hinglish": "{d} ki college team ne regional kabaddi championship jeeti",
    }),
    ("school_event", {
        "en": "{d} school hosts annual science exhibition this week",
        "hi": "{d} के स्कूल में इस सप्ताह वार्षिक विज्ञान प्रदर्शनी आयोजित",
        "gu": "{d} ની શાળામાં આ અઠવાડિયે વાર્ષિક વિજ્ઞાન પ્રદર્શન યોજાયું",
        "hinglish": "{d} ke school mein is hafte annual science exhibition hua",
    }),
    ("temple_fair", {
        "en": "{d} temple fair draws large crowds this weekend",
        "hi": "{d} के मंदिर मेले में इस सप्ताहांत भारी भीड़ उमड़ी",
        "gu": "{d} ના મંદિરના મેળામાં આ સપ્તાહાંતે મોટી ભીડ ઉમટી",
        "hinglish": "{d} ke mandir mele mein is weekend bhaari bheed umdi",
    }),
    ("shop_opening", {
        "en": "new cooperative grocery store opens in {d}",
        "hi": "{d} में नई सहकारी किराना दुकान खुली",
        "gu": "{d} માં નવી સહકારી કરિયાણાની દુકાન ખુલી",
        "hinglish": "{d} mein nayi cooperative grocery shop khuli",
    }),
    ("award_ceremony", {
        "en": "{d} civic body honours local teachers at annual award ceremony",
        "hi": "{d} नगर निकाय ने वार्षिक पुरस्कार समारोह में शिक्षकों को सम्मानित किया",
        "gu": "{d} નગરપાલિકાએ વાર્ષિક પુરસ્કાર સમારંભમાં શિક્ષકોનું સન્માન કર્યું",
        "hinglish": "{d} civic body ne annual award ceremony mein teachers ko honour kiya",
    }),
    ("art_exhibition", {
        "en": "local artists showcase work at {d} art exhibition",
        "hi": "{d} कला प्रदर्शनी में स्थानीय कलाकारों ने काम प्रदर्शित किया",
        "gu": "{d} કલા પ્રદર્શનમાં સ્થાનિક કલાકારોએ કામ રજૂ કર્યું",
        "hinglish": "{d} art exhibition mein local artists ne apna kaam dikhaya",
    }),
    ("blood_donation", {
        "en": "{d} hosts blood donation camp, over 200 units collected",
        "hi": "{d} में रक्तदान शिविर आयोजित, 200 से अधिक यूनिट एकत्र",
        "gu": "{d} માં રક્તદાન શિબિર યોજાઈ, 200 થી વધુ યુનિટ એકત્ર",
        "hinglish": "{d} mein blood donation camp hua, 200 se zyada unit collect hui",
    }),
    ("tree_plantation", {
        "en": "{d} civic body plants 500 saplings under greening drive",
        "hi": "{d} नगर निकाय ने हरियाली अभियान के तहत 500 पौधे लगाए",
        "gu": "{d} નગરપાલિકાએ હરિયાળી અભિયાન હેઠળ 500 રોપા વાવ્યા",
        "hinglish": "{d} civic body ne greening drive ke tehet 500 paudhe lagaye",
    }),
    ("road_repair", {
        "en": "{d} public works department begins road resurfacing work",
        "hi": "{d} लोक निर्माण विभाग ने सड़क की मरम्मत का काम शुरू किया",
        "gu": "{d} જાહેર બાંધકામ વિભાગે રોડ રિસરફેસિંગ કામ શરૂ કર્યું",
        "hinglish": "{d} PWD ne road resurfacing ka kaam shuru kiya",
    }),
    ("bus_delay", {
        "en": "{d} city bus service reports delays due to route diversion",
        "hi": "{d} शहर बस सेवा में मार्ग परिवर्तन के कारण देरी",
        "gu": "{d} શહેર બસ સેવામાં રૂટ ડાયવર્ઝનના કારણે વિલંબ",
        "hinglish": "{d} city bus service mein route diversion ki wajah se delay",
    }),
    ("festival_prep", {
        "en": "{d} markets busy with preparations for the upcoming festival "
        "season",
        "hi": "{d} के बाजारों में आगामी त्योहारी सीजन की तैयारी जोरों पर",
        "gu": "{d} ના બજારોમાં આગામી તહેવારોની સીઝન માટે તૈયારીઓ જોરશોરથી",
        "hinglish": "{d} ke bazaaron mein aane wale festival season ki "
        "taiyari chal rahi hai",
    }),
    ("exam_results", {
        "en": "{d} board exam results to be declared next week, students "
        "advised to check official site",
        "hi": "{d} बोर्ड परीक्षा परिणाम अगले सप्ताह घोषित होंगे",
        "gu": "{d} બોર્ડ પરીક્ષાના પરિણામો આવતા અઠવાડિયે જાહેર થશે",
        "hinglish": "{d} board exam results agle hafte declare honge",
    }),
    ("power_outage", {
        "en": "{d} electricity board announces scheduled power outage for "
        "maintenance",
        "hi": "{d} बिजली बोर्ड ने रखरखाव के लिए निर्धारित बिजली कटौती की घोषणा "
        "की",
        "gu": "{d} વીજ બોર્ડે જાળવણી માટે નિર્ધારિત વીજ કાપની જાહેરાત કરી",
        "hinglish": "{d} electricity board ne maintenance ke liye scheduled "
        "power cut ka announcement kiya",
    }),
]

# Sizes from 1 to 30, deliberately very different, cycling across 27 events.
_ROUTINE_SIZES = [
    1, 2, 3, 4, 5, 6, 8, 9, 11, 13, 15, 17, 19, 21, 23, 25, 27, 30, 1, 2, 4, 7, 10, 14, 18, 22, 30,
]


def gen_routine_filler(builder: PostBuilder, rng: random.Random) -> None:
    districts_pool = [
        d
        for d in DISTRICT_NAMES
        if d
        not in {
            "Anand", "Vadodara", "Kheda", "Bharuch", "Surat", "Rajkot", "Jamnagar", "Mehsana",
            "Ahmedabad", "Junagadh", "Navsari", "Porbandar", "Patan", "Morbi",
        }
    ]
    langs = ["en", "hi", "gu", "hinglish"]
    suffix_banks = {
        "en": SUFFIXES_EN,
        "hi": SUFFIXES_HI,
        "gu": SUFFIXES_GU,
        "hinglish": SUFFIXES_HINGLISH,
    }
    for idx, size in enumerate(_ROUTINE_SIZES):
        topic_key, bank = _ROUTINE_TOPICS[idx % len(_ROUTINE_TOPICS)]
        district = districts_pool[idx % len(districts_pool)]
        lang = langs[idx % len(langs)]
        event_id = f"bg_routine_{idx:02d}_{topic_key}_{district.lower().replace(' ', '_')}"
        start_offset = rng.uniform(0, WINDOW_HOURS - 6)
        times = spread_times(START + timedelta(hours=start_offset), 6.0, size, rng)
        for i, t in enumerate(times):
            suffix = suffix_banks[lang][i % len(suffix_banks[lang])]
            text = bank[lang].format(d=district_text(district, lang)) + suffix
            builder.add(
                event_id=event_id,
                text=text,
                language=lang,
                published_at=t,
                source_type=rng.choice(["rss", "reddit", "youtube", "telegram"]),
            )


def main() -> None:
    rng = random.Random(SEED)
    builder = PostBuilder(rng)

    gen_rumour_toll_tax(builder, rng)
    gen_rumour_school_closure(builder, rng)
    gen_tension_market_dispute(builder, rng)
    gen_tension_land_dispute(builder, rng)
    gen_spam_burst(builder, rng)
    gen_multilingual_fest(builder, rng)
    gen_gdelt_flyover(builder, rng)
    gen_same_city_pair(builder, rng)
    gen_shared_word_pairs(builder, rng)
    gen_generic_templated(builder, rng)
    gen_routine_filler(builder, rng)

    rows = builder.rows
    rows.sort(key=lambda r: r["published_at"])
    # Re-number external_id in event-time order so files diff nicely; keep stable.
    for i, row in enumerate(rows, start=1):
        row["external_id"] = f"v2-{i:04d}"

    event_ids = {row["event_id"] for row in rows}
    background_events = {e for e in event_ids if e.startswith("bg_")}
    print(f"total posts: {len(rows)}")
    print(f"distinct events: {len(event_ids)} (background: {len(background_events)})")
    print(f"languages: {sorted({row['language'] for row in rows})}")

    with OUT_PATH.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False))
            handle.write("\n")

    digest = hashlib.sha256(OUT_PATH.read_bytes()).hexdigest()
    print(f"wrote {OUT_PATH}")
    print(f"SHA-256: {digest}")


if __name__ == "__main__":
    main()

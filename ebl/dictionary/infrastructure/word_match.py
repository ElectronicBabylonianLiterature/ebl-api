from typing import Any, Iterable

from ebl.dictionary.domain.word_query import (
    MAIN_WORD_CLASSES,
    NO_ENDING,
    AttestedPeriod,
    WordClass,
    WordQuery,
    WordSource,
)
from ebl.dictionary.domain.word_search_pattern import (
    MONGO_LETTER,
    meaning_pattern,
    regex_options,
    root_pattern,
    word_pattern,
)

WORD_FIELDS = ("lemma", "legacyLemma", "forms.lemma")
MEANING_FIELDS = (
    "guideWord",
    "meaning",
    "amplifiedMeanings.meaning",
    "amplifiedMeanings.entries.meaning",
    "lad.meaning",
    "dal.translation",
)
CDA_ORIGINS = ["CDA", "CDA_ADDENDA"]
IS_PROPER_NOUN = {"namedEntityTags.0": {"$exists": True}}
PERIOD_NAMES = "attestedIn.periods.name"
IS_ONLY_FROM_EBLA = {
    "attestedIn.periods.0.name": AttestedPeriod.EBLA.value,
    "attestedIn.periods.1": {"$exists": False},
}
SOURCES: dict[WordSource, list[dict]] = {
    WordSource.CDA: [{"origin": {"$in": CDA_ORIGINS}}],
    WordSource.LAD: [{"origin": "LAD"}, {"lad.0": {"$exists": True}}],
    WordSource.SAD: [{"origin": "SAD"}],
    WordSource.DAL: [{"origin": "DAL"}, {"dal.0": {"$exists": True}}],
    WordSource.AFO_REGISTER: [{"origin": "AFO_REGISTER"}],
    WordSource.INDEX: [{"references.0": {"$exists": True}}],
    WordSource.ORACC: [{"origin": {"$in": ["ORACC_SAAO", "ORACC_GKAB"]}}],
    WordSource.EBL: [{"origin": "EBL"}],
}


def _match_any(fields: Iterable[str], pattern: str, options: str) -> dict:
    return {
        "$or": [{field: {"$regex": pattern, "$options": options}} for field in fields]
    }


def _match_meaning(meaning: str) -> dict:
    pattern = meaning_pattern(meaning, MONGO_LETTER)
    options = regex_options(meaning)
    sad_text = _match_any(["supplementsAkkadianDictionaries"], pattern, options)
    return {
        "$or": [
            _match_any(MEANING_FIELDS, pattern, options),
            {"$and": [{"origin": {"$nin": CDA_ORIGINS}}, sad_text]},
        ]
    }


def _match_vowels(vowel_classes: Iterable[tuple[str, ...]]) -> dict:
    return {
        "$or": [
            {field: {"$eq": list(vowels)}}
            for vowels in vowel_classes
            for field in (
                "amplifiedMeanings.vowels.value",
                "amplifiedMeanings.entries.vowels.value",
            )
        ]
    }


def _match_nominal_pattern(query: WordQuery) -> list[dict]:
    conditions: list[dict[str, Any]] = []
    if query.pattern:
        conditions.append({"nominalPattern.pattern": query.pattern})
    if query.ending == NO_ENDING:
        conditions.append(
            {
                "nominalPattern.pattern": {"$exists": True},
                "nominalPattern.ending": {"$in": [None, ""]},
            }
        )
    elif query.ending:
        conditions.append({"nominalPattern.ending": query.ending})
    return conditions


def _match_word_classes(query: WordQuery) -> list[dict]:
    selected = query.common_word_classes
    if len(selected) == len(WordClass) - 1:
        return []
    main = [word_class.value for word_class in MAIN_WORD_CLASSES]
    conditions: list[dict[str, Any]] = [
        IS_PROPER_NOUN,
        {"pos": {"$in": sorted(word_class.value for word_class in selected)}},
    ]
    if WordClass.OTHER in selected:
        conditions += [
            {"pos": {"$elemMatch": {"$nin": main}}},
            {"pos.0": {"$exists": False}},
        ]
    return [{"$or": conditions}]


def _match_sources(sources: frozenset[WordSource]) -> list[dict]:
    if len(sources) == len(WordSource):
        return []
    return [
        {
            "$or": [
                condition
                for source in WordSource
                if source in sources
                for condition in SOURCES[source]
            ]
        }
    ]


def _match_periods(periods: frozenset[AttestedPeriod]) -> list[dict]:
    if len(periods | {AttestedPeriod.EBLA}) == len(AttestedPeriod):
        return []
    names = sorted(period.value for period in periods - {AttestedPeriod.NOT_STATED})
    conditions: list[dict[str, Any]] = [
        IS_ONLY_FROM_EBLA,
        {PERIOD_NAMES: {"$in": names}},
    ]
    if AttestedPeriod.NOT_STATED in periods:
        conditions.append({PERIOD_NAMES: {"$exists": False}})
    return [{"$or": conditions}]


def create_word_match(query: WordQuery) -> dict:
    """All words of the query. Proper nouns and words known only from Ebla are
    included whether asked for or not, so that they can be counted."""
    conditions = [
        *_match_sources(query.sources),
        *_match_word_classes(query),
        *_match_nominal_pattern(query),
        *_match_periods(query.periods),
    ]
    if query.word:
        conditions.append(
            _match_any(WORD_FIELDS, word_pattern(query.word), regex_options(query.word))
        )
    if query.meaning:
        conditions.append(_match_meaning(query.meaning))
    if query.root:
        conditions.append(
            _match_any(["roots"], root_pattern(query.root), regex_options(query.root))
        )
    if query.vowel_classes:
        conditions.append(_match_vowels(query.vowel_classes))
    return {"$and": conditions} if conditions else {}

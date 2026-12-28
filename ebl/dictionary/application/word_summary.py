import re
from typing import Any, Optional

from ebl.dictionary.domain.word_query import WordSource

MAX_DEFINITION_LENGTH = 600
ORIGIN_SOURCES = {
    "CDA": WordSource.CDA,
    "CDA_ADDENDA": WordSource.CDA,
    "LAD": WordSource.LAD,
    "SAD": WordSource.SAD,
    "DAL": WordSource.DAL,
    "AFO_REGISTER": WordSource.AFO_REGISTER,
    "ORACC_SAAO": WordSource.ORACC,
    "ORACC_GKAB": WordSource.ORACC,
    "EBL": WordSource.EBL,
}
COPIED_FIELDS = (
    "_id",
    "lemma",
    "homonym",
    "attested",
    "guideWord",
    "pos",
    "namedEntityTags",
    "nominalPattern",
    "attestedIn",
    "isGhostWord",
)


def _sources(word: dict) -> list[str]:
    origin = word.get("origin") or []
    sources = {
        ORIGIN_SOURCES[value]
        for value in ([origin] if isinstance(origin, str) else origin)
        if value in ORIGIN_SOURCES
    }
    if word.get("lad"):
        sources.add(WordSource.LAD)
    if word.get("dal"):
        sources.add(WordSource.DAL)
    if word.get("referenceCount"):
        sources.add(WordSource.INDEX)
    return [source.value for source in WordSource if source in sources]


def _cda_text(word: dict) -> str:
    parts = [word.get("meaning") or ""]
    for stem in word.get("amplifiedMeanings") or []:
        key = f"**{stem['key']}** " if stem["key"] else ""
        parts.append(f"{key}{stem['meaning']}")
        parts += [
            f"**{number}.** {entry['meaning']}"
            for number, entry in enumerate(stem["entries"], 1)
        ]
    return " ".join(part.strip() for part in parts if part.strip())


def _shorten(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= MAX_DEFINITION_LENGTH:
        return text
    return f"{text[:MAX_DEFINITION_LENGTH].rsplit(' ', 1)[0]} …"


def _join(entries: Optional[list[dict]], field: str) -> str:
    return "; ".join(entry[field] for entry in entries or [] if entry.get(field))


def _letters(text: str) -> str:
    return re.sub(r"[\W_]", "", text).casefold()


def _definition(word: dict, sources: list[str]) -> Optional[dict[str, str]]:
    """The first text available, unless it only repeats the guide word."""
    cda = _cda_text(word)
    if WordSource.CDA.value in sources and cda:
        return {"source": WordSource.CDA.value, "text": cda}
    for source, text in (
        (WordSource.SAD, _shorten(word.get("supplementsAkkadianDictionaries") or "")),
        (WordSource.DAL, _join(word.get("dal"), "translation")),
        (WordSource.LAD, _join(word.get("lad"), "meaning")),
        (WordSource.EBL, cda),
    ):
        if text and _letters(text) != _letters(word.get("guideWord") or ""):
            return {"source": source.value, "text": text}
    return None


def summarize_word(word: dict) -> dict[str, Any]:
    """The short record of a word in the list of search results."""
    sources = _sources(word)
    return {
        **{field: word[field] for field in COPIED_FIELDS if field in word},
        "forms": [
            {"lemma": form["lemma"], "attested": form.get("attested", True)}
            for form in word.get("forms") or []
            if isinstance(form, dict)
        ],
        "derivedFrom": word.get("derivedFrom"),
        "derived": word.get("derived") or [],
        "sources": sources,
        "referenceCount": word.get("referenceCount", 0),
        "definition": _definition(word, sources),
    }

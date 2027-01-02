import re
from typing import Mapping, Sequence, Tuple, cast

from ebl.realia.infrastructure.realia_search_pattern import (
    OPTIONAL_SIGNS,
    OPTIONAL_SIGNS_PATTERN,
    RealiaSearchPattern,
)

NAME_PLACE = 0
RELATED_TERM_PLACE = 1
PLACE_COUNT = 2
MATCH_KIND_COUNT = 4
NO_MATCH_RANK = MATCH_KIND_COUNT * PLACE_COUNT

RICHNESS_LIST_FIELDS = (
    "relatedTerms",
    "type",
    "afoRegister",
    "references",
    "wikidataId",
)


def _match_kind_patterns(pattern: str) -> Sequence[str]:
    signs = OPTIONAL_SIGNS_PATTERN
    whole = rf"^{signs}{pattern}{signs}$"
    start = rf"^{signs}{pattern}"
    start_of_word = rf"(?<![\w{OPTIONAL_SIGNS}]){signs}{pattern}"
    return whole, start, start_of_word, pattern


class _FieldMatcher:
    def __init__(self, pattern: RealiaSearchPattern) -> None:
        flags = re.IGNORECASE if "i" in pattern.options else 0
        self._kinds = [
            re.compile(kind_pattern, flags)
            for kind_pattern in _match_kind_patterns(pattern.regex)
        ]

    def rank(self, text: str, place: int) -> int:
        for kind, kind_pattern in enumerate(self._kinds):
            if kind_pattern.search(text):
                return kind * PLACE_COUNT + place
        return NO_MATCH_RANK


class RealiaRelevanceRanker:
    def __init__(self, query: str) -> None:
        self._matcher = _FieldMatcher(RealiaSearchPattern.from_query(query))

    def key(self, document: Mapping[str, object]) -> Tuple[int, int, str, str]:
        identifier = cast(str, document["_id"])
        return (
            self._rank(identifier, document),
            -self._data_richness(document),
            identifier.casefold(),
            identifier,
        )

    def _data_richness(self, document: Mapping[str, object]) -> int:
        total = 0
        for field in RICHNESS_LIST_FIELDS:
            value = document.get(field)
            if isinstance(value, list):
                total += len(value)
        if document.get("reallexikon"):
            total += 1
        return total

    def _rank(self, identifier: str, document: Mapping[str, object]) -> int:
        raw_related_terms = document.get("relatedTerms", [])
        related_terms = (
            cast(Sequence[str], raw_related_terms)
            if isinstance(raw_related_terms, list)
            else []
        )
        return min(
            [
                self._matcher.rank(identifier, NAME_PLACE),
                *(
                    self._matcher.rank(term, RELATED_TERM_PLACE)
                    for term in related_terms
                ),
            ]
        )

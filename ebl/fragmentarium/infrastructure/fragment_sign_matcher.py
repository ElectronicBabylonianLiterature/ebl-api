from typing import Sequence

from ebl.common.query.sign_positions import (
    array_or_empty,
    is_text_line_type,
    mandatory_signs,
    matching_starts,
    sign_stream,
)
from ebl.common.query.util import flatten_field
from ebl.fragmentarium.infrastructure.canonical_signs import (
    candidate_code,
    indexable,
    indexed_rows,
)
from ebl.transliteration.domain.transliteration_query import LinePattern, as_pattern


def fragment_line_types() -> dict:
    # A dotted projection skips entries without a type and shifts preview indices.
    return {
        "$map": {
            "input": array_or_empty("$text.lines"),
            "as": "line",
            "in": "$$line.type",
        }
    }


def line_lemmas() -> dict:
    return {
        "$map": {
            "input": array_or_empty("$text.lines"),
            "in": {"$ifNull": ["$$this.content.uniqueLemma", []]},
        }
    }


def source_revision(with_lemmas: bool) -> dict:
    # Detect a new sign stream or shifted source positions between selection
    # and preview hydration, including unversioned imports. Visibility is
    # always enforced separately by a fresh scope predicate.
    return {
        "layout": {
            "$toHashedIndexKey": {"signs": "$signs", "types": fragment_line_types()}
        },
        **({"lemmas": {"$toHashedIndexKey": line_lemmas()}} if with_lemmas else {}),
    }


class SignMatcher:
    def __init__(
        self,
        pattern: Sequence[LinePattern | str],
        *,
        indexed: bool = False,
    ):
        self.pattern = [as_pattern(line) for line in pattern]
        self._indexed = indexed

    def _prefilter_signs(self) -> list[dict]:
        # A substring only narrows candidates. No match position comes from it.
        terms = mandatory_signs(self.pattern)
        if self._indexed or not terms:
            return []
        anchor = max(terms, key=len)
        return [
            {
                "$match": {
                    "$expr": {
                        "$gte": [
                            {
                                "$indexOfBytes": [
                                    sign_stream("$signs"),
                                    {"$literal": anchor},
                                ]
                            },
                            0,
                        ]
                    }
                }
            }
        ]

    def _starts(self) -> dict:
        code = candidate_code(self.pattern)
        if self._indexed and code:
            return indexed_rows(code)
        if self._indexed and self.pattern:
            # First-line postings can narrow window starts, but the complete
            # program must still verify order, gaps and every following line.
            for term in mandatory_signs(self.pattern[:1]):
                if indexable(term):
                    return matching_starts(
                        self.pattern, "$signs", candidate_rows=indexed_rows(term)
                    )
        return matching_starts(self.pattern, "$signs")

    def _source_lines(self) -> dict:
        # Stored postings count sign lines. Read structural positions from this
        # document revision, even if a marker moved without changing the signs.
        indices = {
            "$filter": {
                "input": {"$range": [0, {"$size": "$lineTypes"}]},
                "as": "n",
                "cond": is_text_line_type({"$arrayElemAt": ["$lineTypes", "$$n"]}),
            }
        }
        width = len(self.pattern)
        if width == 1:
            # Map hits directly. Repeatedly concatenating one-element
            # slices would copy the entire prefix for every matching line.
            mapped = {
                "$filter": {
                    "input": "$starts",
                    "as": "n",
                    "cond": {"$lt": ["$$n", {"$size": "$$indices"}]},
                }
            }
            return {
                "$let": {
                    "vars": {"indices": indices},
                    "in": {
                        "$map": {
                            "input": mapped,
                            "as": "n",
                            "in": {"$arrayElemAt": ["$$indices", "$$n"]},
                        }
                    },
                }
            }
        rows = {
            "$map": {
                "input": "$starts",
                "as": "start",
                "in": {"$slice": ["$$indices", "$$start", width]},
            }
        }
        return {"$let": {"vars": {"indices": indices}, "in": flatten_field(rows)}}

    def build_pipeline(
        self, count_matches_per_item=True, *, include_lemmas=False
    ) -> list[dict]:
        return [
            *self._prefilter_signs(),
            {
                "$project": {
                    "museumNumber": True,
                    "_sortKey": True,
                    "_scriptSortKey": "$script.sortKey",
                    "lineTypes": fragment_line_types(),
                    "starts": self._starts(),
                    **({"lemmas": line_lemmas()} if include_lemmas else {}),
                }
            },
            {"$match": {"starts.0": {"$exists": True}}},
            {
                "$project": {
                    "museumNumber": True,
                    "_sortKey": True,
                    "_scriptSortKey": True,
                    "matchingLines": self._source_lines(),
                    **({"lemmas": True} if include_lemmas else {}),
                    **(
                        {"matchCount": {"$size": "$starts"}}
                        if count_matches_per_item
                        else {}
                    ),
                }
            },
            {"$match": {"matchingLines.0": {"$exists": True}}},
        ]

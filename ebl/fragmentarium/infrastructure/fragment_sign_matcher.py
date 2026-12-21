from typing import Sequence

from ebl.common.query.source_lines import (
    array_or_empty,
    complete_starts,
    is_text_line_type,
)
from ebl.common.query.sign_positions import (
    expanded_rows,
    mandatory_signs,
    matching_starts,
    sign_stream,
)
from ebl.fragmentarium.infrastructure.canonical_signs import (
    candidate_code,
    indexable,
    indexed_rows,
)
from ebl.transliteration.domain.transliteration_query import LinePattern, as_pattern


def fragment_line_types() -> dict:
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


def source_revision(query: dict) -> dict:
    """Track sort keys and only the fields that can invalidate this search."""
    fields = {
        "number": {
            "number": "$museumNumber",
            "accession": "$accession",
            "excavation": "$archaeology.excavationNumber",
            "cdli": "$externalNumbers.cdliNumber",
        },
        "scriptPeriod": "$script.period",
        "scriptPeriodModifier": "$script.periodModifier",
        "genre": "$genres.category",
        "museum": "$museum",
        "project": "$projects",
        "site": "$archaeology.site",
        "bibId": "$references",
        "dossier": "$dossiers.dossierId",
        "findspotId": "$archaeology.findspotId",
        "findspotIds": "$archaeology.findspotId",
        "transliteration": {"signs": "$signs", "types": fragment_line_types()},
        "lemmas": {"values": line_lemmas(), "types": fragment_line_types()},
    }
    return {
        "order": {
            "$toHashedIndexKey": {"script": "$script.sortKey", "number": "$_sortKey"}
        },
        **{
            key: {"$toHashedIndexKey": {"value": value}}
            for key, value in fields.items()
            if key in query
        },
    }


class SignMatcher:
    def __init__(
        self,
        pattern: Sequence[LinePattern] | Sequence[str],
        *,
        indexed: bool = False,
    ) -> None:
        self.pattern = [as_pattern(line) for line in pattern]
        self._indexed = indexed

    def _prefilter_signs(self) -> list[dict]:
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
            for term in mandatory_signs(self.pattern[:1]):
                if indexable(term):
                    return matching_starts(
                        self.pattern, "$signs", candidate_rows=indexed_rows(term)
                    )
        return matching_starts(self.pattern, "$signs")

    @staticmethod
    def _source_indices() -> dict:
        return {
            "$filter": {
                "input": {"$range": [0, {"$size": "$lineTypes"}]},
                "as": "n",
                "cond": is_text_line_type({"$arrayElemAt": ["$lineTypes", "$$n"]}),
            }
        }

    def _source_lines(self) -> dict:
        return {
            "$map": {
                "input": expanded_rows("$starts", len(self.pattern)),
                "as": "ordinal",
                "in": {"$arrayElemAt": ["$indices", "$$ordinal"]},
            }
        }

    def build_pipeline(
        self, count_matches_per_item: bool = True, *, include_lemmas: bool = False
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
            {"$set": {"indices": self._source_indices()}},
            {
                "$set": {
                    "starts": complete_starts(
                        "$starts", len(self.pattern), {"$size": "$indices"}
                    )
                }
            },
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

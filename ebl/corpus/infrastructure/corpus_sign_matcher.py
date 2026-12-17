from typing import List, Dict
from ebl.common.query.util import flatten_field
from ebl.common.query.sign_positions import (
    array_or_empty,
    is_text_line_type,
    matching_starts,
)
from ebl.transliteration.domain.transliteration_query import LinePattern


def manuscript_streams() -> Dict:
    # Pair before filtering so missing IDs and malformed streams never
    # shift the sign stream of a following manuscript.
    ids = {"$map": {"input": array_or_empty("$manuscripts"), "as": "m", "in": "$$m.id"}}
    pairs = {"$zip": {"inputs": [ids, array_or_empty("$signs")]}}
    return {
        "$filter": {
            "input": pairs,
            "as": "pair",
            "cond": {
                "$and": [
                    {"$in": [{"$type": {"$first": "$$pair"}}, ["int", "long"]]},
                    {"$eq": [{"$type": {"$last": "$$pair"}}, "string"]},
                ]
            },
        },
    }


class CorpusSignMatcher:
    def __init__(self, pattern: List[LinePattern]):
        self.pattern = pattern
        self._pattern_length = len(self.pattern)
        self._is_multiline = self._pattern_length > 1

    def _merge_manuscripts_and_signs(self) -> List[Dict]:
        return [
            {
                "$project": {
                    "manuscriptsWithSigns": manuscript_streams(),
                    "textId": True,
                    "stage": True,
                    "name": True,
                    "lines.variants.manuscripts.manuscriptId": True,
                    "lines.variants.manuscripts.line.type": True,
                }
            },
            {
                "$project": {
                    "manuscriptWithSigns": {
                        "$map": {
                            "input": "$manuscriptsWithSigns",
                            "as": "m",
                            "in": {
                                "manuscriptId": {"$first": "$$m"},
                                "signs": {"$last": "$$m"},
                            },
                        }
                    },
                    "textId": True,
                    "stage": True,
                    "name": True,
                    # Preserve the ordinal of sparse lines and variants.
                    "lines": {
                        "$map": {
                            "input": array_or_empty("$lines"),
                            "as": "line",
                            "in": {
                                "$map": {
                                    "input": array_or_empty("$$line.variants"),
                                    "in": array_or_empty("$$this.manuscripts"),
                                }
                            },
                        }
                    },
                }
            },
            {
                "$unwind": {
                    "path": "$manuscriptWithSigns",
                }
            },
            {
                "$project": {
                    "textId": True,
                    "stage": True,
                    "name": True,
                    "manuscriptId": "$manuscriptWithSigns.manuscriptId",
                    "signs": "$manuscriptWithSigns.signs",
                    "lines": True,
                }
            },
        ]

    def _expand_line_ranges(self) -> Dict:
        return {
            "$range": [
                "$signLineIndex",
                {"$add": ["$signLineIndex", self._pattern_length]},
            ]
        }

    def _merge_manuscripts_to_include(self) -> List[Dict]:
        return [
            {
                "$group": {
                    "_id": {
                        "textId": "$textId",
                        "stage": "$stage",
                        "name": "$name",
                        "manuscriptId": "$manuscriptId",
                    },
                    "textLinesToInclude": {
                        "$push": (
                            self._expand_line_ranges()
                            if self._is_multiline
                            else "$signLineIndex"
                        )
                    },
                    "lines": {"$first": "$lines"},
                }
            },
        ]

    def _flatten_variants(self) -> List[Dict]:
        return [
            {"$unwind": {"path": "$lines", "includeArrayIndex": "lineIndex"}},
            {"$unwind": {"path": "$lines", "includeArrayIndex": "variantIndex"}},
        ]

    def _filter_textlines(self) -> List[Dict]:
        return [
            {
                "$addFields": {
                    "lines": {
                        "$filter": {
                            "input": "$lines",
                            "as": "line",
                            "cond": {
                                "$and": [
                                    {
                                        "$eq": [
                                            "$$line.manuscriptId",
                                            "$_id.manuscriptId",
                                        ]
                                    },
                                    {
                                        "$in": [
                                            {"$type": "$$line.manuscriptId"},
                                            ["int", "long"],
                                        ]
                                    },
                                    is_text_line_type("$$line.line.type"),
                                ]
                            },
                        }
                    }
                }
            },
            {"$match": {"lines": {"$exists": True, "$not": {"$size": 0}}}},
            {"$unwind": "$lines"},
        ]

    def _filter_line_variants_to_include(self) -> List[Dict]:
        # Keep whole windows only. A window that extends into a colophon
        # or unplaced suffix has no complete literary line/variant mapping.
        complete = {
            "$filter": {
                "input": "$textLinesToInclude",
                "as": "i",
                "cond": {
                    "$lt": [
                        {"$last": "$$i"} if self._is_multiline else "$$i",
                        "$_maxLength",
                    ]
                },
            }
        }
        return [
            {
                "$project": {
                    "lineVariantsToInclude": {
                        "$map": {
                            "input": flatten_field(complete)
                            if self._is_multiline
                            else complete,
                            "as": "t",
                            "in": [
                                {"$arrayElemAt": ["$lineIndex", "$$t"]},
                                {"$arrayElemAt": ["$variantIndex", "$$t"]},
                            ],
                        }
                    }
                }
            },
            {"$unwind": "$lineVariantsToInclude"},
            {
                "$project": {
                    "lines": {"$first": "$lineVariantsToInclude"},
                    "variants": {"$last": "$lineVariantsToInclude"},
                }
            },
        ]

    def _deduplicate_matches(self) -> List[Dict]:
        return [
            {
                "$group": {
                    "_id": {
                        "textId": "$_id.textId",
                        "stage": "$_id.stage",
                        "name": "$_id.name",
                        "lines": "$lines",
                        "variants": "$variants",
                    }
                }
            },
            {"$replaceRoot": {"newRoot": "$_id"}},
            {"$sort": {"lines": 1, "variants": 1}},
        ]

    def _regroup_chapters(self, count_matches_per_item: bool) -> List[Dict]:
        return [
            {
                "$group": {
                    "_id": "$_id",
                    "_maxLength": {"$sum": 1},
                    "textLinesToInclude": {"$first": "$textLinesToInclude"},
                    "lineIndex": {"$push": "$lineIndex"},
                    "variantIndex": {"$push": "$variantIndex"},
                }
            },
            *self._filter_line_variants_to_include(),
            *self._deduplicate_matches(),
            {
                "$group": {
                    "_id": {
                        "textId": "$textId",
                        "stage": "$stage",
                        "name": "$name",
                    },
                    "lines": {"$push": "$lines"},
                    "variants": {"$push": "$variants"},
                    **({"matchCount": {"$sum": 1}} if count_matches_per_item else {}),
                }
            },
            {
                "$project": {
                    "_id": False,
                    "stage": "$_id.stage",
                    "name": "$_id.name",
                    "textId": "$_id.textId",
                    "lines": True,
                    "variants": True,
                    **({"matchCount": True} if count_matches_per_item else {}),
                }
            },
        ]

    def build_pipeline(self, count_matches_per_item=True) -> List[Dict]:
        return [
            *self._merge_manuscripts_and_signs(),
            {"$set": {"signLineIndex": matching_starts(self.pattern, "$signs")}},
            {"$unwind": "$signLineIndex"},
            *self._merge_manuscripts_to_include(),
            *self._flatten_variants(),
            *self._filter_textlines(),
            *self._regroup_chapters(count_matches_per_item),
        ]

from typing import Any

from pymongo.database import Database

from ebl.dictionary.application.word_summary import summarize_word
from ebl.dictionary.domain.word_query import AttestedPeriod, WordQuery
from ebl.dictionary.infrastructure.word_match import create_word_match
from ebl.dictionary.infrastructure.word_order import sort_words
from ebl.mongo_collection import MongoCollection

REFERENCE_COUNT = {"$size": {"$ifNull": ["$references", []]}}
ORDER_FIELDS = {
    "lemma": 1,
    "guideWord": 1,
    "forms": {
        "$map": {
            "input": {
                "$filter": {
                    "input": {"$ifNull": ["$forms", []]},
                    "cond": {"$isArray": "$$this.lemma"},
                }
            },
            "in": {"lemma": "$$this.lemma"},
        }
    },
    "referenceCount": REFERENCE_COUNT,
    "isProperNoun": {"$gt": [{"$size": {"$ifNull": ["$namedEntityTags", []]}}, 0]},
    "isOnlyFromEbla": {
        "$eq": ["$attestedIn.periods.name", [AttestedPeriod.EBLA.value]]
    },
}


def _count_values(field: str) -> list[dict]:
    return [
        {"$match": {field: {"$nin": [None, ""]}}},
        {"$group": {"_id": f"${field}", "count": {"$sum": 1}}},
        {"$sort": {"count": -1, "_id": 1}},
        {"$project": {"_id": 0, "value": "$_id", "count": 1}},
    ]


def _select(
    entries: list[dict], flag: str, is_included: bool
) -> tuple[list[dict], int]:
    """The entries to show, and how many of them have the flag."""
    count = sum(entry[flag] for entry in entries)
    if is_included:
        return entries, count
    return [entry for entry in entries if not entry[flag]], count


class MongoWordSearchRepository:
    def __init__(self, database: Database, collection: str = "words") -> None:
        self._collection = MongoCollection(database, collection)

    def _summaries(self, ids: list[str]) -> list[dict]:
        words = {
            word["_id"]: summarize_word(word)
            for word in self._collection.aggregate(
                [
                    {"$match": {"_id": {"$in": ids}}},
                    {"$set": {"referenceCount": REFERENCE_COUNT}},
                    {"$unset": ["references", "akkadischeGlossareUndIndices"]},
                ]
            )
        }
        return [words[id_] for id_ in ids if id_ in words]

    def search(self, query: WordQuery) -> dict[str, Any]:
        entries = list(
            self._collection.aggregate(
                [
                    {"$match": create_word_match(query)},
                    {"$project": ORDER_FIELDS},
                ]
            )
        )
        entries, proper_nouns = _select(
            entries, "isProperNoun", query.includes_proper_nouns
        )
        entries, only_from_ebla = _select(
            entries, "isOnlyFromEbla", query.includes_ebla
        )
        end = query.offset + query.limit
        page = sort_words(entries, query)[query.offset : end]
        return {
            "items": self._summaries([entry["_id"] for entry in page]),
            "total": len(entries),
            "properNouns": proper_nouns,
            "onlyFromEbla": only_from_ebla,
        }

    def nominal_patterns(self) -> dict[str, list[dict]]:
        return {
            name: list(self._collection.aggregate(_count_values(field)))
            for name, field in (
                ("patterns", "nominalPattern.pattern"),
                ("endings", "nominalPattern.ending"),
            )
        }

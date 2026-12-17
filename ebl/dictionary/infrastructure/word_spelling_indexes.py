"""Explicit, non-unique dictionary spelling index rollout."""

import argparse
import os

from pymongo.database import Database
from pymongo import MongoClient

SPELLING_COLLATION = {
    "locale": "en",
    "caseLevel": False,
    "caseFirst": "off",
    "strength": 3,
    "numericOrdering": False,
    "alternate": "non-ignorable",
    "maxVariable": "punct",
    "normalization": True,
    "backwards": False,
}
SPELLING_INDEXES = {
    "word_homonym_lemma_spelling": "lemma",
    "word_homonym_legacy_spelling": "legacyLemma",
}


def _joined_lemma() -> dict:
    joined = {
        "$reduce": {
            "input": "$$parts",
            "initialValue": None,
            "in": {
                "$cond": [
                    {"$eq": ["$$value", None]},
                    "$$this",
                    {"$concat": ["$$value", " ", "$$this"]},
                ]
            },
        }
    }
    strings = {
        "$allElementsTrue": [
            {
                "$map": {
                    "input": "$$parts",
                    "in": {"$eq": [{"$type": "$$this"}, "string"]},
                }
            }
        ]
    }
    return {
        "$let": {
            "vars": {"parts": {"$cond": [{"$isArray": "$lemma"}, "$lemma", []]}},
            "in": {"$cond": [strings, joined, None]},
        }
    }


def _current_spelling_query(spelling: str) -> dict:
    if " " not in spelling:
        return {"lemma": [spelling]}
    first_parts = [
        spelling[:offset] for offset, char in enumerate(spelling) if char == " "
    ]
    return {
        "lemma": {"$in": [*first_parts, spelling]},
        "$expr": {"$eq": [_joined_lemma(), {"$literal": spelling}]},
    }


def spelling_query(spelling: str, homonym: str) -> dict:
    return {
        "homonym": homonym,
        "$or": [
            _current_spelling_query(spelling),
            {"legacyLemma": spelling},
        ],
    }


def create_spelling_indexes(database: Database) -> list[str]:
    words = database["words"]
    existing = words.index_information()
    names: list[str] = []
    for name, field in SPELLING_INDEXES.items():
        keys = [("homonym", 1), (field, 1)]
        compatible = next(
            (
                index_name
                for index_name, options in existing.items()
                if options["key"] == keys
                and all(
                    options.get("collation", {}).get(key) == value
                    for key, value in SPELLING_COLLATION.items()
                )
                and not any(
                    options.get(option)
                    for option in ("hidden", "sparse", "partialFilterExpression")
                )
            ),
            None,
        )
        if compatible is None:
            compatible = words.create_index(
                keys, name=name, collation=SPELLING_COLLATION
            )
        names.append(compatible)
    return names


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Create missing spelling indexes in the explicitly configured database.",
    )
    args = parser.parse_args()
    client: MongoClient[dict]
    with MongoClient(os.environ["MONGODB_URI"]) as client:
        database: Database[dict] = client[os.environ["MONGODB_DB"]]
        print("Existing dictionary indexes:", database.words.index_information())
        if args.apply:
            print("Spelling indexes:", create_spelling_indexes(database))


if __name__ == "__main__":
    main()

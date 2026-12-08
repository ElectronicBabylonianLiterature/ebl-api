"""Explicit, non-unique dictionary spelling index rollout."""

import argparse
import os

from pymongo.database import Database
from pymongo import MongoClient

SPELLING_COLLATION = {"locale": "en", "strength": 3, "normalization": True}
SPELLING_INDEXES = {
    "word_homonym_lemma_spelling": "lemma",
    "word_homonym_legacy_spelling": "legacyLemma",
}


def spelling_query(spelling: str, homonym: str) -> dict:
    return {
        "homonym": homonym,
        "$or": [
            {"lemma": [spelling]},
            {"lemma": spelling.split(" ")},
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
    with MongoClient(os.environ["MONGODB_URI"]) as client:
        database = client[os.environ["MONGODB_DB"]]
        print("Existing dictionary indexes:", database.words.index_information())
        if args.apply:
            print("Spelling indexes:", create_spelling_indexes(database))


if __name__ == "__main__":
    main()

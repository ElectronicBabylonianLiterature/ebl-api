"""Inspect, backfill, and reconcile the versioned Library sign candidate index."""

import argparse
from collections import Counter
from contextlib import nullcontext
import os
from typing import Iterator, Optional

from bson import json_util
from pymongo import MongoClient, ReadPreference, UpdateOne
from pymongo.client_session import ClientSession
from pymongo.collection import Collection
from pymongo.collation import Collation
from pymongo.read_concern import ReadConcern

from ebl.fragmentarium.infrastructure.canonical_signs import (
    CODES,
    FIELD,
    INDEX,
    QUERY_COLLATION,
    REVISION,
    VERSION,
    canonical_fields,
    has_index,
    has_write_guard,
    write_validator,
)
from ebl.transliteration.infrastructure.collections import FRAGMENTS_COLLECTION
from ebl.mongo_transaction import supports_transactions

SIMPLE = Collation("simple")


def original_value(document: dict, key: str) -> dict:
    if key not in document:
        return {"$eq": [{"$type": "$" + key}, "missing"]}
    return {"$eq": ["$" + key, {"$literal": document[key]}]}


def publication(document: dict, derived: dict) -> UpdateOne:
    return UpdateOne(
        {
            "_id": document["_id"],
            "$expr": {
                "$and": [
                    original_value(document, key) for key in ("signs", REVISION, FIELD)
                ]
            },
        },
        {"$set": derived},
        collation=SIMPLE,
    )


def backfill(
    collection: Collection,
    *,
    apply: bool = False,
    batch_size: int = 100,
    after: object = None,
    limit: int = 0,
    session: Optional[ClientSession] = None,
) -> Iterator[dict]:
    if collection.read_preference != ReadPreference.PRIMARY:
        raise ValueError("Canonical maintenance requires primary reads.")
    if not 1 <= batch_size <= 1000 or limit < 0:
        raise ValueError("Choose a batch size of 1–1000 and a nonnegative limit.")
    predicate = (
        {} if after is None else {"$expr": {"$gt": ["$_id", {"$literal": after}]}}
    )
    version = "$" + FIELD + ".version"
    projection = {
        "signs": 1,
        REVISION: 1,
        FIELD: 1,
        "sourceType": {"$type": "$signs"},
        "newerVersion": {"$and": [{"$isNumber": version}, {"$gt": [version, VERSION]}]},
    }
    cursor = (
        collection.find(predicate, projection, session=session)
        .collation(SIMPLE)
        .sort("_id", 1)
        .batch_size(batch_size)
        .limit(limit)
    )
    counts: Counter = Counter(scanned=0)
    pending: list[UpdateOne] = []
    last = after

    def flush() -> dict:
        if pending:
            result = collection.bulk_write(pending, ordered=False)
            counts["published"] += result.matched_count
            counts["conflicts"] += len(pending) - result.matched_count
            pending.clear()
        return {**counts, "after": last}

    with cursor:
        for record in cursor:
            last = record["_id"]
            counts["scanned"] += 1
            previous_candidates = record.get(FIELD)
            signs = record.get("signs")
            if record["sourceType"] not in ("missing", "null", "string"):
                counts["malformed"] += 1
            elif record["newerVersion"]:
                counts["incompatible"] += 1
            else:
                derived = canonical_fields(signs)
                if (
                    previous_candidates == derived[FIELD]
                    and isinstance(previous_candidates["version"], int)
                    and not isinstance(previous_candidates["version"], bool)
                    and record.get(REVISION) == derived[REVISION]
                ):
                    counts["current"] += 1
                else:
                    counts["needsBackfill"] += 1
                    if apply:
                        pending.append(publication(record, derived))
            if counts["scanned"] % batch_size == 0:
                yield flush()
    if not counts["scanned"] or counts["scanned"] % batch_size:
        yield flush()


def set_guard(collection: Collection, ready: bool) -> None:
    if collection.read_preference != ReadPreference.PRIMARY:
        raise ValueError("Canonical maintenance requires primary reads.")
    options = collection.options()
    if options.get("collation", {}).get("locale", "simple") != "simple":
        raise ValueError("The fragments collection must use simple default collation.")
    existing = options.get("validator")
    if existing and existing not in (write_validator(False), write_validator(True)):
        raise ValueError("Refusing to replace an unrelated collection validator.")
    if ready and not (
        has_write_guard(options, True) or has_write_guard(options, False)
    ):
        raise ValueError("Prepare the write guard before reconciliation.")
    client = collection.database.client
    replicated = supports_transactions(client)
    with (
        client.start_session(causal_consistency=True) if replicated else nullcontext()
    ) as session:

        def install(published: bool) -> None:
            collection.database.command(
                "collMod",
                collection.name,
                validator=write_validator(published),
                validationAction="error",
                validationLevel="strict",
                writeConcern={"w": "majority"},
                session=session,
            )

        install(False)
        if ready:
            if not has_index(collection):
                raise ValueError("The compatible canonical index is unavailable.")
            source = (
                collection.with_options(read_concern=ReadConcern("majority"))
                if replicated
                else collection
            )
            for progress in backfill(source, session=session):
                if progress["scanned"] != progress.get("current", 0):
                    raise ValueError(
                        "Incomplete coverage; rerun the backfill and reconcile."
                    )
            install(True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=("inspect", "backfill", "create-index", "prepare", "reconcile"),
    )
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument(
        "--after", type=json_util.loads, help="Last completed _id as extended JSON"
    )
    parser.add_argument("--limit", type=int, default=0)
    arguments = parser.parse_args()
    client: MongoClient
    with MongoClient(os.environ["MONGODB_URI"]) as client:
        collection: Collection = client[os.environ["MONGODB_DB"]][FRAGMENTS_COLLECTION]
        if arguments.action in ("inspect", "backfill"):
            for progress in backfill(
                collection,
                apply=arguments.action == "backfill",
                batch_size=arguments.batch_size,
                after=arguments.after,
                limit=arguments.limit,
            ):
                print(json_util.dumps(progress), flush=True)
        elif arguments.action == "create-index":
            print(collection.create_index(CODES, name=INDEX, collation=QUERY_COLLATION))
        else:
            set_guard(collection, ready=arguments.action == "reconcile")


if __name__ == "__main__":
    main()

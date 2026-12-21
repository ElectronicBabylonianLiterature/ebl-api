"""Inspect or repair stored search streams after an offline sign-list import."""

import argparse
from collections import Counter
import hashlib
import os
from typing import Iterator, NamedTuple

from bson import BSON, ObjectId, json_util
from marshmallow import ValidationError
from pymongo import MongoClient, ReadPreference, UpdateOne
from pymongo.collection import Collection
from pymongo.database import Database
from pymongo.write_concern import WriteConcern

from ebl.corpus.infrastructure.mongo_text_repository_base import REVISION_FIELD
from ebl.errors import DataError
from ebl.io.fragments.canonical_index import SIMPLE, original_value
from ebl.io.sign_stream_builder import StreamBuilder, StreamSource
from ebl.signs.infrastructure.mongo_sign_repository import COLLECTION
from ebl.transliteration.domain.atf_parsers.lark_parser_errors import LINE_PARSE_ERRORS
from ebl.transliteration.infrastructure.collections import (
    CHAPTERS_COLLECTION,
    FRAGMENTS_COLLECTION,
)

TARGETS = (FRAGMENTS_COLLECTION, CHAPTERS_COLLECTION)


STREAM_ERRORS: tuple[type[Exception], ...] = (
    ValidationError,
    DataError,
    KeyError,
    TypeError,
    ValueError,
    *LINE_PARSE_ERRORS,
)


def sign_list_digest(database: Database) -> str:
    """Fingerprint the fields used for canonical sign resolution."""
    digest = hashlib.sha256()
    fields = {"_id": 1, "values": 1, "lists": 1, "unicode": 1}
    found = False
    with (
        database[COLLECTION].find({}, fields, collation=SIMPLE).sort("_id", 1) as cursor
    ):
        for record in cursor:
            found = True
            digest.update(BSON.encode(record))
    if not found:
        raise ValueError("Refusing to derive search streams from an empty sign list.")
    return digest.hexdigest()


def _change(document: dict, derived: dict, source_fields: tuple[str, ...]) -> UpdateOne:
    expected = [original_value(document, key) for key in source_fields]
    return UpdateOne(
        {"_id": document["_id"], "$expr": {"$and": expected}},
        {"$set": derived},
        collation=SIMPLE,
    )


class StreamInspection(NamedTuple):
    report: dict
    derived: dict | None = None


def _inspect(document: dict, stream: StreamSource, counts: Counter) -> StreamInspection:
    counts["scanned"] += 1
    try:
        derived = stream.derive(document)
    except STREAM_ERRORS as error:
        counts["blocked"] += 1
        return StreamInspection(
            {"id": document["_id"], "blockedBy": type(error).__name__}
        )
    if BSON.encode(derived) == BSON.encode({key: document.get(key) for key in derived}):
        counts["current"] += 1
        return StreamInspection({})
    counts["stale"] += 1
    return StreamInspection({"id": document["_id"], "status": "stale"}, derived)


def _flush(
    database: Database,
    source: Collection,
    digest: str,
    pending: list[UpdateOne],
    counts: Counter,
) -> None:
    if sign_list_digest(database) != digest:
        raise ValueError(
            "Sign list changed during maintenance. Inspect again before serving."
        )
    if pending:
        result = source.bulk_write(pending, ordered=True)
        if result.matched_count != len(pending):
            raise ValueError(
                "Source changed during repair. Inspect again before serving."
            )
        counts["published"] += result.matched_count
        pending.clear()


def _reviewed_digest(
    database: Database, target: str, repair: str | None, batch_size: int
) -> str:
    if target not in TARGETS or not 1 <= batch_size <= 1000:
        raise ValueError("Choose fragments or chapters and a batch size of 1–1000.")
    if database.read_preference != ReadPreference.PRIMARY:
        raise ValueError("Sign maintenance requires primary reads.")
    digest = sign_list_digest(database)
    if repair is not None and repair != digest:
        raise ValueError("The reviewed sign-list digest does not match the database.")
    return digest


def maintain(
    database: Database,
    target: str,
    *,
    repair: str | None = None,
    batch_size: int = 100,
) -> Iterator[dict]:
    """Require drained writers. Stop on sign-list drift or a source conflict."""
    digest = _reviewed_digest(database, target, repair, batch_size)
    yield {"target": target, "signList": digest, "repair": repair is not None}

    stream = StreamBuilder(database).source(target)
    source = database[target].with_options(write_concern=WriteConcern("majority"))
    counts: Counter = Counter(scanned=0)
    pending: list[UpdateOne] = []

    with (
        source.find({}, stream.projection, collation=SIMPLE)
        .sort("_id", 1)
        .batch_size(batch_size) as cursor
    ):
        for document in cursor:
            report, derived = _inspect(document, stream, counts)
            if report:
                yield report
            if repair is not None and derived is not None:
                if target == CHAPTERS_COLLECTION:
                    derived[REVISION_FIELD] = str(ObjectId())
                pending.append(_change(document, derived, stream.fields))
                if len(pending) >= batch_size:
                    _flush(database, source, digest, pending, counts)
    _flush(database, source, digest, pending, counts)
    if repair is not None and counts["published"]:
        if sign_list_digest(database) != digest:
            raise ValueError(
                "Sign list changed during repair. Inspect again before serving."
            )
    yield dict(counts)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=TARGETS)
    parser.add_argument("--repair", metavar="REVIEWED_SIGN_LIST_SHA256")
    parser.add_argument("--batch-size", type=int, default=100)
    args = parser.parse_args()
    client: MongoClient
    result: dict = {}
    with MongoClient(os.environ["MONGODB_URI"]) as client:
        for result in maintain(
            client[os.environ["MONGODB_DB"]],
            args.target,
            repair=args.repair,
            batch_size=args.batch_size,
        ):
            print(json_util.dumps(result), flush=True)
        if result.get("blocked") or result.get("stale", 0) != result.get(
            "published", 0
        ):
            raise SystemExit(1)


if __name__ == "__main__":
    main()

"""Inspect or repair stored search streams after an offline sign-list import."""

import argparse
from collections import Counter
import hashlib
import os
from typing import Iterator, cast

from bson import BSON, ObjectId, json_util
from marshmallow import EXCLUDE, ValidationError
from pymongo import MongoClient, ReadPreference, UpdateOne
from pymongo.database import Database
from pymongo.write_concern import WriteConcern

from ebl.corpus.application.signs_updater import SignsUpdater
from ebl.corpus.domain.chapter import Chapter
from ebl.corpus.infrastructure.mongo_text_repository_base import REVISION_FIELD
from ebl.corpus.infrastructure.stored_manuscript_schemas import StoredChapterSchema
from ebl.errors import DataError
from ebl.fragmentarium.application.transliteration_update_factory import (
    TransliterationUpdateFactory,
)
from ebl.fragmentarium.infrastructure.canonical_signs import (
    FIELD,
    REVISION,
    VERSION,
    stored_with_signs,
)
from ebl.io.fragments.canonical_index import SIMPLE, original_value
from ebl.provenance.application.provenance_service import ProvenanceService
from ebl.provenance.infrastructure.mongo_provenance_repository import (
    MongoProvenanceRepository,
)
from ebl.signs.infrastructure.memoizing_sign_repository import MemoizingSignRepository
from ebl.signs.infrastructure.mongo_sign_repository import (
    COLLECTION,
    MongoSignRepository,
)
from ebl.transliteration.application.text_schema import TextSchema
from ebl.transliteration.domain.atf_parsers.lark_parser_errors import LINE_PARSE_ERRORS
from ebl.transliteration.domain.text import Text
from ebl.transliteration.infrastructure.collections import (
    CHAPTERS_COLLECTION,
    FRAGMENTS_COLLECTION,
)

TARGETS = (FRAGMENTS_COLLECTION, CHAPTERS_COLLECTION)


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


class StreamBuilder:
    def __init__(self, database: Database) -> None:
        signs = MongoSignRepository(database)
        self._fragments = TransliterationUpdateFactory(MemoizingSignRepository(signs))
        self._text = TextSchema(unknown=EXCLUDE)
        self._chapters = SignsUpdater(signs)
        self._chapter = StoredChapterSchema(
            unknown=EXCLUDE,
            context={
                "provenance_service": ProvenanceService(
                    MongoProvenanceRepository(database)
                )
            },
        )

    def fragment(self, document: dict) -> dict:
        if document["newerVersion"]:
            raise DataError("Cannot downgrade newer canonical postings.")
        if "text" not in document and document.get("signs") in (None, ""):
            return {}
        text = cast(Text, self._text.load(document["text"]))
        stream = self._fragments.create_from_text(text).signs
        if not text.text_lines and document.get("signs"):
            raise DataError("Refusing to clear a stream without source text lines.")
        return stored_with_signs({"signs": stream})

    def chapter(self, document: dict) -> dict:
        # Do not let a malformed derived field prevent loading the source.
        chapter = cast(Chapter, self._chapter.load({**document, "signs": []}))
        updated = self._chapters.update(chapter)
        if updated.invalid_lines:
            raise DataError("Unresolved manuscript readings.")
        old = document.get("signs") or []
        if isinstance(old, list):
            if any(
                stream and (i >= len(updated.signs) or not updated.signs[i])
                for i, stream in enumerate(old)
            ):
                raise DataError(
                    "Refusing to clear a manuscript stream without source lines."
                )
        elif not any(updated.signs):
            raise DataError("Refusing to clear a malformed manuscript stream.")
        return {"signs": list(updated.signs)}


def _change(document: dict, derived: dict, source_fields: tuple[str, ...]) -> UpdateOne:
    expected = [original_value(document, key) for key in source_fields]
    return UpdateOne(
        {"_id": document["_id"], "$expr": {"$and": expected}},
        {"$set": derived},
        collation=SIMPLE,
    )


def maintain(
    database: Database,
    target: str,
    *,
    repair: str | None = None,
    batch_size: int = 100,
) -> Iterator[dict]:
    """Require drained writers. Stop on sign-list drift or a source conflict."""
    if target not in TARGETS or not 1 <= batch_size <= 1000:
        raise ValueError("Choose fragments or chapters and a batch size of 1–1000.")
    if database.read_preference != ReadPreference.PRIMARY:
        raise ValueError("Sign maintenance requires primary reads.")
    digest = sign_list_digest(database)
    if repair is not None and repair != digest:
        raise ValueError("The reviewed sign-list digest does not match the database.")
    yield {"target": target, "signList": digest, "repair": repair is not None}

    builder = StreamBuilder(database)
    projection = None
    if target == FRAGMENTS_COLLECTION:
        version = "$" + FIELD + ".version"
        projection = {
            "text": 1,
            "signs": 1,
            FIELD: 1,
            REVISION: 1,
            "newerVersion": {
                "$and": [{"$isNumber": version}, {"$gt": [version, VERSION]}]
            },
        }
        source_fields = ("text", "signs", FIELD, REVISION)
        derive = builder.fragment
    else:
        source_fields = ("lines", "manuscripts", "signs", REVISION_FIELD)
        derive = builder.chapter

    source = database[target].with_options(write_concern=WriteConcern("majority"))
    counts: Counter = Counter(scanned=0)
    pending: list[UpdateOne] = []

    def flush() -> None:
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

    with (
        source.find({}, projection, collation=SIMPLE)
        .sort("_id", 1)
        .batch_size(batch_size) as cursor
    ):
        for document in cursor:
            counts["scanned"] += 1
            try:
                derived = derive(document)
            except (
                ValidationError,
                DataError,
                KeyError,
                TypeError,
                ValueError,
                *LINE_PARSE_ERRORS,
            ) as error:
                counts["blocked"] += 1
                yield {"id": document["_id"], "blockedBy": type(error).__name__}
                continue
            if BSON.encode(derived) == BSON.encode(
                {key: document.get(key) for key in derived}
            ):
                counts["current"] += 1
                continue
            counts["stale"] += 1
            yield {"id": document["_id"], "status": "stale"}
            if repair is not None:
                if target == CHAPTERS_COLLECTION:
                    derived[REVISION_FIELD] = str(ObjectId())
                pending.append(_change(document, derived, source_fields))
                if len(pending) >= batch_size:
                    flush()
    flush()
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

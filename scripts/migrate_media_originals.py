import argparse
import os
from collections.abc import Iterator
from pathlib import Path

from gridfs.errors import CorruptGridFile
from pymongo import MongoClient, ReadPreference
from pymongo.database import Database
from pymongo.write_concern import WriteConcern

from ebl.media.application.media_errors import StoredRepresentationMissingError
from ebl.media.domain import MediaId
from ebl.media.infrastructure.owned_photo_migration import OwnedPhotoMigration


def candidates(database: Database, ids: list[MediaId] | None) -> Iterator[MediaId]:
    if ids:
        yield from dict.fromkeys(ids)
        return
    query: dict = {"state": "active", "type": "PHOTO"}
    while page := list(database.media.find(query, {"_id": 1}).sort("_id", 1).limit(64)):
        for row in page:
            yield MediaId(row["_id"])
        query["_id"] = {"$gt": page[-1]["_id"]}


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Verify active PHOTO originals and copy exact bytes into owned "
            "media storage.\n\n"
            "Dry run by default. Repeat a run safely after interruption. "
            "Large photos also\n"
            "need build_media_tiles before annotation. No legacy files are modified.\n"
        )
    )
    parser.add_argument("--database", required=True)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--media-id", action="append", type=MediaId)
    selection.add_argument("--all-photos", action="store_true")
    parser.add_argument(
        "--source-file",
        type=Path,
        help="Exact recovered original for one --media-id with unavailable source.",
    )
    parser.add_argument("--apply", action="store_true", help="Publish verified copies.")
    args = parser.parse_args()
    if args.source_file and len(args.media_id or []) != 1:
        parser.error("--source-file requires exactly one --media-id.")
    failures = 0
    client: MongoClient
    with MongoClient(os.environ["MONGODB_URI"]) as client:
        database: Database = client.get_default_database()
        if database.name != args.database:
            parser.error("Database name must match MONGODB_URI.")
        database = database.with_options(
            write_concern=WriteConcern("majority"),
            read_preference=ReadPreference.PRIMARY,
        )
        migration = OwnedPhotoMigration(database)
        for identifier in candidates(database, args.media_id):
            try:
                result = migration.migrate(
                    identifier, apply=args.apply, source=args.source_file
                )
            except (
                StoredRepresentationMissingError,
                CorruptGridFile,
                FileNotFoundError,
            ):
                failures += 1
                result = "unavailable file, recover and verify the exact original"
            except Exception as error:
                failures += 1
                result = f"failed ({type(error).__name__})"
                if isinstance(error, ValueError):
                    result += " " + " ".join(str(error).split())[:160]
            print(identifier, result, flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())

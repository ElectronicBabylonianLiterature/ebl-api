import argparse
import os
from collections.abc import Iterator

from pymongo import MongoClient
from pymongo.database import Database
from pymongo.write_concern import WriteConcern

from ebl.media.domain import MediaId
from ebl.media.infrastructure.media_binary_validation import MAX_RASTER_PIXELS
from ebl.media.infrastructure.tile_preparation import prepare
from ebl.media.infrastructure.tile_publication import reconcile


def candidates(database: Database, args: argparse.Namespace) -> Iterator[MediaId]:
    if args.media_id:
        yield from dict.fromkeys(args.media_id)
        return
    path = "representations.original.representation."
    query: dict = {
        "state": "active",
        "type": "PHOTO",
        path + "mimeType": "image/jpeg",
        "$expr": {
            "$gt": [
                {"$multiply": ["$" + path + "width", "$" + path + "height"]},
                MAX_RASTER_PIXELS,
            ]
        },
    }
    while True:
        page = list(database["media"].find(query, {"_id": 1}).sort("_id", 1).limit(64))
        if not page:
            return
        for row in page:
            yield MediaId(row["_id"])
        query["_id"] = {"$gt": page[-1]["_id"]}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Plan or publish bounded, resumable tiles for active large JPEGs."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--media-id", action="append", type=MediaId)
    source.add_argument("--all-large", action="store_true")
    source.add_argument(
        "--reconcile",
        action="store_true",
        help="Count abandoned tile generations. With --apply, delete them.",
    )
    parser.add_argument("--database", required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply the selected operation. The default is a dry run.",
    )
    args = parser.parse_args()
    failures = 0
    client: MongoClient
    with MongoClient(os.environ["MONGODB_URI"]) as client:
        database: Database = client.get_default_database()
        if database.name != args.database:
            parser.error(
                "Database name must match the database selected in MONGODB_URI"
            )
        database = database.with_options(write_concern=WriteConcern("majority"))
        if args.reconcile:
            print(f"{reconcile(database, apply=args.apply)} abandoned generations")
            return 0
        for identifier in candidates(database, args):
            try:
                result = prepare(database, identifier, apply=args.apply)
            except Exception as error:
                failures += 1
                reason = " ".join(str(error).split())[:240]
                result = f"failed ({type(error).__name__}) {reason}"
            print(identifier, result, flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())

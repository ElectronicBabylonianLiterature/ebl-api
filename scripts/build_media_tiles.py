"""Plan or publish bounded, resumable tiles for active large JPEGs."""

import argparse
import os
from collections.abc import Iterator
from contextlib import closing

import attr
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.write_concern import WriteConcern

from ebl.media.domain import MediaId
from ebl.media.infrastructure.grid_fs_media_representation_store import (
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.media_binary_validation import MAX_RASTER_PIXELS
from ebl.media.infrastructure.mongo_media_reader import MongoMediaReader
from ebl.media.infrastructure.mongo_media_tiles import MongoMediaTiles, cache_key
from ebl.media.infrastructure.photo_tiles import build_tiles


def prepare(database: Database, identifier: MediaId, *, apply: bool = False) -> str:
    repository = MongoMediaReader(database)
    stored = repository.find_stored_by_id(identifier)
    if stored is None:
        raise ValueError("Missing or inactive media")
    key = cache_key(stored.media)
    if not key:
        raise ValueError("Expected large JPEG photo with checksum")
    cache = MongoMediaTiles(database)
    if cache.published([stored.media]):
        return "already published"
    count = 0
    size = 0

    def emit(divisor: int, x: int, y: int, image: bytes) -> None:
        nonlocal count, size
        count += 1
        size += len(image)
        if apply:
            cache.collection.replace_one(
                {"_id": f"{key}:{divisor}:{x}:{y}"}, {"image": image}, upsert=True
            )

    handle = stored.representations.original

    def verify_current() -> None:
        current = repository.find_stored_by_id(identifier)
        if not current or current.representations.original != handle:
            cache.discard(handle)
            raise ValueError("Original changed during preparation")

    opened = GridFsMediaRepresentationStore(database).open_representation(handle)
    with closing(opened.content):
        info, overview = build_tiles(opened.content, handle.representation, emit)
    if apply:
        verify_current()
        cache.collection.replace_one(
            {"_id": f"{key}:display"}, {"image": overview}, upsert=True
        )
        cache.collection.update_one(
            {"_id": key},
            {"$setOnInsert": {"info": attr.asdict(info)}},
            upsert=True,
        )
        verify_current()
    return f"{'published' if apply else 'dry run'} {count} tiles and {info.display_width}x{info.display_height} display, {size + len(overview)} bytes"


def candidates(database: Database, args: argparse.Namespace) -> Iterator[MediaId]:
    if args.media_id:
        yield from (MediaId(value) for value in args.media_id)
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
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--media-id", action="append")
    source.add_argument("--all-large", action="store_true")
    parser.add_argument("--database", required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Publish computed tiles. Default is dry run.",
    )
    args = parser.parse_args()
    failures = 0
    with MongoClient(os.environ["MONGODB_URI"]) as client:
        database = client.get_default_database()
        if database.name != args.database:
            parser.error(
                "Database name must match the database selected in MONGODB_URI"
            )
        database = database.with_options(write_concern=WriteConcern("majority"))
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

"""Plan or publish bounded, resumable tiles for active large JPEGs."""

import argparse
import os
from collections.abc import Iterator
from contextlib import closing

from pymongo import MongoClient
from pymongo.database import Database
from pymongo.write_concern import WriteConcern

from ebl.media.domain import MediaId
from ebl.media.infrastructure.grid_fs_media_representation_store import (
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.media_binary_validation import MAX_RASTER_PIXELS
from ebl.media.infrastructure.mongo_media_reader import MongoMediaReader
from ebl.media.infrastructure.mongo_media_tiles import cache_key
from ebl.media.infrastructure.photo_tiles import build_tiles
from ebl.media.infrastructure.tile_publication import TilePublication, reconcile


def prepare(database: Database, identifier: MediaId, *, apply: bool = False) -> str:
    repository = MongoMediaReader(database)
    stored = repository.find_stored_by_id(identifier)
    if stored is None:
        raise ValueError("Missing or inactive media")
    key = cache_key(stored.media)
    if not key:
        raise ValueError("Expected large JPEG photo with checksum")
    publication = TilePublication(database, stored, key)
    if publication.already_published():
        return "already published"
    count = 0
    size = 0

    def emit(divisor: int, x: int, y: int, image: bytes) -> None:
        nonlocal count, size
        count += 1
        size += len(image)
        if apply:
            publication.write(f"{divisor}:{x}:{y}", image)

    handle = stored.representations.original

    try:
        store = GridFsMediaRepresentationStore(database)
        if not store.is_owned(handle):
            raise ValueError("Migrate the original to owned storage before tiling.")
        if apply:
            publication.start()
        opened = store.open_representation(handle)
        with closing(opened.content):
            built = build_tiles(opened.content, handle.representation, emit)
        if apply:
            publication.publish(built.info, built.overview)
    except Exception:
        if apply:
            publication.abort()
        raise
    return (
        f"{'published' if apply else 'dry run'} {count} tiles and "
        f"{built.info.display_width}x{built.info.display_height} display, "
        f"{size + len(built.overview)} bytes"
    )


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
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--media-id", action="append", type=MediaId)
    source.add_argument("--all-large", action="store_true")
    source.add_argument("--reconcile", action="store_true")
    parser.add_argument("--database", required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Publish computed tiles. Default is dry run.",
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

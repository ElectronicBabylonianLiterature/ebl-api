from collections.abc import Iterator
from uuid import uuid4

import attr
from pymongo.collection import Collection
from pymongo.database import Database

from ebl.media.application.media_stored import StoredMedia
from ebl.media.application.media_tiles import TileSet
from ebl.media.domain import MediaId
from ebl.media.infrastructure.mongo_media_reader import MongoMediaReader
from ebl.media.infrastructure.mongo_media_tiles import (
    MongoMediaTiles,
    TileGeneration,
    cache_key,
)


def expected_images(info: TileSet) -> Iterator[str]:
    yield "display"
    for divisor in (1, 2, 4, 8):
        if divisor <= info.max_divisor:
            step = divisor * info.tile_size
            for x in range((info.width + step - 1) // step):
                for y in range((info.height + step - 1) // step):
                    yield f"{divisor}:{x}:{y}"


def complete(collection: Collection, manifest: dict) -> bool:
    if "info" not in manifest:
        return False
    version = TileGeneration(manifest["_id"], manifest.get("generation"))
    missing = {
        f"{version.prefix}:{suffix}"
        for suffix in expected_images(TileSet(**manifest["info"]))
    }
    query = {**version.images(), "image": {"$type": "binData", "$ne": b""}}
    for document in collection.find(query, {"_id": 1}):
        missing.discard(document["_id"])
    return not missing


class TilePublication:
    def __init__(self, database: Database, stored: StoredMedia, key: str) -> None:
        self.collection = MongoMediaTiles(database).collection
        self.reader = MongoMediaReader(database)
        self.handle = stored.representations.original
        self.version = TileGeneration(key, uuid4().hex)
        self.previous = self.collection.find_one({"_id": key})

    def already_published(self) -> bool:
        return self.previous is not None and complete(self.collection, self.previous)

    def verify_current(self) -> None:
        current = self.reader.find_stored_by_id(self.handle.media_id)
        if not current or current.representations.original != self.handle:
            raise ValueError("Original changed during preparation")

    def start(self) -> None:
        self.verify_current()
        key = self.version.key
        reservation = {"_id": key, "generation": self.version.generation}
        if self.previous is None:
            self.collection.insert_one(reservation)
            return
        previous = TileGeneration(key, self.previous.get("generation"))
        expected = {
            "_id": key,
            "generation": previous.generation,
            "info": self.previous.get("info", {"$exists": False}),
        }
        result = self.collection.replace_one(expected, reservation)
        if not result.matched_count:
            raise ValueError("Tile publication changed during preparation")
        self.collection.delete_many(previous.images())

    def write(self, suffix: str, image: bytes) -> None:
        self.collection.insert_one(
            {
                "_id": f"{self.version.prefix}:{suffix}",
                "generation": self.version.generation,
                "image": image,
            }
        )

    def publish(self, info: TileSet, overview: bytes) -> None:
        self.verify_current()
        self.write("display", overview)
        details = attr.asdict(info)
        identity = {"_id": self.version.key, "generation": self.version.generation}
        if not complete(self.collection, {**identity, "info": details}):
            raise ValueError("Incomplete tile generation")
        result = self.collection.update_one(
            identity,
            {"$set": {"info": details}},
        )
        if not result.matched_count:
            raise ValueError("Tile publication superseded")
        self.verify_current()

    def abort(self) -> None:
        self.version.remove(self.collection)


def reconcile(database: Database, *, apply: bool) -> int:
    collection = MongoMediaTiles(database).collection
    reader = MongoMediaReader(database)
    previous_key = ""
    seen: set[TileGeneration] = set()
    count = 0
    documents = collection.find(
        {"_id": {"$gte": "v1:", "$lt": "v1;"}}, {"generation": 1}
    ).sort("_id", 1)
    for document in documents:
        parts = document["_id"].split(":")
        key = ":".join(parts[:3])
        version = TileGeneration(key, document.get("generation"))
        if key != previous_key:
            seen.clear()
            previous_key = key
        if version in seen:
            continue
        seen.add(version)
        manifest = collection.find_one({"_id": key})
        if manifest and manifest.get("generation") == version.generation:
            active = reader.find_by_id(MediaId(parts[1]))
            if active and cache_key(active) == key:
                continue
        count += 1
        if apply:
            version.remove(collection)
    return count

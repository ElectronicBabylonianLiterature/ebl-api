from hashlib import sha256
from uuid import uuid4

import attr
from pymongo.collection import Collection
from pymongo.database import Database

from ebl.media.application.media_stored import StoredMedia
from ebl.media.application.media_tiles import TileSet
from ebl.media.domain import Media, MediaId, MediaRepresentation, ThumbnailSize
from ebl.media.infrastructure.tile_thumbnail import small_thumbnail, verified_thumbnail
from ebl.media.infrastructure.mongo_media_reader import MongoMediaReader
from ebl.media.infrastructure.tile_integrity import (
    expected_images,
    fingerprint,
    verified_info,
)
from ebl.media.infrastructure.mongo_media_tiles import (
    MongoMediaTiles,
    TileGeneration,
    cache_key,
)


def complete(
    collection: Collection, manifest: dict, original: MediaRepresentation
) -> bool:
    info = verified_info(manifest, original)
    if not info:
        return False
    version = TileGeneration(manifest["_id"], manifest.get("generation"))
    missing = {
        f"{version.prefix}:{suffix}": manifest["hashes"][suffix]
        for suffix in expected_images(info)
    }
    query = {**version.images(), "image": {"$type": "binData", "$ne": b""}}
    for document in collection.find(query, {"image": 1}):
        if missing.pop(document["_id"], None) != sha256(document["image"]).hexdigest():
            return False
    return not missing


class TilePublication:
    def __init__(self, database: Database, stored: StoredMedia, key: str) -> None:
        self.tiles = MongoMediaTiles(database)
        self.collection = self.tiles.collection
        self.reader = MongoMediaReader(database)
        self.handle = stored.representations.original
        self.version = TileGeneration(key, uuid4().hex)
        self.previous = self.collection.find_one({"_id": key})
        self.hashes: dict[str, str] = {}
        self.needs_thumbnail = (
            stored.representations.thumbnail(ThumbnailSize.SMALL) is None
        )
        self.thumbnail: dict | None = None

    def prepare_thumbnail(self, overview: bytes) -> None:
        if self.needs_thumbnail:
            self.thumbnail = small_thumbnail(
                self.version.key, str(self.version.generation), overview
            )

    def repair_thumbnail(self, media: Media, *, apply: bool) -> str:
        pinned = self.tiles.pin(media)
        if not self.previous or pinned.manifest != {
            k: v for k, v in self.previous.items() if k != "small"
        }:
            raise ValueError("Published tile set changed during verification")
        if not self.needs_thumbnail or verified_thumbnail(self.previous):
            return "already published"
        identity = {k: pinned.manifest[k] for k in ("_id", "generation", "fingerprint")}
        small = small_thumbnail(
            identity["_id"], identity["generation"], pinned.overview()
        )
        if not apply:
            return "dry run: add small thumbnail"
        self.verify_current()
        result = self.collection.update_one(identity, {"$set": {"small": small}})
        if not result.matched_count:
            raise ValueError("Tile publication superseded")
        return "published small thumbnail"

    def already_published(self) -> bool:
        return self.previous is not None and complete(
            self.collection, self.previous, self.handle.representation
        )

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
        self.hashes[suffix] = sha256(image).hexdigest()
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
        fields: dict = {"info": details, "hashes": self.hashes}
        if self.thumbnail:
            fields["small"] = self.thumbnail
        fields["fingerprint"] = fingerprint({**identity, **fields})
        if not complete(
            self.collection, {**identity, **fields}, self.handle.representation
        ):
            raise ValueError("Incomplete tile generation")
        result = self.collection.update_one(
            identity,
            {"$set": fields},
        )
        if not result.matched_count:
            raise ValueError("Tile publication superseded")
        self.verify_current()

    def abort(self) -> None:
        """A lost publication acknowledgement must never withdraw a ready set."""
        identity = {"_id": self.version.key, "generation": self.version.generation}
        pending = {**identity, "info": {"$exists": False}}
        removed = self.collection.delete_one(pending)
        if not removed.deleted_count and self.collection.find_one(identity, {"_id": 1}):
            return
        self.collection.delete_many(self.version.images())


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

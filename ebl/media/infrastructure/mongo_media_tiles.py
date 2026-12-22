"""Content-bound, derived data. Only a completed set is visible to readers."""

import logging
from collections import OrderedDict
from collections.abc import Sequence
from threading import Lock

import attr
from pymongo.collection import Collection
from pymongo.database import Database
from pymongo import ReadPreference
from pymongo.errors import PyMongoError

from ebl.media.application.media_runtime import valid_tiles
from ebl.media.application.media_storage_identity import StoredRepresentationHandle
from ebl.media.application.media_tiles import ThumbnailSizes, TileReader, TileSet
from ebl.media.domain import (
    Media,
    MediaId,
    MediaRepresentation,
    MediaType,
    ThumbnailSize,
)
from ebl.media.infrastructure.media_binary_validation import MAX_RASTER_PIXELS
from ebl.media.infrastructure.mongo_media_reader import MongoMediaReader
from ebl.media.infrastructure.tile_thumbnail import dimensions, verified_thumbnail
from ebl.media.infrastructure.tile_integrity import MongoPinnedTiles, verified_info

COLLECTION = "mediaTiles"
LOGGER = logging.getLogger(__name__)


def cache_key(media: Media) -> str | None:
    if media.type is not MediaType.PHOTO:
        return None
    return original_key(media.id, media.representations.original)


def original_key(identifier: MediaId, original: MediaRepresentation) -> str | None:
    if (
        original.mime_type == "image/jpeg"
        and original.width * original.height > MAX_RASTER_PIXELS
        and original.checksum is not None
    ):
        return f"v1:{identifier}:{original.checksum.value}"
    return None


@attr.s(auto_attribs=True, frozen=True)
class TileGeneration:
    key: str
    generation: str | None

    @property
    def prefix(self) -> str:
        return f"{self.key}:{self.generation}" if self.generation else self.key

    def images(self) -> dict:
        return {
            "_id": {"$gte": self.prefix + ":", "$lt": self.prefix + ";"},
            "generation": self.generation,
        }

    def remove(self, collection: Collection) -> None:
        collection.delete_one({"_id": self.key, "generation": self.generation})
        collection.delete_many(self.images())


class MongoMediaTiles(TileReader):
    def __init__(self, database: Database) -> None:
        self._reader = MongoMediaReader(database)
        self._verified: OrderedDict[str, MongoPinnedTiles] = OrderedDict()
        self._cache_lock = Lock()
        self.collection = database.get_collection(
            COLLECTION, read_preference=ReadPreference.PRIMARY
        )

    def thumbnail_sizes(self, items: Sequence[Media]) -> ThumbnailSizes:
        keys = {
            key: str(item.id)
            for item in items
            if (key := cache_key(item))
            and not any(
                size is ThumbnailSize.SMALL
                for size, _ in item.representations.thumbnails
            )
        }
        if not keys:
            return {}
        query = {
            "_id": {"$in": list(keys)},
            "info": {"$exists": True},
            "small.image": {"$type": "binData"},
        }
        projection = {"small.width": 1, "small.height": 1}
        sizes = {}
        try:
            for doc in self.collection.find(query, projection):
                if size := dimensions(doc):
                    sizes[keys[doc["_id"]]] = size
        except PyMongoError:
            LOGGER.warning("Tile thumbnail listing unavailable", exc_info=True)
        return sizes

    def thumbnail(self, media: Media) -> bytes | None:
        key = cache_key(media)
        if not key:
            return None
        try:
            doc = self.collection.find_one(
                {"_id": key, "info": {"$exists": True}}, {"small": 1, "generation": 1}
            )
            return verified_thumbnail(doc) if doc else None
        except PyMongoError:
            LOGGER.warning("Tile thumbnail unavailable", exc_info=True)
            return None

    def available(self, items: Sequence[Media]) -> dict[str, TileSet]:
        try:
            return self.published(items)
        except PyMongoError:
            LOGGER.warning(
                "Tile listing unavailable, using stored displays", exc_info=True
            )
            return {}

    def published(self, items: Sequence[Media]) -> dict[str, TileSet]:
        keys = {key: item for item in items if (key := cache_key(item))}
        if not keys:
            return {}
        docs = self.collection.find(
            {"_id": {"$in": list(keys)}, "info": {"$exists": True}}, {"small": 0}
        )
        result: dict[str, TileSet] = {}
        for doc in docs:
            item = keys[doc["_id"]]
            if info := verified_info(doc, item.representations.original):
                result[str(item.id)] = info
        return result

    def pin(self, media: Media) -> MongoPinnedTiles:
        key = cache_key(media)
        manifest = self.collection.find_one({"_id": key}, {"small": 0}) if key else None
        if not manifest or not (
            info := verified_info(manifest, media.representations.original)
        ):
            raise ValueError("Rebuild verified tiles before annotating this photo.")
        return MongoPinnedTiles(self.collection, manifest, info)

    def _gallery_tiles(self, media: Media, suffix: str) -> MongoPinnedTiles:
        key = cache_key(media)
        if key is None:
            raise ValueError("Photo does not support native tiles.")
        with self._cache_lock:
            cached = self._verified.get(key)
            if cached:
                self._verified.move_to_end(key)
        if (
            cached
            and valid_tiles(media.representations.original, cached.info)
            and self._current(cached, suffix)
        ):
            return cached
        pinned = self.pin(media)
        with self._cache_lock:
            self._verified[key] = pinned
            self._verified.move_to_end(key)
            if len(self._verified) > 8:
                self._verified.popitem(last=False)
        return pinned

    def _current(self, pinned: MongoPinnedTiles, suffix: str) -> bool:
        manifest = pinned.manifest
        hashes = manifest["hashes"]
        expected = {
            field: manifest[field]
            for field in ("_id", "generation", "info", "fingerprint")
        }
        projection = {
            **dict.fromkeys(expected, 1),
            "hashes.display": 1,
            f"hashes.{suffix}": 1,
        }
        current = self.collection.find_one({"_id": manifest["_id"]}, projection)
        expected["hashes"] = {
            name: hashes[name] for name in ("display", suffix) if name in hashes
        }
        return current == expected

    def _image(self, media: Media, position: tuple[int, ...] = ()) -> bytes | None:
        try:
            suffix = ":".join(map(str, position)) if position else "display"
            pinned = self._gallery_tiles(media, suffix)
            if position and not pinned.info.contains(*position):
                return None
            return pinned.read(suffix)
        except ValueError:
            return None

    def overview(self, media: Media) -> bytes | None:
        try:
            return self._image(media)
        except PyMongoError:
            LOGGER.warning(
                "Tile overview unavailable, using stored display", exc_info=True
            )
            return None

    def tile(self, media: Media, divisor: int, x: int, y: int) -> bytes | None:
        try:
            return self._image(media, (divisor, x, y))
        except PyMongoError:
            LOGGER.warning("Tile unavailable", exc_info=True)
            return None

    def discard(self, handle: StoredRepresentationHandle) -> None:
        key = original_key(handle.media_id, handle.representation)
        if not key:
            return
        try:
            manifest = self.collection.find_one({"_id": key})
            active = self._reader.find_stored_by_id(handle.media_id)
            if (
                active
                and active.representations.original != handle
                and cache_key(active.media) == key
            ):
                return
            TileGeneration(
                key, manifest.get("generation") if manifest else None
            ).remove(self.collection)
        except PyMongoError:
            LOGGER.warning(
                "Could not remove cached tiles for %s", handle.media_id, exc_info=True
            )

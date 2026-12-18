"""Content-bound, derived data. Only a completed set is visible to readers."""

import logging
from collections.abc import Sequence

import attr
from bson import encode
from pymongo.collection import Collection
from pymongo.database import Database
from pymongo import ReadPreference
from pymongo.errors import PyMongoError

from ebl.media.application.media_storage_identity import StoredRepresentationHandle
from ebl.media.application.media_tiles import TileReader, TileSet
from ebl.media.domain import Media, MediaId, MediaRepresentation, MediaType
from ebl.media.infrastructure.media_binary_validation import MAX_RASTER_PIXELS
from ebl.media.infrastructure.mongo_media_reader import MongoMediaReader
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
        self._last_verified: tuple[bytes, TileSet] | None = None
        self.collection = database.get_collection(
            COLLECTION, read_preference=ReadPreference.PRIMARY
        )

    def available(self, items: Sequence[Media]) -> dict[str, TileSet]:
        try:
            return self.published(items)
        except PyMongoError:
            LOGGER.warning(
                "Tile listing unavailable, using stored displays", exc_info=True
            )
            return {}

    def published(self, items: Sequence[Media]) -> dict[str, TileSet]:
        keys = {key: str(item.id) for item in items if (key := cache_key(item))}
        if not keys:
            return {}
        docs = self.collection.find(
            {"_id": {"$in": list(keys)}, "info": {"$exists": True}}
        )
        return {keys[doc["_id"]]: info for doc in docs if (info := verified_info(doc))}

    def pin(self, media: Media) -> MongoPinnedTiles:
        key = cache_key(media)
        manifest = self.collection.find_one({"_id": key}) if key else None
        if not manifest:
            raise ValueError("Rebuild verified tiles before annotating this photo.")
        encoded = encode(manifest)
        previous = self._last_verified
        if previous is not None and previous[0] == encoded:
            return MongoPinnedTiles(self.collection, manifest, previous[1])
        if not (info := verified_info(manifest)):
            raise ValueError("Rebuild verified tiles before annotating this photo.")
        self._last_verified = (encoded, info)
        return MongoPinnedTiles(self.collection, manifest, info)

    def _image(self, media: Media, position: tuple[int, ...] = ()) -> bytes | None:
        try:
            pinned = self.pin(media)
            if position and not pinned.info.contains(*position):
                return None
            suffix = ":".join(map(str, position)) if position else "display"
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

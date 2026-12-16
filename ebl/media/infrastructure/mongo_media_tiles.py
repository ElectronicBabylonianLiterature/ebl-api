"""Content-bound, derived data. Only a completed set is visible to readers."""

import logging
from collections.abc import Sequence

from pymongo.database import Database
from pymongo import ReadPreference
from pymongo.errors import PyMongoError

from ebl.media.application.media_storage_identity import StoredRepresentationHandle
from ebl.media.application.media_tiles import TileReader, TileSet
from ebl.media.domain import Media, MediaId, MediaRepresentation, MediaType
from ebl.media.infrastructure.media_binary_validation import MAX_RASTER_PIXELS
from ebl.media.infrastructure.mongo_media_reader import MongoMediaReader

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


class MongoMediaTiles(TileReader):
    def __init__(self, database: Database) -> None:
        self._reader = MongoMediaReader(database)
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
        docs = self.collection.find({"_id": {"$in": list(keys)}}, {"info": 1})
        return {keys[doc["_id"]]: TileSet(**doc["info"]) for doc in docs}

    def overview(self, media: Media) -> bytes | None:
        key = cache_key(media)
        if key is None or str(media.id) not in self.available([media]):
            return None
        try:
            doc = self.collection.find_one({"_id": f"{key}:display"}, {"image": 1})
            return doc["image"] if doc else None
        except PyMongoError:
            LOGGER.warning(
                "Tile overview unavailable, using stored display", exc_info=True
            )
            return None

    def tile(self, media: Media, divisor: int, x: int, y: int) -> bytes | None:
        info = self.available([media]).get(str(media.id))
        if not info or not info.contains(divisor, x, y):
            return None
        doc = self.collection.find_one({"_id": f"{cache_key(media)}:{divisor}:{x}:{y}"})
        return doc["image"] if doc else None

    def discard(self, handle: StoredRepresentationHandle) -> None:
        key = original_key(handle.media_id, handle.representation)
        if not key:
            return
        try:
            active = self._reader.find_stored_by_id(handle.media_id)
            if (
                active
                and active.representations.original != handle
                and cache_key(active.media) == key
            ):
                return
            self.collection.delete_one({"_id": key})
            self.collection.delete_many({"_id": {"$gte": key + ":", "$lt": key + ";"}})
        except PyMongoError:
            LOGGER.warning(
                "Could not remove cached tiles for %s", handle.media_id, exc_info=True
            )

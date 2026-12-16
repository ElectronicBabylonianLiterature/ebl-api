import attr
from pymongo.database import Database

from ebl.media.application.media_tiles import TileSet
from ebl.media.domain import MediaChecksum, MediaRepresentation, MediaRepresentations
from ebl.media.infrastructure.mongo_media_tiles import MongoMediaTiles, cache_key
from ebl.tests.media.factories import photo_media


def test_tiles_require_a_published_set_matching_the_original(
    media_database: Database,
) -> None:
    cache = MongoMediaTiles(media_database)
    original = MediaRepresentation(
        "image/jpeg", 6513, 17568, 60_000_000, MediaChecksum(value="a" * 64)
    )
    media = photo_media(media_representations=MediaRepresentations(original))
    key = cache_key(media)
    assert key
    cache.collection.insert_many(
        [
            {"_id": f"{key}:1:12:34", "image": b"tile"},
            {"_id": f"{key}:display", "image": b"overview"},
        ]
    )
    assert not cache.available([media])
    assert cache.overview(media) is None
    assert cache.tile(media, 1, 12, 34) is None
    info = TileSet(6513, 17568, 2, 1898, 5120)
    cache.collection.insert_one({"_id": key, "info": attr.asdict(info)})
    assert cache.available([media]) == {str(media.id): info}
    assert cache.overview(media) == b"overview"
    assert cache.tile(media, 1, 12, 34) == b"tile"
    assert cache.tile(media, 1, 13, 34) is None
    assert cache.tile(media, 4, 0, 0) is None
    replacement = attr.evolve(original, checksum=MediaChecksum(value="b" * 64))
    updated = attr.evolve(media, representations=MediaRepresentations(replacement))
    assert cache.tile(updated, 1, 12, 34) is None
    assert cache.overview(updated) is None
    cache.discard(media.id, replacement)
    assert cache.tile(media, 1, 12, 34) == b"tile"
    cache.discard(media.id, original)
    assert cache.collection.count_documents({}) == 0

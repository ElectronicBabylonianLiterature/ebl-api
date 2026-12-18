from hashlib import sha256
from unittest.mock import patch

import attr
import pytest
from pymongo.database import Database
from pymongo.errors import PyMongoError

from ebl.media.application.media_tiles import TileSet
from ebl.media.domain import MediaChecksum, MediaRepresentation, MediaRepresentations
from ebl.media.infrastructure.mongo_media_tiles import MongoMediaTiles, cache_key
from ebl.media.infrastructure.media_documents import stored_document
from ebl.media.infrastructure.mongo_media_reader import MongoMediaReader
from ebl.media.infrastructure.photo_tiles import BuiltTiles
from ebl.media.infrastructure.tile_integrity import (
    expected_images,
    fingerprint,
    verified_info,
)
from ebl.tests.media.factories import copy_media, photo_media, stored_media
from scripts.build_media_tiles import prepare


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
            {"_id": f"{key}:g:1:12:34", "generation": "g", "image": b"tile"},
            {"_id": f"{key}:g:display", "generation": "g", "image": b"overview"},
        ]
    )
    assert not cache.available([media])
    assert cache.overview(media) is None
    assert cache.tile(media, 1, 12, 34) is None
    info = TileSet(6513, 17568, 2, 1898, 5120)
    cache.collection.insert_one({"_id": key, "info": attr.asdict(info)})
    assert not cache.available([media])
    hashes = {suffix: sha256(b"tile").hexdigest() for suffix in expected_images(info)}
    hashes["display"] = sha256(b"overview").hexdigest()
    manifest = {
        "_id": key,
        "info": attr.asdict(info),
        "generation": "g",
        "hashes": hashes,
    }
    manifest["fingerprint"] = fingerprint(manifest)
    cache.collection.replace_one({"_id": key}, manifest)
    assert cache.available([media]) == {str(media.id): info}
    with patch(
        "ebl.media.infrastructure.mongo_media_tiles.verified_info", wraps=verified_info
    ) as verify:
        assert cache.overview(media) == b"overview"
        assert cache.tile(media, 1, 12, 34) == b"tile"
        assert verify.call_count == 1
        cache.collection.update_one({"_id": key}, {"$unset": {"hashes.display": 1}})
        assert cache.tile(media, 1, 12, 34) is None
        assert verify.call_count == 2
        cache.collection.replace_one({"_id": key}, manifest)
    assert cache.tile(media, 1, 13, 34) is None
    assert cache.tile(media, 4, 0, 0) is None
    replacement = attr.evolve(original, checksum=MediaChecksum(value="b" * 64))
    updated = attr.evolve(media, representations=MediaRepresentations(replacement))
    assert cache.tile(updated, 1, 12, 34) is None
    assert cache.overview(updated) is None
    cache.discard(stored_media(updated).representations.original)
    assert cache.tile(media, 1, 12, 34) == b"tile"
    active = stored_media(media)
    media_database["media"].insert_one(stored_document(active))
    cache.discard(stored_media(media, "retired").representations.original)
    assert cache.tile(media, 1, 12, 34) == b"tile"
    cache.discard(active.representations.original)
    assert cache.collection.count_documents({}) == 0


def test_cache_failures_allow_stored_display_and_cleanup(
    media_database: Database,
) -> None:
    cache = MongoMediaTiles(media_database)
    original = MediaRepresentation(
        "image/jpeg", 6513, 17568, 60_000_000, MediaChecksum(value="a" * 64)
    )
    media = photo_media(media_representations=MediaRepresentations(original))
    with patch.object(
        cache.collection, "find", side_effect=PyMongoError("unavailable")
    ):
        assert cache.available([media]) == {}
        assert cache.overview(media) is None
        with pytest.raises(PyMongoError):
            cache.published([media])
    info = TileSet(6513, 17568, 2, 1898, 5120)
    cache.collection.insert_one({"_id": cache_key(media), "info": attr.asdict(info)})
    with patch.object(
        cache.collection, "find_one", side_effect=PyMongoError("unavailable")
    ):
        assert cache.overview(media) is None
        assert cache.tile(media, 1, 0, 0) is None
    with patch.object(
        cache.collection, "delete_one", side_effect=PyMongoError("unavailable")
    ):
        cache.discard(stored_media(media).representations.original)
    small = photo_media()
    assert cache.available([small, copy_media()]) == {}
    assert cache.overview(small) is None
    cache.discard(stored_media(small).representations.original)


def test_late_publication_is_removed_after_deletion(media_database: Database) -> None:
    original = MediaRepresentation(
        "image/jpeg", 6513, 17568, 60_000_000, MediaChecksum(value="a" * 64)
    )
    media = photo_media(media_representations=MediaRepresentations(original))
    stored = stored_media(media)
    info = TileSet(6513, 17568, 2, 1898, 5120)
    with (
        patch.object(
            MongoMediaReader,
            "find_stored_by_id",
            side_effect=[stored, stored, None, None],
        ),
        patch("scripts.build_media_tiles.GridFsMediaRepresentationStore"),
        patch(
            "scripts.build_media_tiles.build_tiles",
            return_value=BuiltTiles(info, b"overview"),
        ),
        pytest.raises(ValueError, match="Original changed"),
    ):
        prepare(media_database, media.id, apply=True)
    assert MongoMediaTiles(media_database).collection.count_documents({}) == 0

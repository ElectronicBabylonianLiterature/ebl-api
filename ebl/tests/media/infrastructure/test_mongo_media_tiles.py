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
from ebl.tests.media.infrastructure.persistence_helpers import image_bytes
from ebl.tests.media.factories import copy_media, photo_media, stored_media
from ebl.media.infrastructure.tile_preparation import prepare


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
        patch(
            "ebl.media.infrastructure.tile_preparation.GridFsMediaRepresentationStore"
        ),
        patch(
            "ebl.media.infrastructure.tile_preparation.build_tiles",
            return_value=BuiltTiles(info, image_bytes("JPEG")),
        ),
        pytest.raises(ValueError, match="Original changed"),
    ):
        prepare(media_database, media.id, apply=True)
    assert MongoMediaTiles(media_database).collection.count_documents({}) == 0


def publish_tile(
    cache: MongoMediaTiles,
    key: str,
    generation: str,
    data: bytes,
) -> None:
    info = TileSet(8001, 5000, 1, 4001, 2500)
    digest = sha256(data).hexdigest()
    manifest = {
        "_id": key,
        "generation": generation,
        "info": attr.asdict(info),
        "hashes": dict.fromkeys(expected_images(info), digest),
    }
    manifest["fingerprint"] = fingerprint(manifest)
    cache.collection.insert_one(
        {"_id": f"{key}:{generation}:1:0:0", "generation": generation, "image": data}
    )
    cache.collection.replace_one({"_id": key}, manifest, upsert=True)


def test_gallery_cache_rechecks_generation_and_requested_hash(
    media_database: Database,
) -> None:
    cache = MongoMediaTiles(media_database)
    original = MediaRepresentation(
        "image/jpeg", 8001, 5000, 40_000_000, MediaChecksum(value="a" * 64)
    )
    media = photo_media(media_representations=MediaRepresentations(original))
    key = cache_key(media)
    assert key
    publish_tile(cache, key, "old", b"first")
    assert cache.tile(media, 1, 0, 0) == b"first"
    with patch.object(
        cache.collection, "find_one", wraps=cache.collection.find_one
    ) as find:
        assert cache.tile(media, 1, 0, 0) == b"first"
        assert find.call_count == 2
        projection = find.call_args_list[0].args[1]
        assert "hashes" not in projection
        assert projection["hashes.1:0:0"] == 1
    other = attr.evolve(original, width=9000)
    changed = attr.evolve(media, representations=MediaRepresentations(other))
    assert cache_key(changed) == key
    assert cache.tile(changed, 1, 0, 0) is None
    assert cache.tile(media, 1, 0, 0) == b"first"
    publish_tile(cache, key, "new", b"second")
    assert cache.tile(media, 1, 0, 0) == b"second"
    cache.collection.update_one({"_id": key}, {"$unset": {"hashes.1:0:0": ""}})
    assert cache.tile(media, 1, 0, 0) is None


def test_manifest_cache_is_bounded(media_database: Database) -> None:
    cache = MongoMediaTiles(media_database)
    first = ""
    for index in range(9):
        checksum = MediaChecksum(value=f"{index:064x}")
        original = MediaRepresentation("image/jpeg", 8001, 5000, 1000, checksum)
        media = photo_media(media_representations=MediaRepresentations(original))
        key = cache_key(media)
        assert key
        first = first or key
        publish_tile(cache, key, "ready", b"tile")
        assert cache.tile(media, 1, 0, 0) == b"tile"
    assert first not in cache._verified
    assert len(cache._verified) == 8

from typing import BinaryIO
from unittest.mock import patch

import pytest
from pymongo.database import Database

from ebl.media.application.media_stored import StoredMedia
from ebl.media.application.media_tiles import TileSet
from ebl.media.domain import MediaRepresentation, MediaRepresentations
from ebl.media.infrastructure.media_documents import stored_document
from ebl.media.infrastructure.mongo_media_tiles import MongoMediaTiles, cache_key
from ebl.media.infrastructure.photo_tiles import BuiltTiles, TileSink
from ebl.media.infrastructure.tile_integrity import expected_images
from ebl.media.infrastructure.tile_preparation import prepare
from ebl.media.infrastructure.tile_publication import TilePublication, reconcile
from ebl.tests.media.infrastructure.persistence_helpers import image_bytes
from ebl.tests.media.factories import checksum, photo_media, stored_media

INFO = TileSet(9000, 5000, 2, 4500, 2500)


@pytest.fixture
def active(media_database: Database) -> StoredMedia:
    original = MediaRepresentation("image/jpeg", 9000, 5000, 5000, checksum())
    stored = stored_media(
        photo_media(media_representations=MediaRepresentations(original))
    )
    media_database["media"].insert_one(stored_document(stored))
    return stored


def publication(database: Database, stored: StoredMedia) -> TilePublication:
    key = cache_key(stored.media)
    assert key
    return TilePublication(database, stored, key)


def build(
    source: BinaryIO, original: MediaRepresentation, emit: TileSink
) -> BuiltTiles:
    for suffix in expected_images(INFO):
        if suffix != "display":
            divisor, x, y = map(int, suffix.split(":"))
            tile = b"coarse" if divisor == 2 else b"edge" if x else b"left"
            emit(divisor, x, y, tile)
    return BuiltTiles(INFO, image_bytes("JPEG"))


def apply(database: Database, stored: StoredMedia) -> str:
    with (
        patch(
            "ebl.media.infrastructure.tile_preparation.GridFsMediaRepresentationStore"
        ),
        patch(
            "ebl.media.infrastructure.tile_preparation.build_tiles", side_effect=build
        ),
    ):
        return prepare(database, stored.media.id, apply=True)


def test_rebuild_incomplete_set_and_skip_only_complete_retry(
    media_database: Database, active: StoredMedia
) -> None:
    cache = MongoMediaTiles(media_database)
    assert apply(media_database, active).startswith("published 225 tiles")
    assert apply(media_database, active) == "already published"
    cache.collection.delete_one({"image": b"coarse"})
    assert apply(media_database, active).startswith("published 225 tiles")
    assert cache.tile(active.media, 2, 0, 0) == b"coarse"
    cache.collection.delete_one({"image": image_bytes("JPEG")})
    assert apply(media_database, active).startswith("published 225 tiles")
    assert cache.overview(active.media) == image_bytes("JPEG")
    assert cache.collection.count_documents({}) == 227


def test_recreation_after_verification_cannot_publish_empty_set(
    media_database: Database, active: StoredMedia
) -> None:
    cache = MongoMediaTiles(media_database)
    replacement = stored_media(active.media, "new")
    write = TilePublication.write

    def replace_before_display(job: TilePublication, suffix: str, image: bytes) -> None:
        if suffix == "display":
            media_database["media"].delete_one({"_id": str(active.media.id)})
            cache.discard(active.representations.original)
            media_database["media"].insert_one(stored_document(replacement))
        write(job, suffix, image)

    with (
        patch.object(TilePublication, "write", replace_before_display),
        pytest.raises(ValueError, match="Incomplete tile generation"),
    ):
        apply(media_database, active)
    assert cache.available([active.media]) == {}
    assert cache.collection.count_documents({}) == 0
    assert apply(media_database, replacement).startswith("published")
    assert cache.tile(active.media, 1, 1, 0) == b"edge"


def test_late_write_after_deletion_is_recoverable_without_touching_replacement(
    media_database: Database, active: StoredMedia
) -> None:
    cache = MongoMediaTiles(media_database)
    old = publication(media_database, active)
    old.start()
    old.write("1:0:0", b"first")
    assert reconcile(media_database, apply=True) == 0
    media_database["media"].delete_one({"_id": str(active.media.id)})
    cache.discard(active.representations.original)
    old.write("1:1:0", b"late")
    assert reconcile(media_database, apply=False) == 1
    assert cache.collection.count_documents({}) == 1
    media_database["media"].insert_one(
        stored_document(stored_media(active.media, "new"))
    )
    apply(media_database, active)
    assert reconcile(media_database, apply=True) == 1
    assert cache.collection.find_one({"image": b"late"}) is None
    assert cache.tile(active.media, 1, 1, 0) == b"edge"
    assert reconcile(media_database, apply=True) == 0
    media_database["media"].delete_one({"_id": str(active.media.id)})
    assert reconcile(media_database, apply=True) == 1
    assert cache.collection.count_documents({}) == 0


def test_old_workers_cannot_replace_or_abort_a_completed_publication(
    media_database: Database, active: StoredMedia
) -> None:
    old = publication(media_database, active)
    old.start()
    stale = publication(media_database, active)
    assert not stale.already_published()
    apply(media_database, active)
    with pytest.raises(ValueError, match="publication changed"):
        stale.start()
    for suffix in expected_images(INFO):
        if suffix != "display":
            old.write(suffix, b"old")
    with pytest.raises(ValueError, match="superseded"):
        old.publish(INFO, b"display")
    old.abort()
    assert MongoMediaTiles(media_database).tile(active.media, 1, 0, 0) == b"left"


def test_thumbnail_repair_is_bound_to_the_verified_generation(
    media_database: Database, active: StoredMedia
) -> None:
    cache = MongoMediaTiles(media_database)
    apply(media_database, active)
    key = cache_key(active.media)
    assert key
    pinned = cache.pin(active.media)
    assert "small" not in pinned.manifest
    original = cache.thumbnail(active.media)
    assert original
    assert cache.thumbnail_sizes([active.media]) == {str(active.media.id): (8, 6)}
    manifest = cache.collection.find_one({"_id": key})
    assert manifest
    with patch(
        "ebl.media.infrastructure.tile_preparation.GridFsMediaRepresentationStore"
    ):
        for invalid in (
            None,
            [{"image": b"bad"}],
            {**manifest["small"], "width": 9},
            {**manifest["small"], "image": b"bad"},
        ):
            cache.collection.update_one({"_id": key}, {"$set": {"small": invalid}})
            assert cache.thumbnail(active.media) is None
            if not isinstance(invalid, dict):
                assert cache.thumbnail_sizes([active.media]) == {}
            pinned.verify_current()
            assert prepare(media_database, active.media.id).startswith("dry run")
            assert cache.thumbnail(active.media) is None
            assert apply(media_database, active) == "published small thumbnail"
            assert cache.thumbnail(active.media) == original
            assert cache.collection.find_one({"_id": key}) == manifest

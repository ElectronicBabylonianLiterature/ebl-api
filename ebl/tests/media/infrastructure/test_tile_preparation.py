from typing import BinaryIO
from unittest.mock import patch

import attr
import pytest
from pymongo.database import Database

from ebl.media.application.media_stored import StoredMedia
from ebl.media.application.media_tiles import TileSet
from ebl.media.domain import MediaRepresentation, MediaRepresentations
from ebl.media.infrastructure import tile_preparation as worker
from ebl.media.infrastructure.media_documents import stored_document
from ebl.media.infrastructure.mongo_media_tiles import MongoMediaTiles, cache_key
from ebl.media.infrastructure.photo_tiles import BuiltTiles, TileSink
from ebl.media.infrastructure.tile_integrity import fingerprint
from ebl.media.infrastructure.tile_preparation import ensure_uploaded_photo_tiles
from ebl.media.infrastructure.tile_publication import TilePublication
from ebl.tests.media.infrastructure.persistence_helpers import image_bytes
from ebl.tests.media.factories import checksum, photo_media, stored_media


def photo(width: int) -> StoredMedia:
    original = MediaRepresentation("image/jpeg", width, 5000, 4000, checksum())
    return stored_media(
        photo_media(media_representations=MediaRepresentations(original))
    )


@pytest.fixture
def uploaded(media_database: Database) -> StoredMedia:
    stored = photo(8001)
    media_database["media"].insert_one(stored_document(stored))
    return stored


def build(
    source: BinaryIO, original: MediaRepresentation, emit: TileSink
) -> BuiltTiles:
    for x in range(16):
        for y in range(10):
            emit(1, x, y, b"native")
    return BuiltTiles(TileSet(8001, 5000, 1, 4001, 2500), image_bytes("JPEG"))


def test_small_upload_does_not_open_storage(media_database: Database) -> None:
    with patch.object(worker, "GridFsMediaRepresentationStore") as store:
        assert (
            ensure_uploaded_photo_tiles(media_database, photo(8000)) == "not required"
        )
        store.assert_not_called()


def test_retry_verifies_all_tiles_and_preserves_a_damaged_generation(
    media_database: Database, uploaded: StoredMedia
) -> None:
    cache = MongoMediaTiles(media_database)
    with (
        patch.object(worker, "GridFsMediaRepresentationStore") as store,
        patch.object(worker, "build_tiles", side_effect=build) as encode,
    ):
        result = ensure_uploaded_photo_tiles(media_database, uploaded)
        assert result.startswith("published 160 tiles")
        assert cache.tile(uploaded.media, 1, 15, 9) == b"native"
        assert cache.overview(uploaded.media) == image_bytes("JPEG")
        assert (
            ensure_uploaded_photo_tiles(media_database, uploaded) == "already published"
        )
        store.return_value.is_owned.return_value = False
        with pytest.raises(ValueError, match="owned"):
            ensure_uploaded_photo_tiles(media_database, uploaded)
        store.return_value.is_owned.return_value = True
        cache.collection.update_one({"image": b"native"}, {"$set": {"image": b"bad"}})
        before = list(cache.collection.find())
        with pytest.raises(ValueError, match="incomplete"):
            ensure_uploaded_photo_tiles(media_database, uploaded)
        assert list(cache.collection.find()) == before
        encode.assert_called_once()


def test_busy_reservation_is_not_taken_over(
    media_database: Database, uploaded: StoredMedia
) -> None:
    key = cache_key(uploaded.media)
    assert key
    concurrent = TilePublication(media_database, uploaded, key)
    concurrent.start()
    concurrent.write("1:0:0", b"busy")
    before = list(concurrent.collection.find())
    with (
        patch.object(worker, "GridFsMediaRepresentationStore"),
        patch.object(worker, "build_tiles") as encode,
        pytest.raises(ValueError, match="in progress"),
    ):
        ensure_uploaded_photo_tiles(media_database, uploaded)
    assert list(concurrent.collection.find()) == before
    encode.assert_not_called()


@pytest.mark.parametrize("failure", ["decode", "changed", "dimensions"])
def test_failed_build_withdraws_only_pending_tiles(
    media_database: Database, uploaded: StoredMedia, failure: str
) -> None:
    def interrupt(
        source: BinaryIO, original: MediaRepresentation, emit: TileSink
    ) -> BuiltTiles:
        emit(1, 0, 0, b"partial")
        if failure == "decode":
            raise ValueError("decode failure")
        if failure == "dimensions":
            return BuiltTiles(TileSet(400, 400, 1, 200, 200), image_bytes("JPEG"))
        media_database["media"].update_one({}, {"$set": {"caption": "revised"}})
        return BuiltTiles(TileSet(8001, 5000, 1, 4001, 2500), image_bytes("JPEG"))

    with patch.object(worker, "GridFsMediaRepresentationStore"):
        with (
            patch.object(worker, "build_tiles", side_effect=interrupt),
            pytest.raises(ValueError, match="decode failure|changed|frame"),
        ):
            ensure_uploaded_photo_tiles(media_database, uploaded)
        assert media_database["mediaTiles"].count_documents({}) == 0
        with patch.object(worker, "build_tiles", side_effect=build) as encode:
            if failure == "changed":
                with pytest.raises(ValueError, match="changed"):
                    ensure_uploaded_photo_tiles(media_database, uploaded)
                encode.assert_not_called()
            else:
                ensure_uploaded_photo_tiles(media_database, uploaded)
                assert MongoMediaTiles(media_database).overview(
                    uploaded.media
                ) == image_bytes("JPEG")


@pytest.mark.parametrize("automatic", [False, True])
def test_lost_publish_acknowledgement_preserves_ready_generation(
    media_database: Database, uploaded: StoredMedia, automatic: bool
) -> None:
    publish = TilePublication.publish

    def uncertain(job: TilePublication, info: TileSet, overview: bytes) -> None:
        publish(job, info, overview)
        raise OSError("acknowledgement lost")

    with (
        patch.object(worker, "GridFsMediaRepresentationStore"),
        patch.object(worker, "build_tiles", side_effect=build) as encode,
    ):
        with (
            patch.object(TilePublication, "publish", uncertain),
            pytest.raises(OSError, match="lost"),
        ):
            if automatic:
                ensure_uploaded_photo_tiles(media_database, uploaded)
            else:
                worker.prepare(media_database, uploaded.media.id, apply=True)
        assert (
            ensure_uploaded_photo_tiles(media_database, uploaded) == "already published"
        )
        encode.assert_called_once()


def test_only_explicit_repair_replaces_verified_but_mismatched_frame(
    media_database: Database, uploaded: StoredMedia
) -> None:
    key = cache_key(uploaded.media)
    assert key
    old = TilePublication(media_database, uploaded, key)
    old.start()
    old.write("1:0:0", b"wrong")
    info = TileSet(400, 400, 1, 200, 200)
    with pytest.raises(ValueError, match="Incomplete tile generation"):
        old.publish(info, b"display")
    # Simulate an existing publication from before frame validation.
    manifest = {
        "_id": key,
        "generation": old.version.generation,
        "info": attr.asdict(info),
        "hashes": old.hashes,
    }
    manifest["fingerprint"] = fingerprint(manifest)
    old.collection.replace_one({"_id": key}, manifest)
    cache = MongoMediaTiles(media_database)
    assert not cache.available([uploaded.media])
    assert cache.overview(uploaded.media) is None
    assert cache.tile(uploaded.media, 1, 0, 0) is None
    with pytest.raises(ValueError, match="Rebuild"):
        cache.pin(uploaded.media)
    with (
        patch.object(worker, "GridFsMediaRepresentationStore"),
        patch.object(worker, "build_tiles", side_effect=build) as encode,
    ):
        with pytest.raises(ValueError, match="incomplete"):
            ensure_uploaded_photo_tiles(media_database, uploaded)
        encode.assert_not_called()
        assert old.collection.find_one({"image": b"wrong"})
        worker.prepare(media_database, uploaded.media.id, apply=True)
        assert (
            ensure_uploaded_photo_tiles(media_database, uploaded) == "already published"
        )
        encode.assert_called_once()


def test_simultaneous_reservation_never_aborts_the_winner(
    media_database: Database, uploaded: StoredMedia
) -> None:
    from pymongo.errors import DuplicateKeyError

    start = TilePublication.start
    key = cache_key(uploaded.media)
    assert key
    winner = TilePublication(media_database, uploaded, key)

    def start_second(job: TilePublication) -> None:
        start(winner)
        winner.write("1:0:0", b"busy")
        start(job)

    with (
        patch.object(worker, "GridFsMediaRepresentationStore"),
        patch.object(worker, "build_tiles") as encode,
        patch.object(TilePublication, "start", start_second),
        pytest.raises(DuplicateKeyError),
    ):
        ensure_uploaded_photo_tiles(media_database, uploaded)
    encode.assert_not_called()
    assert winner.collection.find_one({"_id": key}) == {
        "_id": key,
        "generation": winner.version.generation,
    }
    assert winner.collection.find_one({"image": b"busy"})

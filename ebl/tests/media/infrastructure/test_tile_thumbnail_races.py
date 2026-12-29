from unittest.mock import patch

import pytest
from pymongo.database import Database

from ebl.media.application.media_stored import StoredMedia
from ebl.media.infrastructure.media_documents import stored_document
from ebl.media.infrastructure.mongo_media_tiles import MongoMediaTiles, cache_key
from ebl.media.infrastructure.tile_publication import TilePublication
from ebl.tests.media.factories import stored_media
from ebl.tests.media.infrastructure.persistence_helpers import image_bytes
from ebl.tests.media.infrastructure.test_mongo_media_tiles import publish_tile
from ebl.tests.media.infrastructure.test_tile_preparation import photo


@pytest.fixture
def owner(media_database: Database) -> StoredMedia:
    stored = photo(8001)
    media_database["media"].insert_one(stored_document(stored))
    return stored


@pytest.fixture
def repair(media_database: Database, owner: StoredMedia) -> TilePublication:
    key = cache_key(owner.media)
    assert key
    cache = MongoMediaTiles(media_database)
    overview = image_bytes("JPEG")
    publish_tile(cache, key, "first", overview)
    cache.collection.insert_one(
        {"_id": f"{key}:first:display", "generation": "first", "image": overview}
    )
    return TilePublication(media_database, owner, key)


def test_repair_rejects_republication_before_pin(
    repair: TilePublication, owner: StoredMedia
) -> None:
    key = repair.version.key
    publish_tile(repair.tiles, key, "second", b"replacement")
    replacement = repair.tiles.pin(owner.media)
    with pytest.raises(ValueError, match="changed during verification"):
        repair.repair_thumbnail(owner.media, apply=True)
    assert repair.collection.find_one({"_id": key}) == replacement.manifest


@pytest.mark.parametrize("field", ["generation", "fingerprint"])
def test_repair_checks_manifest_identity_at_write(
    repair: TilePublication, owner: StoredMedia, field: str
) -> None:
    identity = {"_id": repair.version.key}
    verify = repair.verify_current

    def supersede_after_verification() -> None:
        verify()
        repair.collection.update_one(identity, {"$set": {field: "superseded"}})

    with (
        patch.object(repair, "verify_current", supersede_after_verification),
        pytest.raises(ValueError, match="Tile publication superseded"),
    ):
        repair.repair_thumbnail(owner.media, apply=True)
    assert repair.previous
    expected = {**repair.previous, field: "superseded"}
    assert repair.collection.find_one(identity) == expected


def test_repair_rejects_same_checksum_under_replacement_storage_handle(
    media_database: Database, repair: TilePublication, owner: StoredMedia
) -> None:
    replacement = stored_media(owner.media, "replacement")
    assert cache_key(replacement.media) == repair.version.key
    assert replacement.representations.original != repair.handle
    media_database["media"].replace_one(
        {"_id": str(owner.media.id)}, stored_document(replacement)
    )
    with pytest.raises(ValueError, match="Original changed during preparation"):
        repair.repair_thumbnail(owner.media, apply=True)
    assert repair.collection.find_one({"_id": repair.version.key}) == repair.previous

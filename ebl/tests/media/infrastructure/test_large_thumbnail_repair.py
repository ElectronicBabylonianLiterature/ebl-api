from io import BytesIO
from unittest.mock import patch

import pytest
from PIL import Image

from ebl.errors import ConflictError
from ebl.media.application.media_stored import ThumbnailRepresentationWriteRequest
from ebl.media.domain import ThumbnailSize
from ebl.media.infrastructure.media_documents import handle_document
from ebl.media.infrastructure.mongo_media_repository import MongoMediaRepository
from ebl.media.infrastructure.mongo_media_tiles import MongoMediaTiles
from ebl.media.infrastructure.owned_photo_migration import OwnedPhotoMigration
from ebl.media.infrastructure.tile_preparation import prepare
from ebl.tests.media.factories import media_id
from ebl.tests.media.infrastructure.persistence_helpers import (
    image_bytes,
    image_representation,
)
from ebl.tests.media.infrastructure.test_owned_photo_migration import seed


@pytest.mark.parametrize("existing", [True, False])
def test_large_photo_with_damaged_stored_thumbnail(
    migration: OwnedPhotoMigration, existing: bool
) -> None:
    db = migration.database
    with Image.new("L", (8001, 5000)) as source, BytesIO() as data:
        source.save(data, format="JPEG")
        seed(migration, data.getvalue(), 8001, 5000)
    migration.migrate(media_id(), apply=True)
    small = migration.store.write_thumbnail(
        ThumbnailRepresentationWriteRequest(
            media_id(),
            BytesIO(image_bytes()),
            image_representation(),
            ThumbnailSize.SMALL,
        )
    )
    db.media.update_one(
        {}, {"$set": {"representations.thumbnails.small": handle_document(small)}}
    )
    before = migration.repository.find_stored_by_id(media_id())
    assert before
    tiles = MongoMediaTiles(db)
    if existing:
        prepare(db, media_id(), apply=True)
    previous = tiles.pin(before.media) if existing else None
    record = db.mediaFiles.find_one({"_id": small.value})
    assert record
    db["media.chunks"].delete_many({"files_id": record["fileId"]})
    assert "build_media_tiles" in migration.migrate(media_id())
    assert "replace damaged stored thumbnail" in prepare(db, media_id())
    assert migration.repository.find_stored_by_id(media_id()) == before
    if existing:
        publish = MongoMediaRepository.publish_owned_photo

        def race(repository, expected, replacement):
            with patch.object(MongoMediaRepository, "publish_owned_photo", publish):
                assert "replaced damaged" in prepare(db, media_id(), apply=True)
            publish(repository, expected, replacement)

        with (
            patch.object(MongoMediaRepository, "publish_owned_photo", race),
            pytest.raises(ConflictError),
        ):
            prepare(db, media_id(), apply=True)
        assert db["media.files"].count_documents({}) == 3
    else:
        assert "replaced damaged" in prepare(db, media_id(), apply=True)
    if previous:
        previous.verify_current()
    after = migration.repository.find_stored_by_id(media_id())
    assert after and after.representations.original == before.representations.original
    repaired = after.representations.thumbnail(ThumbnailSize.SMALL)
    assert repaired and repaired != small and not migration.damaged_thumbnail(after)
    assert (repaired.representation.width, repaired.representation.height) == (240, 150)
    assert prepare(db, media_id(), apply=True) == "already published"

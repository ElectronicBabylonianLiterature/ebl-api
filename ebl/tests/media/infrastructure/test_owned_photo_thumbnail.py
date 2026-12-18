from io import BytesIO
from unittest.mock import patch

import pytest
from PIL import Image

from ebl.errors import ConflictError
from ebl.media.application import media_runtime
from ebl.media.application.media_stored import ThumbnailRepresentationWriteRequest
from ebl.media.application.media_summary_dtos import MediaSummaryDto
from ebl.media.domain import ThumbnailSize
from ebl.media.infrastructure.media_documents import handle_document
from ebl.media.infrastructure.owned_photo_migration import OwnedPhotoMigration
from ebl.tests.media.factories import media_id
from ebl.tests.media.infrastructure.persistence_helpers import (
    image_bytes,
    image_representation,
)
from ebl.tests.media.infrastructure.test_owned_photo_migration import seed


@pytest.mark.parametrize("concurrent", [False, True])
def test_repair_only_missing_thumbnail(
    migration: OwnedPhotoMigration, concurrent: bool
):
    output = BytesIO()
    exif = Image.Exif()
    exif[274] = 6
    with Image.new("RGB", (800, 400)) as image:
        image.save(output, "JPEG", exif=exif)
    seed(migration, output.getvalue(), 800, 400)
    migration.migrate(media_id(), apply=True)
    before = migration.repository.find_stored_by_id(media_id())
    assert before
    small = before.representations.thumbnail(ThumbnailSize.SMALL)
    assert small
    medium = migration.store.write_thumbnail(
        ThumbnailRepresentationWriteRequest(
            media_id(),
            BytesIO(image_bytes()),
            image_representation(),
            ThumbnailSize.MEDIUM,
        )
    )
    db = migration.database
    db.media.update_one(
        {"_id": str(media_id())},
        {"$set": {"representations.thumbnails": {"medium": handle_document(medium)}}},
    )
    migration.store.delete_representation(small)
    assert migration.migrate(media_id()) == "dry run, verified"
    assert db["media.files"].count_documents({}) == 3

    if concurrent:
        publish = migration.repository.publish_owned_photo

        def race(expected, replacement):
            OwnedPhotoMigration(db).migrate(media_id(), apply=True)
            publish(expected, replacement)

        with (
            patch.object(migration.repository, "publish_owned_photo", race),
            pytest.raises(ConflictError),
        ):
            migration.migrate(media_id(), apply=True)
    else:
        migration.migrate(media_id(), apply=True)
    assert migration.migrate(media_id(), apply=True) == "already owned and verified"
    assert db["media.files"].count_documents({}) == 4
    after = migration.repository.find_stored_by_id(media_id())
    assert after
    assert after.representations.original == before.representations.original
    assert after.representations.display == before.representations.display
    assert after.representations.thumbnail(ThumbnailSize.MEDIUM) == medium
    fragment = after.media.associations[0].fragment_id
    primary = MediaSummaryDto.of(fragment, [after.media]).primary
    assert primary and primary.thumbnail
    assert (primary.thumbnail.width, primary.thumbnail.height) == (120, 240)


@pytest.mark.parametrize("damage", ["registry", "chunks"])
def test_missing_thumbnail_is_repaired(migration: OwnedPhotoMigration, damage: str):
    seed(migration, image_bytes())
    migration.migrate(media_id(), apply=True)
    before = migration.repository.find_stored_by_id(media_id())
    assert before
    small = before.representations.thumbnail(ThumbnailSize.SMALL)
    assert small
    record = migration.database.mediaFiles.find_one({"_id": small.value})
    assert record
    if damage == "registry":
        migration.database.mediaFiles.delete_one({"_id": small.value})
    else:
        migration.database["media.chunks"].delete_many({"files_id": record["fileId"]})
    migration.migrate(media_id(), apply=True)
    after = migration.repository.find_stored_by_id(media_id())
    assert after
    refreshed = after.representations.thumbnail(ThumbnailSize.SMALL)
    assert refreshed and refreshed != small
    assert migration.migrate(media_id(), apply=True) == "already owned and verified"


def test_archive_reports_original_above_annotation_limit(
    migration: OwnedPhotoMigration,
) -> None:
    seed(migration, image_bytes())
    with patch.object(media_runtime, "MAX_SOURCE_BYTES", len(image_bytes()) - 1):
        for apply in (False, True, True):
            assert "Tag Signs unavailable" in migration.migrate(media_id(), apply=apply)
        stored = migration.repository.find_stored_by_id(media_id())
        assert stored and migration.store.is_owned(stored.representations.original)
    assert migration.migrate(media_id()) == "already owned and verified"

from io import BytesIO

import attr
import pytest
from pymongo.database import Database

from ebl.errors import ConflictError
from ebl.media.application.media_store import MediaRepresentationStore
from ebl.media.application.media_stored import (
    DisplayRepresentationWriteRequest,
    OriginalRepresentationWriteRequest,
    StoredMedia,
    StoredMediaRepresentations,
)
from ebl.media.domain import MediaRepresentations
from ebl.media.infrastructure.grid_fs_media_representation_store import (
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.mongo_media_repository import MongoMediaRepository
from ebl.tests.media.factories import (
    SECOND_PHOTO_MEDIA_ID,
    checksum,
    media_id,
    original_representation,
    photo_media,
    stored_media,
)
from ebl.tests.media.in_memory_representation_store import InMemoryRepresentationStore
from ebl.tests.media.infrastructure.persistence_helpers import (
    image_bytes,
    image_representation,
)


def display_request() -> DisplayRepresentationWriteRequest:
    return DisplayRepresentationWriteRequest(
        media_id(),
        BytesIO(image_bytes()),
        image_representation(),
        source_checksum=checksum(),
    )


def test_store_defaults_offer_no_proof_of_ownership_or_source() -> None:
    store = InMemoryRepresentationStore()
    handle = store.write_display(display_request())
    assert MediaRepresentationStore.display_source(store, handle) is None
    assert not MediaRepresentationStore.is_owned(store, handle)


def test_display_source_requires_the_exact_registered_handle(
    representation_store: GridFsMediaRepresentationStore,
) -> None:
    display = representation_store.write_display(display_request())
    forged = attr.evolve(display, media_id=media_id(SECOND_PHOTO_MEDIA_ID))
    assert representation_store.display_source(display) == checksum().value
    assert representation_store.display_source(forged) is None


def test_binding_after_tombstone_blocks_retirement_and_preserves_bytes(
    media_database: Database,
    mongo_media_repository: MongoMediaRepository,
    representation_store: GridFsMediaRepresentationStore,
) -> None:
    original = image_representation()
    handle = representation_store.write_original(
        OriginalRepresentationWriteRequest(media_id(), BytesIO(image_bytes()), original)
    )
    photo = photo_media(media_representations=MediaRepresentations(original))
    stored = StoredMedia(photo, StoredMediaRepresentations(handle))
    mongo_media_repository.create(stored)
    tombstone = mongo_media_repository.delete(photo.id)
    assert tombstone is not None and tombstone.deletion_token is not None
    media_database["annotations"].insert_one(
        {"fragmentNumber": "K.1", "mediaId": str(photo.id), "annotations": []}
    )

    with pytest.raises(ConflictError, match="bound annotations"):
        representation_store.delete_representation(handle)
    assert representation_store.is_owned(handle)
    with representation_store.open_representation(handle).content as stream:
        assert stream.read() == image_bytes()


def test_storage_migration_rejects_changed_identity_or_checksum(
    mongo_media_repository: MongoMediaRepository,
) -> None:
    original = original_representation()
    changed = attr.evolve(original, checksum=checksum(value="b" * 64))
    photo = photo_media(media_representations=MediaRepresentations(original))
    expected = stored_media(photo)
    mongo_media_repository.create(expected)
    for replacement in (
        photo_media(
            media_id_=SECOND_PHOTO_MEDIA_ID,
            media_representations=MediaRepresentations(original),
        ),
        photo_media(media_representations=MediaRepresentations(changed)),
    ):
        with pytest.raises(ValueError, match="identity or content"):
            mongo_media_repository.publish_owned_photo(
                expected, stored_media(replacement, "migrated")
            )
    assert mongo_media_repository.find_stored_by_id(expected.media.id) == expected

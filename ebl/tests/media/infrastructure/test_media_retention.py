from io import BytesIO
from unittest.mock import patch

import attr
import pytest
from pymongo.database import Database

from ebl.common.domain.scopes import Scope
from ebl.errors import ConflictError
from ebl.media.application.media_stored import (
    OriginalRepresentationWriteRequest,
    StoredMedia,
    StoredMediaRepresentations,
)
from ebl.media.domain import MediaRepresentations
from ebl.media.infrastructure.grid_fs_media_representation_store import (
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.mongo_media_repository import MongoMediaRepository
from ebl.mongo_transaction import run_in_transaction
from ebl.tests.media.factories import (
    association,
    copy_media,
    media_id,
    photo_media,
    stored_media,
)
from ebl.tests.media.infrastructure.persistence_helpers import (
    image_bytes,
    image_representation,
)
from ebl.transliteration.domain.museum_number import MuseumNumber


def bind(database: Database):
    def save(session):
        database.media.update_one(
            {"_id": str(media_id())}, {"$inc": {"annotationFence": 1}}, session=session
        )
        database.annotations.insert_one(
            {"fragmentNumber": "K.1", "mediaId": str(media_id()), "annotations": []},
            session=session,
        )

    run_in_transaction(database.client, save)


def test_bound_photo_cannot_be_removed_or_replaced(
    media_database: Database,
    mongo_media_repository: MongoMediaRepository,
    representation_store: GridFsMediaRepresentationStore,
):
    repository = mongo_media_repository
    store = representation_store
    rep = image_representation()
    handle = store.write_original(
        OriginalRepresentationWriteRequest(media_id(), BytesIO(image_bytes()), rep)
    )
    photo = photo_media(media_representations=MediaRepresentations(rep))
    stored = StoredMedia(photo, StoredMediaRepresentations(handle))
    other = stored_media(copy_media())
    repository.create(stored)
    repository.create(other)
    bind(media_database)
    with pytest.raises(ConflictError, match="bound"):
        repository.delete(media_id())
    with pytest.raises(ConflictError, match="bound"):
        repository.replace_many(
            (
                attr.evolve(
                    other, media=attr.evolve(other.media, caption="rolled back")
                ),
                stored_media(photo, "different"),
            )
        )
    assert repository.find_stored_by_id(other.media.id) == other
    with pytest.raises(ConflictError, match="bound"):
        repository.replace(
            attr.evolve(
                stored,
                media=attr.evolve(
                    photo, associations=(association(fragment_id="K.2"),)
                ),
            )
        )
    assert repository.find_stored_by_id(media_id()) == stored
    repository.set_primary(MuseumNumber.of("K.1"), other.media.id)
    store.delete_representation(handle)
    assert store.is_owned(handle)
    with store.open_representation(handle).content as stream:
        assert stream.read() == image_bytes()


def test_binding_during_replacement_retried_on_new_snapshot(
    media_database: Database, mongo_media_repository: MongoMediaRepository
):
    repository = mongo_media_repository
    original = stored_media()
    repository.create(original)
    replace = repository._collection.find_one_and_replace
    attempts = 0

    def concurrent_binding(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            bind(media_database)
        return replace(*args, **kwargs)

    with (
        patch.object(
            repository._collection, "find_one_and_replace", concurrent_binding
        ),
        pytest.raises(ConflictError, match="bound"),
    ):
        repository.replace(stored_media(handle_prefix="next"))
    assert attempts >= 2
    assert repository.find_stored_by_id(media_id()) == original
    assert media_database.annotations.count_documents({}) == 1


def test_stale_writer_cannot_publish_retired_handle(
    mongo_media_repository: MongoMediaRepository,
    representation_store: GridFsMediaRepresentationStore,
):
    rep = image_representation()
    handle = representation_store.write_original(
        OriginalRepresentationWriteRequest(media_id(), BytesIO(image_bytes()), rep)
    )
    photo = photo_media(media_representations=MediaRepresentations(rep))
    stored = StoredMedia(photo, StoredMediaRepresentations(handle))
    representation_store.delete_representation(handle)
    with pytest.raises(ConflictError, match="retired"):
        mongo_media_repository.create(stored)
    assert mongo_media_repository.find_stored_by_id(media_id()) is None


@pytest.mark.parametrize("delete", [False, True])
def test_legacy_blocks_persist_in_mongo(
    mongo_media_repository: MongoMediaRepository,
    delete: bool,
) -> None:

    repo = mongo_media_repository
    photo = attr.evolve(photo_media(), authorized_scopes=(Scope.READ_ARNAUD_MEDIA,))
    repo.create(stored_media(photo))
    numbers = [MuseumNumber.of("K.1"), MuseumNumber.of("K.2")]
    assert not repo.blocked_legacy_photos(numbers)
    if delete:
        removed = repo.delete(photo.id)
        assert removed
        assert repo.blocked_legacy_photos(numbers) == {"K.1"}
        repo.finish_delete(removed)
    else:
        shifted = attr.evolve(photo, associations=(association(fragment_id="K.2"),))
        repo.replace(stored_media(shifted))
    assert repo.blocked_legacy_photos(numbers) == {"K.1"}

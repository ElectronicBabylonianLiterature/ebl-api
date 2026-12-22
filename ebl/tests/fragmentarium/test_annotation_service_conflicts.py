from unittest.mock import Mock, patch

import attr
import pytest
from gridfs.errors import CorruptGridFile

from ebl.errors import ConflictError, DataError
from ebl.fragmentarium.application.annotation_images import AnnotationImages
from ebl.fragmentarium.application.annotation_target import (
    STALE,
    AnnotationForbidden,
    AnnotationTarget,
    require_ready,
)
from ebl.fragmentarium.application.annotation_validation import revision_of, text_of
from ebl.fragmentarium.application.annotations_repository import AnnotationsRepository
from ebl.fragmentarium.application.annotations_service import AnnotationsService
from ebl.fragmentarium.domain.annotation import Annotations
from ebl.media.application.media_errors import StoredRepresentationMissingError
from ebl.media.application.media_runtime import MAX_SOURCE_BYTES, MediaRuntime
from ebl.media.application.media_tiles import revision_for
from ebl.media.domain import MediaRepresentations
from ebl.tests.media.factories import original_representation, photo_media, stored_media
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.users.domain.user import Guest, User

NUMBER = MuseumNumber.of("K.1")
PHOTO = stored_media()
TARGET = AnnotationTarget(NUMBER, PHOTO.media.id, revision_for(PHOTO.media))


@pytest.fixture
def repository() -> Mock:
    repository = Mock(spec=AnnotationsRepository)
    repository.fragment.return_value = {}
    repository.current.return_value = None
    return repository


@pytest.fixture
def service(repository: Mock) -> AnnotationsService:
    runtime = Mock(spec=MediaRuntime, service=Mock(), tiles=None)
    runtime.service.get_stored_fragment_media.return_value = PHOTO
    runtime.annotation_ready.return_value = True
    return AnnotationsService(repository, runtime, Mock(), Mock())


def test_missing_revision_is_a_data_error() -> None:
    with pytest.raises(DataError, match="original revision"):
        AnnotationTarget.parse(NUMBER, str(PHOTO.media.id), "")


def test_oversized_original_rejected_before_tile_lookup() -> None:
    original = attr.evolve(original_representation(), file_size=MAX_SOURCE_BYTES + 1)
    photo = photo_media(media_representations=MediaRepresentations(original))
    runtime = Mock(spec=MediaRuntime, tiles=Mock())
    with pytest.raises(ConflictError, match="original exceeds"):
        require_ready(runtime, stored_media(photo))
    runtime.tiles.available.assert_not_called()
    runtime.annotation_ready.assert_not_called()


def test_missing_scope_prevents_fragment_lookup(
    service: AnnotationsService, repository: Mock
) -> None:
    with pytest.raises(AnnotationForbidden):
        service.find(TARGET, Guest())
    repository.fragment.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    [
        StoredRepresentationMissingError(PHOTO.representations.original),
        CorruptGridFile("damaged chunk"),
        ValueError("invalid pixels"),
    ],
)
def test_detection_storage_conflict_preserves_cause(
    service: AnnotationsService, user: User, failure: Exception
) -> None:
    with (
        patch.object(AnnotationImages, "generate", side_effect=failure),
        pytest.raises(ConflictError, match="Verify photo storage") as raised,
    ):
        service.find(TARGET, user, generate=True)
    assert raised.value.__cause__ is failure


def test_detection_discards_predictions_after_concurrent_save(
    service: AnnotationsService, repository: Mock, user: User
) -> None:
    repository.current.return_value = {"annotations": [], "annotationRevision": 1}

    def save_during_detection(number: MuseumNumber, photo: object) -> Annotations:
        repository.current.return_value = {"annotations": [], "annotationRevision": 2}
        return Annotations(number)

    with (
        patch.object(
            AnnotationImages, "generate", side_effect=save_during_detection
        ) as generate,
        pytest.raises(ConflictError) as raised,
    ):
        service.find(TARGET, user, generate=True)
    generate.assert_called_once_with(NUMBER, PHOTO)
    assert str(raised.value) == STALE
    repository.publish.assert_not_called()


def test_clear_cannot_overwrite_duplicate_stored_ids(
    service: AnnotationsService, repository: Mock, user: User
) -> None:
    repository.current.return_value = {
        "annotations": [{"data": {"id": "duplicated", "path": []}} for _ in range(2)],
        "annotationRevision": 2,
    }
    with pytest.raises(ConflictError, match="Duplicate stored IDs"):
        service.update(TARGET, user, 2, [], revision_of(text_of({})))
    repository.publish.assert_not_called()

from unittest.mock import MagicMock, Mock, call, patch

import pytest
from pymongo.client_session import ClientSession
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError, OperationFailure

from ebl.changelog import Changelog
from ebl.errors import ConflictError, NotFoundError
from ebl.fragmentarium.application.annotation_target import (
    HISTORICAL,
    STALE,
    AnnotationTarget,
)
from ebl.fragmentarium.application.annotations_repository import AnnotationSnapshot
from ebl.fragmentarium.application.cropped_sign_image import Base64, CroppedSignImage
from ebl.fragmentarium.infrastructure import mongo_annotation_publication
from ebl.fragmentarium.infrastructure.mongo_annotation_publication import (
    CROPS,
    AnnotationPublication,
)
from ebl.fragmentarium.infrastructure.mongo_annotation_reads import (
    COLLECTION,
    current,
    fragment,
)
from ebl.media.infrastructure.media_documents import stored_document
from ebl.tests.media.factories import DEFAULT_MEDIA_ID, stored_media
from ebl.transliteration.domain.museum_number import MuseumNumber

NUMBER = MuseumNumber.of("K.1")
TARGET = AnnotationTarget.parse(NUMBER, DEFAULT_MEDIA_ID, "a" * 64)
BINDING = {
    "_id": "record",
    "mediaId": DEFAULT_MEDIA_ID,
    "revision": TARGET.revision,
    "annotationRevision": 1,
    "frame": "upright-percent-v1",
}


@pytest.fixture
def mongo() -> MagicMock:
    database = MagicMock(spec=Database)
    collections = {name: Mock() for name in (COLLECTION, CROPS, "media", "fragments")}
    database.__getitem__.side_effect = collections.__getitem__
    database["media"].find_one_and_update.return_value = stored_document(stored_media())
    database["fragments"].find_one_and_update.return_value = {"_id": str(NUMBER)}
    database[COLLECTION].find.return_value = []
    return database


def publication(
    changelog: Mock,
    crops: tuple[CroppedSignImage, ...] = (),
    previous: dict | None = None,
) -> AnnotationPublication:
    snapshot = AnnotationSnapshot(
        TARGET, stored_media(), {"_id": str(NUMBER)}, previous
    )
    document = {
        **TARGET.key,
        "revision": TARGET.revision,
        "annotationRevision": snapshot.version + 1,
        "frame": "upright-percent-v1",
        "annotations": [{"croppedSign": {"imageId": crop.image_id}} for crop in crops],
    }
    return AnnotationPublication(snapshot, document, crops, changelog, {})


@pytest.mark.parametrize(("batch_count", "image_length"), [(128, 4), (2, 4 * 1024**2)])
def test_crop_batch_flushes_at_limit_and_keeps_remainder_in_transaction(
    mongo: MagicMock, batch_count: int, image_length: int
) -> None:
    session = Mock(spec=ClientSession)
    changelog = Mock(spec=Changelog)
    image = Base64("A" * image_length)
    batch = tuple(
        CroppedSignImage(str(index), image, NUMBER) for index in range(batch_count)
    )
    crops = batch + (
        CroppedSignImage("first", Base64("AAAA"), NUMBER),
        CroppedSignImage("second", Base64("BBBB"), NUMBER),
    )
    mongo[CROPS].count_documents.return_value = len(crops)
    save = publication(changelog, crops)

    save.commit(mongo, session)

    expected = [
        {**TARGET.crop_key, "_id": crop.image_id, "image": crop.image} for crop in crops
    ]
    assert mongo[CROPS].insert_many.call_args_list == [
        call(expected[:batch_count], session=session),
        call(expected[batch_count:], session=session),
    ]
    mongo[COLLECTION].insert_one.assert_called_once_with(save.document, session=session)
    assert changelog.create.call_args.kwargs["session"] is session


def test_lost_revision_aborts_before_logging_or_retiring_crops(
    mongo: MagicMock,
) -> None:
    session = Mock(spec=ClientSession)
    changelog = Mock(spec=Changelog)
    previous = {
        **BINDING,
        **TARGET.key,
        "annotations": [{"croppedSign": {"imageId": "retired"}}],
    }
    mongo[COLLECTION].find.return_value = [BINDING]
    mongo[COLLECTION].find_one.return_value = previous
    mongo[COLLECTION].replace_one.return_value.matched_count = 0
    save = publication(changelog, previous=previous)

    with pytest.raises(ConflictError) as error:
        save.commit(mongo, session)

    assert str(error.value) == STALE
    mongo[COLLECTION].replace_one.assert_called_once_with(
        {
            **TARGET.key,
            "_id": "record",
            "revision": TARGET.revision,
            "annotationRevision": 1,
        },
        save.document,
        session=session,
    )
    changelog.create.assert_not_called()
    mongo[CROPS].delete_many.assert_not_called()


def test_missing_crop_stops_publication_before_write(mongo: MagicMock) -> None:
    session = Mock(spec=ClientSession)
    changelog = Mock(spec=Changelog)
    crop = CroppedSignImage("new", Base64("AAAA"), NUMBER)
    mongo[CROPS].count_documents.return_value = 0

    with pytest.raises(ConflictError, match="Crops missing"):
        publication(changelog, (crop,)).commit(mongo, session)

    mongo[CROPS].count_documents.assert_called_once_with(
        {**TARGET.crop_key, "_id": {"$in": ["new"]}}, session=session
    )
    mongo[COLLECTION].insert_one.assert_not_called()
    changelog.create.assert_not_called()


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (DuplicateKeyError("duplicate"), STALE),
        (
            OperationFailure(
                "lost acknowledgement",
                details={"errorLabels": ["UnknownTransactionCommitResult"]},
            ),
            "Save result unknown. Reload before retrying.",
        ),
    ],
)
def test_transaction_conflicts_preserve_cause(
    mongo: MagicMock, failure: OperationFailure, message: str
) -> None:
    with patch.object(
        mongo_annotation_publication, "run_in_transaction", side_effect=failure
    ):
        with pytest.raises(ConflictError) as error:
            publication(Mock(spec=Changelog)).publish(mongo)
    assert str(error.value) == message
    assert error.value.__cause__ is failure


def test_unrelated_database_failure_propagates(mongo: MagicMock) -> None:
    failure = OperationFailure("access denied")
    with patch.object(
        mongo_annotation_publication, "run_in_transaction", side_effect=failure
    ):
        with pytest.raises(OperationFailure) as error:
            publication(Mock(spec=Changelog)).publish(mongo)
    assert error.value is failure


def test_missing_fragment_reports_number(mongo: MagicMock) -> None:
    mongo["fragments"].find_one.return_value = None
    with pytest.raises(NotFoundError, match=r"Fragment K\.1 not found"):
        fragment(mongo, NUMBER)


@pytest.mark.parametrize("field", ["mediaId", "revision", "frame"])
def test_partial_binding_requires_review(mongo: MagicMock, field: str) -> None:
    mongo[COLLECTION].find.return_value = [
        {key: value for key, value in BINDING.items() if key != field}
    ]
    with pytest.raises(ConflictError) as error:
        current(mongo, TARGET)
    assert str(error.value) == HISTORICAL
    mongo[COLLECTION].find_one.assert_not_called()


def test_historical_review_requires_an_existing_record(mongo: MagicMock) -> None:
    assert current(mongo, TARGET) is None
    with pytest.raises(ConflictError) as error:
        current(mongo, TARGET, historical=True)
    assert str(error.value) == HISTORICAL


@pytest.mark.parametrize("result", [None, {**BINDING, "annotationRevision": 2}])
def test_document_removed_or_changed_after_selection_is_stale(
    mongo: MagicMock, result: dict | None
) -> None:
    session = Mock(spec=ClientSession)
    mongo[COLLECTION].find.return_value = [BINDING]
    mongo[COLLECTION].find_one.return_value = result
    with pytest.raises(ConflictError) as error:
        current(mongo, TARGET, session=session)
    assert str(error.value) == STALE
    mongo[COLLECTION].find_one.assert_called_once_with(
        {"_id": "record"}, session=session
    )

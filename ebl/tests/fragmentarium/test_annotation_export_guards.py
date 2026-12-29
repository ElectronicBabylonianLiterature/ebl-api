from dataclasses import replace
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from ebl.context import Context
from ebl.errors import ConflictError
from ebl.fragmentarium import retrieve_annotations
from ebl.fragmentarium import retrieve_annotations_helpers as exporter
from ebl.fragmentarium.application import annotations_service
from ebl.fragmentarium.application.annotation_target import STALE, AnnotationTarget
from ebl.fragmentarium.application.annotations_repository import AnnotationSnapshot
from ebl.fragmentarium.migrate_cropped_images import regenerate_images
from ebl.media.application.media_stored import OpenRepresentation
from ebl.media.domain import MediaRepresentations
from ebl.tests.fragmentarium.annotation_support import box
from ebl.tests.media.factories import (
    SECOND_PHOTO_MEDIA_ID,
    media_id,
    photo_media,
    stored_media,
)
from ebl.tests.media.infrastructure.persistence_helpers import (
    image_bytes,
    image_representation,
)
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.users.domain.user import User

TARGET = AnnotationTarget(MuseumNumber.of("K.1"), media_id(), "revision")


def test_crop_regeneration_requires_media_service(context: Context, user: User) -> None:
    with pytest.raises(RuntimeError, match="media API for crop regeneration"):
        regenerate_images(context, user, TARGET, 1)


def test_export_cli_stops_before_selecting_targets(tmp_path: Path) -> None:
    context = Mock(spec=Context, media=None, annotations_repository=Mock())
    with patch.object(retrieve_annotations, "create_context", return_value=context):
        with pytest.raises(RuntimeError, match="Enable the media API"):
            retrieve_annotations.main(["-oa", str(tmp_path), "-oi", str(tmp_path)])
    context.annotations_repository.export_targets.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_export_requires_media_even_without_targets(tmp_path: Path) -> None:
    output = str(tmp_path / "export")
    with pytest.raises(RuntimeError, match="Enable the media API"):
        exporter.create_annotations([], output, output, Mock(spec=Context, media=None))
    assert not list(tmp_path.iterdir())


@pytest.fixture
def snapshot() -> AnnotationSnapshot:
    original = image_representation()
    photo = photo_media(media_representations=MediaRepresentations(original))
    entry = box()
    entry["data"].update(type="UnclearSign", value="x", signName="", path=[])
    previous = {"annotationRevision": 1, "annotations": [entry]}
    return AnnotationSnapshot(TARGET, stored_media(photo), {}, previous)


def assert_export_rejected(context: Context, output: Path, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        exporter.create_annotations([TARGET], str(output), str(output), context)
    assert not list(output.iterdir())


def test_regeneration_rejects_true_as_revision_one(
    snapshot: AnnotationSnapshot, user: User
) -> None:
    context = Mock()
    service = annotations_service.AnnotationsService(Mock(), Mock(), Mock(), Mock())
    context.get_annotations_service.return_value = service
    with (
        patch.object(annotations_service, "read_snapshot", return_value=snapshot),
        pytest.raises(ConflictError, match=STALE),
    ):
        regenerate_images(context, user, TARGET, True)


@pytest.mark.parametrize("deleted", [True, False], ids=["deleted", "empty"])
def test_removed_annotation_set_skips_photo(
    snapshot: AnnotationSnapshot, tmp_path: Path, deleted: bool
) -> None:
    context = Mock()
    previous: dict | None = None if deleted else {"annotations": []}
    missing = replace(snapshot, previous=previous)
    with patch.object(exporter, "read_snapshot", return_value=missing):
        assert_export_rejected(context, tmp_path, "Annotation set no longer available")
    context.media.store.open_representation.assert_not_called()


def test_lost_ownership_prevents_opening_original(
    snapshot: AnnotationSnapshot, tmp_path: Path
) -> None:
    context = Mock()
    context.media.store.is_owned.return_value = False
    with patch.object(exporter, "read_snapshot", return_value=snapshot):
        assert_export_rejected(context, tmp_path, "requires an owned original")
    context.media.store.open_representation.assert_not_called()


@pytest.mark.parametrize("changed_photo", [True, False], ids=["photo", "annotations"])
def test_export_closes_stream_without_publishing_stale_data(
    snapshot: AnnotationSnapshot, tmp_path: Path, changed_photo: bool
) -> None:
    context = Mock()
    context.media.store.is_owned.return_value = True
    original = snapshot.stored.representations.original.representation
    content = BytesIO(image_bytes())
    identifier = media_id(SECOND_PHOTO_MEDIA_ID) if changed_photo else TARGET.media_id
    context.media.store.open_representation.return_value = OpenRepresentation(
        identifier, original, content, original.file_size
    )
    assert snapshot.previous
    updated = replace(snapshot, previous={**snapshot.previous, "annotationRevision": 2})
    subject = "Photo" if changed_photo else "Annotation set"
    with patch.object(exporter, "read_snapshot", side_effect=[snapshot, updated]):
        assert_export_rejected(context, tmp_path, f"{subject} changed during export")
    assert content.closed

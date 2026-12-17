from unittest.mock import Mock

from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.fragmentarium.application.annotations_repository import SignMatch
from ebl.fragmentarium.application.cropped_annotations_service import (
    CroppedAnnotationService,
)
from ebl.fragmentarium.application.cropped_sign_image import Base64, CroppedSignImage
from ebl.tests.factories.annotation import AnnotationFactory
from ebl.tests.media.factories import DEFAULT_MEDIA_ID
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.users.domain.user import Guest


def test_disabled_media_never_reads_crops():
    annotations, crops = Mock(), Mock()
    service = CroppedAnnotationService(annotations, crops, Mock(), None)
    assert service.find_annotations_by_sign("KU", Guest()) == []
    annotations.find_by_sign.assert_not_called()
    crops.query_by_id.assert_not_called()


def test_authorized_groups_deduplicate_image_and_date_queries(monkeypatch):
    annotations, crops, fragments = Mock(), Mock(), Mock()
    service = CroppedAnnotationService(annotations, crops, fragments, Mock())
    number = MuseumNumber.of("K.1")
    target = AnnotationTarget.parse(number, DEFAULT_MEDIA_ID, "revision")
    entries = AnnotationFactory.build_batch(2, cropped_sign__image_id="shared")
    annotations.find_by_sign.return_value = [
        SignMatch(fragment_number=number, annotations=entries, target=target, version=1)
    ]
    monkeypatch.setattr(service, "_visible", lambda group, user: True)
    fragments.fetch_date.return_value = None
    crops.query_by_id.return_value = CroppedSignImage("shared", Base64("image"), number)
    result = service.find_annotations_by_sign("KU", Guest())
    assert len(result) == 2
    assert all(
        row["image"] == "image" and row["mediaId"] == DEFAULT_MEDIA_ID for row in result
    )
    fragments.fetch_date.assert_called_once_with(number)
    crops.query_by_id.assert_called_once_with(target, "shared")

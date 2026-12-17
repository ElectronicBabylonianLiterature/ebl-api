from typing import cast

from mockito import mock, verify

from ebl.fragmentarium.application.annotations_repository import (
    AnnotationsRepository,
)
from ebl.fragmentarium.application.cropped_annotations_service import (
    CroppedAnnotationService,
)
from ebl.fragmentarium.application.cropped_sign_images_repository import (
    CroppedSignImagesRepository,
)
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.users.domain.user import Guest


def test_find_annotations_by_sign_passes_centroids_only_filter(
    fragment_repository: MongoFragmentRepository,
    when,
):
    annotations_repository = cast(AnnotationsRepository, mock())
    cropped_sign_images_repository = cast(CroppedSignImagesRepository, mock())

    service = CroppedAnnotationService(
        annotations_repository,
        cropped_sign_images_repository,
        fragment_repository,
        mock(),
    )

    when(annotations_repository).find_by_sign(
        "test-sign", True, False, None, None
    ).thenReturn([])

    result = service.find_annotations_by_sign("test-sign", Guest(), centroids_only=True)

    assert result == []
    verify(annotations_repository, times=1).find_by_sign(
        "test-sign", True, False, None, None
    )


def test_find_annotations_by_sign_passes_cluster_and_script_filters(
    fragment_repository: MongoFragmentRepository,
    when,
):
    annotations_repository = cast(AnnotationsRepository, mock())
    cropped_sign_images_repository = cast(CroppedSignImagesRepository, mock())

    service = CroppedAnnotationService(
        annotations_repository,
        cropped_sign_images_repository,
        fragment_repository,
        mock(),
    )

    when(annotations_repository).find_by_sign(
        "test-sign", False, False, "test-cluster-id", "Neo-Assyrian"
    ).thenReturn([])

    result = service.find_annotations_by_sign(
        "test-sign",
        Guest(),
        cluster_id="test-cluster-id",
        script_filter="Neo-Assyrian",
    )

    assert result == []
    verify(annotations_repository, times=1).find_by_sign(
        "test-sign", False, False, "test-cluster-id", "Neo-Assyrian"
    )

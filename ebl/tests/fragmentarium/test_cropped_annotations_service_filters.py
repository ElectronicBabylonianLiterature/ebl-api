from typing import cast

from mockito import mock, verify

from ebl.fragmentarium.application.annotations_repository import (
    AnnotationsRepository,
    SignFilters,
)
from ebl.fragmentarium.application.cropped_annotations_service import (
    CroppedAnnotationService,
)
from ebl.fragmentarium.application.cropped_sign_images_repository import (
    CroppedSignImagesRepository,
)
from ebl.media.application.media_runtime import MediaRuntime
from ebl.users.domain.user import Guest


def test_find_annotations_by_sign_passes_centroids_only_filter(
    when,
):
    annotations_repository = cast(AnnotationsRepository, mock())
    cropped_sign_images_repository = cast(CroppedSignImagesRepository, mock())

    service = CroppedAnnotationService(
        annotations_repository,
        cropped_sign_images_repository,
        cast(MediaRuntime, mock()),
    )

    filters = SignFilters(centroids_only=True)
    when(annotations_repository).find_by_sign("test-sign", filters).thenReturn([])

    result = service.find_annotations_by_sign("test-sign", Guest(), filters)

    assert result == []
    verify(annotations_repository, times=1).find_by_sign("test-sign", filters)


def test_find_annotations_by_sign_passes_cluster_and_script_filters(
    when,
):
    annotations_repository = cast(AnnotationsRepository, mock())
    cropped_sign_images_repository = cast(CroppedSignImagesRepository, mock())

    service = CroppedAnnotationService(
        annotations_repository,
        cropped_sign_images_repository,
        cast(MediaRuntime, mock()),
    )

    filters = SignFilters(cluster_id="test-cluster-id", script_filter="Neo-Assyrian")
    when(annotations_repository).find_by_sign("test-sign", filters).thenReturn([])

    result = service.find_annotations_by_sign(
        "test-sign",
        Guest(),
        filters,
    )

    assert result == []
    verify(annotations_repository, times=1).find_by_sign("test-sign", filters)

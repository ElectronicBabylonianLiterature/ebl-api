from typing import Optional, Sequence

from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.fragmentarium.application.annotations_repository import (
    AnnotationsRepository,
    SignMatch,
)
from ebl.fragmentarium.application.annotations_schema import PcaClusteringSchema
from ebl.fragmentarium.application.cropped_sign_image import CroppedSignImage
from ebl.fragmentarium.application.cropped_sign_images_repository import (
    CroppedSignImagesRepository,
)
from ebl.fragmentarium.domain.annotation import Annotation, AnnotationValueType
from ebl.media.application.media_runtime import MediaRuntime
from ebl.users.domain.user import User

BATCH_SIZE = 32


class CroppedAnnotationService:
    def __init__(
        self,
        annotations_repository: AnnotationsRepository,
        cropped_sign_images_repository: CroppedSignImagesRepository,
        runtime: MediaRuntime | None,
    ):
        self._annotations_repository = annotations_repository
        self._runtime = runtime
        self._cropped_sign_image_repository = cropped_sign_images_repository

    def _build_response(
        self,
        annotations: SignMatch,
        annotation: Annotation,
        image: CroppedSignImage,
        label: str,
        date: dict,
    ) -> dict:
        response = {
            **annotations.target.key,
            "revision": annotations.target.revision,
            "image": image.image,
            "script": str(annotations.script),
            "label": label,
            "date": date,
            "provenance": annotations.provenance,
            "annotationId": annotation.data.id,
        }

        if annotation.pca_clustering:
            response["pcaClustering"] = PcaClusteringSchema().dump(
                annotation.pca_clustering
            )

        return response

    def find_annotations_by_sign(
        self,
        sign: str,
        user: User,
        centroids_only: bool = False,
        include_unclustered: bool = False,
        cluster_id: Optional[str] = None,
        script_filter: Optional[str] = None,
    ) -> Sequence[dict]:
        runtime = self._runtime
        if not runtime:
            return []
        annotations = self._annotations_repository.find_by_sign(
            sign, centroids_only, include_unclustered, cluster_id, script_filter
        )
        results = []
        for offset in range(0, len(annotations), BATCH_SIZE):
            stop = offset + BATCH_SIZE
            batch = annotations[offset:stop]
            results.extend(self._batch(batch, user, runtime))
        return results

    @staticmethod
    def _requests(
        groups: Sequence[SignMatch], visible: dict[AnnotationTarget, dict]
    ) -> dict[AnnotationTarget, set[str]]:
        requests: dict[AnnotationTarget, set[str]] = {}
        for group in groups:
            if group.target not in visible:
                continue
            for entry in group.annotations:
                crop = entry.cropped_sign
                if entry.data.type == AnnotationValueType.HAS_SIGN and crop:
                    requests.setdefault(group.target, set()).add(crop.image_id)
        return requests

    def _batch(
        self, groups: Sequence[SignMatch], user: User, runtime: MediaRuntime
    ) -> list[dict]:
        visible = self._annotations_repository.visible_signs(groups, user, runtime)
        requests = self._requests(groups, visible)
        if not requests:
            return []
        images = self._cropped_sign_image_repository.query_batch(requests)
        selected = [group for group in groups if group.target in images]
        current = self._annotations_repository.visible_signs(selected, user, runtime)
        result = []
        for group in selected:
            if group.target not in current:
                continue
            for entry in group.annotations:
                crop = entry.cropped_sign
                if crop and entry.data.type == AnnotationValueType.HAS_SIGN:
                    image = images[group.target].get(crop.image_id)
                    if image is not None:
                        result.append(
                            self._build_response(
                                group, entry, image, crop.label, current[group.target]
                            )
                        )
        return result

from typing import Dict, List, Optional, Sequence

import attr

from ebl.errors import ConflictError, NotFoundError
from ebl.fragmentarium.application.annotation_target import (
    AnnotationForbidden,
    AnnotationTarget,
)
from ebl.fragmentarium.application.annotations_repository import (
    AnnotationsRepository,
    SignMatch,
)
from ebl.fragmentarium.application.annotations_schema import PcaClusteringSchema
from ebl.fragmentarium.application.annotations_service import read_snapshot
from ebl.fragmentarium.application.cropped_sign_image import CroppedSignImage
from ebl.fragmentarium.application.cropped_sign_images_repository import (
    CroppedSignImagesRepository,
)
from ebl.fragmentarium.application.fragment_repository import FragmentRepository
from ebl.fragmentarium.domain.annotation import (
    Annotation,
    Annotations,
    AnnotationValueType,
)
from ebl.fragmentarium.domain.date import DateSchema
from ebl.media.application.media_runtime import MediaRuntime
from ebl.users.domain.user import User


class CroppedAnnotationService:
    def __init__(
        self,
        annotations_repository: AnnotationsRepository,
        cropped_sign_images_repository: CroppedSignImagesRepository,
        fragment_repository: FragmentRepository,
        runtime: MediaRuntime | None,
    ):
        self._annotations_repository = annotations_repository
        self._runtime = runtime
        self._fragment_repository = fragment_repository
        self._cropped_sign_image_repository = cropped_sign_images_repository

    def _filter_has_sign_annotations(self, annotations: SignMatch) -> SignMatch:
        return attr.evolve(
            annotations,
            annotations=[
                annotation
                for annotation in annotations.annotations
                if annotation.data.type == AnnotationValueType.HAS_SIGN
            ],
        )

    def _find_fragment_date(
        self, annotations: Annotations, date_cache: Dict[str, dict]
    ) -> dict:
        fragment_number = str(annotations.fragment_number)
        if fragment_number not in date_cache:
            date_cache[fragment_number] = DateSchema().dump(
                self._fragment_repository.fetch_date(annotations.fragment_number)
            )
        return date_cache[fragment_number]

    def _find_cropped_sign_image(
        self,
        target: AnnotationTarget,
        image_id: str,
        image_cache: Dict[str, CroppedSignImage],
    ) -> Optional[CroppedSignImage]:
        try:
            if image_id not in image_cache:
                image_cache[image_id] = self._cropped_sign_image_repository.query_by_id(
                    target, image_id
                )
            return image_cache[image_id]
        except NotFoundError:
            return None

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

    def _visible(self, group: SignMatch, user: User) -> bool:
        if not self._runtime:
            return False
        try:
            snapshot = read_snapshot(
                self._annotations_repository, self._runtime, group.target, user
            )
            return snapshot.version == group.version
        except (NotFoundError, ConflictError, AnnotationForbidden):
            return False

    def find_annotations_by_sign(
        self,
        sign: str,
        user: User,
        centroids_only: bool = False,
        include_unclustered: bool = False,
        cluster_id: Optional[str] = None,
        script_filter: Optional[str] = None,
    ) -> Sequence[dict]:
        if not self._runtime:
            return []
        annotations = self._annotations_repository.find_by_sign(
            sign, centroids_only, include_unclustered, cluster_id, script_filter
        )
        cropped_image_annotations: List[dict] = []
        date_cache: Dict[str, dict] = {}

        for annotation_group in annotations:
            if not self._visible(annotation_group, user):
                continue
            group_results = []
            image_cache: Dict[str, CroppedSignImage] = {}
            filtered_annotations = self._filter_has_sign_annotations(annotation_group)
            date = self._find_fragment_date(filtered_annotations, date_cache)

            for annotation in filtered_annotations.annotations:
                cropped_sign = annotation.cropped_sign
                if cropped_sign is None:
                    continue

                image = self._find_cropped_sign_image(
                    annotation_group.target, cropped_sign.image_id, image_cache
                )
                if image is None:
                    continue

                group_results.append(
                    self._build_response(
                        filtered_annotations,
                        annotation,
                        image,
                        cropped_sign.label,
                        date,
                    )
                )

            if group_results and self._visible(annotation_group, user):
                cropped_image_annotations.extend(group_results)
        return cropped_image_annotations

from collections.abc import Iterable, Iterator, Sequence
from itertools import islice
from typing import Optional

import attr

from ebl.errors import DataError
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
IMAGE_BATCH = 4
PAGE_SIZE = 64
CROP_BATCH = 128
MAX_IMAGE_BYTES = 16 * 1024 * 1024


def representatives(groups: Iterable[SignMatch]) -> Iterator[SignMatch]:
    """Prefer a readable centroid. Keep one fallback per script and cluster."""
    emitted: set[tuple[str, str]] = set()
    fallback: dict[tuple[str, str], SignMatch] = {}
    for group in groups:
        cluster = group.annotations[0].pca_clustering
        if not cluster:
            yield group
            continue
        key = (str(group.script), cluster.cluster_id)
        if key in emitted:
            continue
        if cluster.is_centroid:
            emitted.add(key)
            fallback.pop(key, None)
            yield group
        else:
            fallback.setdefault(key, group)
    yield from fallback.values()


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
        offset: int | None = None,
        cursor: str | None = None,
    ) -> list[dict] | dict:
        if cursor is not None and offset is not None:
            raise DataError("Choose either cursor or offset.")
        runtime = self._runtime
        if not runtime:
            if cursor is not None:
                return {"items": [], "nextCursor": None}
            return [] if offset is None else {"items": [], "nextOffset": None}
        overview = centroids_only and include_unclustered
        filters = (
            sign,
            centroids_only and not overview,
            include_unclustered and not overview,
            cluster_id,
            script_filter,
        )
        candidates: Iterator[SignMatch]
        if cursor is not None:
            selected: set[str] = set()
            matches = self._annotations_repository.find_by_sign(
                *filters,
                cursor=cursor,
                selected_clusters=selected if overview else None,
            )
            candidates = self._cursor_candidates(matches, user, runtime, selected)
        else:
            matches = self._annotations_repository.find_by_sign(*filters)
            visible = self._visible(matches, user, runtime)
            candidates = (
                representatives(self._available(visible)) if overview else visible
            )
        start = offset or 0
        page = list(islice(candidates, start, start + PAGE_SIZE + 1))
        results: list[dict] = []
        size = 0
        resume = start + PAGE_SIZE if len(page) > PAGE_SIZE else None
        for index, row in self._rows(page[:PAGE_SIZE], user, runtime):
            size += len(row["image"])
            if size > MAX_IMAGE_BYTES:
                if not results:
                    raise DataError("Sign image exceeds the response limit.")
                resume = start + index
                break
            results.append(row)
        if cursor is not None:
            return {
                "items": results,
                "nextCursor": page[resume - 1].cursor if resume else None,
            }
        if offset is not None:
            return {"items": results, "nextOffset": resume}
        if resume is not None:
            raise DataError(
                "Too many sign images. Request pages starting with offset=0."
            )
        return results

    def _cursor_candidates(
        self,
        matches: Iterable[SignMatch],
        user: User,
        runtime: MediaRuntime,
        selected: set[str],
    ) -> Iterator[SignMatch]:
        iterator = iter(matches)
        while batch := list(islice(iterator, CROP_BATCH)):
            pending = [group for group in batch if group.cursor not in selected]
            for group in self._available(self._visible(pending, user, runtime)):
                if group.cursor is not None and group.cursor not in selected:
                    selected.add(group.cursor)
                    yield group

    def _visible(
        self, matches: Iterable[SignMatch], user: User, runtime: MediaRuntime
    ) -> Iterator[SignMatch]:
        iterator = iter(matches)
        while groups := list(islice(iterator, BATCH_SIZE)):
            visible = self._annotations_repository.visible_signs(groups, user, runtime)
            for group in groups:
                if group.target not in visible:
                    continue
                for entry in group.annotations:
                    if (
                        entry.data.type == AnnotationValueType.HAS_SIGN
                        and entry.cropped_sign
                    ):
                        yield attr.evolve(group, annotations=(entry,))

    @staticmethod
    def _requests(groups: Sequence[SignMatch]) -> dict[AnnotationTarget, set[str]]:
        requests: dict[AnnotationTarget, set[str]] = {}
        for group in groups:
            crop = group.annotations[0].cropped_sign
            if crop:
                requests.setdefault(group.target, set()).add(crop.image_id)
        return requests

    def _available(self, visible: Iterator[SignMatch]) -> Iterator[SignMatch]:
        while groups := list(islice(visible, CROP_BATCH)):
            available = self._cropped_sign_image_repository.available(
                self._requests(groups)
            )
            for group in groups:
                crop = group.annotations[0].cropped_sign
                if crop and (group.target, crop.image_id) in available:
                    yield group

    def _rows(
        self, page: Sequence[SignMatch], user: User, runtime: MediaRuntime
    ) -> Iterator[tuple[int, dict]]:
        for start in range(0, len(page), IMAGE_BATCH):
            stop = start + IMAGE_BATCH
            groups = page[start:stop]
            requests = self._requests(groups)
            images = self._cropped_sign_image_repository.query_batch(requests)
            current = self._annotations_repository.visible_signs(groups, user, runtime)
            for index, group in enumerate(groups, start):
                entry = group.annotations[0]
                crop = entry.cropped_sign
                if crop and group.target in current:
                    image = images.get(group.target, {}).get(crop.image_id)
                    if image is not None:
                        yield (
                            index,
                            self._build_response(
                                group, entry, image, crop.label, current[group.target]
                            ),
                        )

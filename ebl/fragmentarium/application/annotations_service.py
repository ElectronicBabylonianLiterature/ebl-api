from dataclasses import dataclass
from typing import Sequence

from gridfs.errors import CorruptGridFile

from ebl.changelog import Changelog
from ebl.common.domain.scopes import Scope
from ebl.ebl_ai_client import EblAiClient
from ebl.errors import ConflictError, DataError
from ebl.fragmentarium.application.annotation_history import HistoricalReview
from ebl.fragmentarium.application.annotation_images import AnnotationImages
from ebl.fragmentarium.application.annotation_target import (
    STALE,
    AnnotationForbidden,
    AnnotationTarget,
    require_ready,
)
from ebl.fragmentarium.application.annotation_validation import (
    parse_annotations,
    validate_annotations,
)
from ebl.fragmentarium.application.annotations_repository import (
    AnnotationSnapshot,
    AnnotationsRepository,
)
from ebl.fragmentarium.application.annotations_schema import AnnotationSchema
from ebl.fragmentarium.application.cropped_sign_image import CroppedSignImage
from ebl.fragmentarium.domain.annotation import Annotation
from ebl.media.application.media_errors import StoredRepresentationMissingError
from ebl.media.application.media_runtime import MediaRuntime
from ebl.users.domain.user import User


def read_snapshot(
    repository: AnnotationsRepository,
    runtime: MediaRuntime,
    target: AnnotationTarget,
    user: User,
    *,
    historical=False,
) -> AnnotationSnapshot:
    fragment = repository.fragment(target.number)
    stored = target.authorize(runtime, user, fragment)
    old = repository.current(target, historical=historical)
    require_ready(runtime, stored)
    snapshot = AnnotationSnapshot(target, stored, fragment, old)
    if (
        old
        and not historical
        and any(row["data"]["path"] for row in old["annotations"])
    ):
        if old.get("textRevision") != snapshot.text_revision:
            raise ConflictError(
                "Transliteration changed. Review sign paths before editing."
            )
    return snapshot


def response(document: dict) -> dict:
    return {
        key: document[key]
        for key in (
            "fragmentNumber",
            "mediaId",
            "revision",
            "annotationRevision",
            "annotations",
            "provenance",
            "textRevision",
        )
        if key in document
    }


def _envelope(snapshot: AnnotationSnapshot) -> dict:
    return {
        **(snapshot.previous or {"annotations": []}),
        **snapshot.target.key,
        "revision": snapshot.target.revision,
        "frame": "upright-percent-v1",
        "annotationRevision": snapshot.version,
        "textRevision": snapshot.text_revision,
    }


@dataclass(frozen=True)
class AnnotationsService:
    repository: AnnotationsRepository
    runtime: MediaRuntime
    client: EblAiClient
    changelog: Changelog

    def _read(
        self, target: AnnotationTarget, user: User, *, historical=False
    ) -> AnnotationSnapshot:
        if not user.has_scope(Scope.ANNOTATE_FRAGMENTS):
            raise AnnotationForbidden()
        return read_snapshot(
            self.repository, self.runtime, target, user, historical=historical
        )

    def find(
        self, target: AnnotationTarget, user: User, generate: bool = False
    ) -> dict:
        snapshot = self._read(target, user)
        document = _envelope(snapshot)
        if generate:
            try:
                predictions = AnnotationImages(self.runtime, self.client).generate(
                    target.number, snapshot.stored
                )
            except (
                StoredRepresentationMissingError,
                CorruptGridFile,
                ValueError,
            ) as error:
                raise ConflictError(
                    "Verify photo storage before retrying detection."
                ) from error
            validate_annotations(predictions.annotations, snapshot.text)
            document["annotations"] = AnnotationSchema(many=True).dump(
                predictions.annotations
            )
        if snapshot != self._read(target, user):
            raise ConflictError(STALE)
        return response(document)

    def update(
        self,
        target: AnnotationTarget,
        user: User,
        version: int,
        entries: list,
        text_revision: str,
    ) -> dict:
        snapshot = self._read(target, user)
        if text_revision != snapshot.text_revision:
            raise ConflictError(
                "Transliteration changed. Reload the fragment before saving."
            )
        if type(version) is not int or version != snapshot.version:
            raise ConflictError(STALE)
        return self._publish(snapshot, user, parse_annotations(entries))

    def regenerate(self, target: AnnotationTarget, user: User, version: int) -> dict:
        snapshot = self._read(target, user)
        if (
            not snapshot.previous
            or type(version) is not int
            or version != snapshot.version
        ):
            raise ConflictError(STALE)
        return self._publish(
            snapshot,
            user,
            parse_annotations(snapshot.previous["annotations"]),
            rebuild=True,
        )

    def bind_reviewed(
        self, target: AnnotationTarget, user: User, review: HistoricalReview
    ) -> dict:
        snapshot = self._read(target, user, historical=True)
        evidence = review.verify(snapshot)
        assert snapshot.previous is not None
        return self._publish(
            snapshot,
            user,
            parse_annotations(snapshot.previous["annotations"]),
            rebuild=True,
            evidence=evidence,
        )

    def _publish(
        self,
        snapshot: AnnotationSnapshot,
        user: User,
        entries: Sequence[Annotation],
        *,
        rebuild=False,
        evidence: dict | None = None,
    ) -> dict:
        text = snapshot.text
        labels = validate_annotations(entries, text)
        document = _envelope(snapshot)
        previous = {row["data"]["id"]: row for row in document["annotations"]}
        if len(previous) != len(document["annotations"]):
            raise ConflictError("Duplicate stored IDs require curator review.")
        rows = []
        changed = []
        schema = AnnotationSchema()
        for entry in entries:
            editable = schema.dump(entry)
            identifier = entry.data.id
            old = previous.get(identifier, {})
            row = {**old, **editable}
            if old.get("geometry") != row["geometry"] or old.get("data") != row["data"]:
                row.pop("pcaClustering", None)
            if (
                rebuild
                or old.get("geometry") != row["geometry"]
                or not old.get("croppedSign")
            ):
                changed.append(entry)
            rows.append(row)

        crops = self._stage(snapshot, changed)
        for row in rows:
            identifier = row["data"]["id"]
            if identifier in crops:
                row["croppedSign"] = {"imageId": crops[identifier].image_id}
            row["croppedSign"] = {**row["croppedSign"], "label": labels[identifier]}
        document.update(
            annotations=rows,
            annotationRevision=snapshot.version + 1,
            textRevision=snapshot.text_revision,
        )
        if evidence:
            document["historicalReview"] = evidence
        require_ready(self.runtime, snapshot.stored)
        self.repository.publish(
            snapshot, document, list(crops.values()), self.changelog, user.profile
        )
        return response(document)

    def _stage(
        self, snapshot: AnnotationSnapshot, changed: Sequence[Annotation]
    ) -> dict[str, CroppedSignImage]:
        if not changed:
            return {}
        try:
            images = AnnotationImages(self.runtime, self.client).crops(
                snapshot.stored, changed
            )
        except (StoredRepresentationMissingError, CorruptGridFile) as error:
            raise ConflictError(
                "Photo data unavailable. Verify storage before saving."
            ) from error
        except ValueError as error:
            raise DataError(
                "Check crop sizes and photo integrity or save fewer changes."
            ) from error
        if len(images) != len(changed):
            raise DataError("Incomplete crops. Verify the source and retry.")
        return {
            entry.data.id: CroppedSignImage.create(
                images[index], snapshot.target.number
            )
            for index, entry in enumerate(changed)
        }

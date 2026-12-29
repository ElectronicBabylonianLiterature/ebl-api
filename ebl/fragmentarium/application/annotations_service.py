from dataclasses import dataclass
from tempfile import SpooledTemporaryFile
from typing import Sequence, cast

from gridfs.errors import CorruptGridFile

from ebl.changelog import Changelog
from ebl.common.domain.scopes import Scope
from ebl.ebl_ai_client import EblAiClient
from ebl.errors import ConflictError
from ebl.fragmentarium.application.annotation_history import (
    HistoricalReview,
    TextReview,
)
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
from ebl.fragmentarium.application.annotations_schema import AnnotationSchema, response
from ebl.fragmentarium.application.crop_stage import CropStage
from ebl.fragmentarium.domain.annotation import Annotation
from ebl.media.application.media_errors import StoredRepresentationMissingError
from ebl.media.application.media_runtime import MediaRuntime
from ebl.users.domain.user import User


def read_snapshot(
    repository: AnnotationsRepository,
    runtime: MediaRuntime,
    target: AnnotationTarget,
    user: User,
    review: HistoricalReview | TextReview | None = None,
) -> AnnotationSnapshot:
    fragment = repository.fragment(target.number)
    stored = target.authorize(runtime, user, fragment)
    old = repository.current(target, historical=isinstance(review, HistoricalReview))
    require_ready(runtime, stored)
    snapshot = AnnotationSnapshot(target, stored, fragment, old)
    if (
        old
        and review is None
        and any(row["data"]["path"] for row in old["annotations"])
    ):
        if old.get("textRevision") != snapshot.text_revision:
            raise ConflictError(
                "Transliteration changed. Review sign paths before editing."
            )
    return snapshot


@dataclass(frozen=True)
class PublicationOptions:
    rebuild: bool = False
    evidence: dict | None = None


DEFAULT_PUBLICATION = PublicationOptions()


@dataclass(frozen=True)
class AnnotationsService:
    repository: AnnotationsRepository
    runtime: MediaRuntime
    client: EblAiClient
    changelog: Changelog

    def _read(
        self,
        target: AnnotationTarget,
        user: User,
        review: HistoricalReview | TextReview | None = None,
    ) -> AnnotationSnapshot:
        if not user.has_scope(Scope.ANNOTATE_FRAGMENTS):
            raise AnnotationForbidden()
        return read_snapshot(self.repository, self.runtime, target, user, review)

    def find(
        self, target: AnnotationTarget, user: User, generate: bool = False
    ) -> dict:
        snapshot = self._read(target, user)
        document = snapshot.envelope()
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
            PublicationOptions(rebuild=True),
        )

    def bind_reviewed(
        self, target: AnnotationTarget, user: User, review: HistoricalReview
    ) -> dict:
        snapshot = self._read(target, user, review)
        evidence = review.verify(snapshot)
        assert snapshot.previous is not None
        return self._publish(
            snapshot,
            user,
            review.corrected_entries(
                parse_annotations(snapshot.previous["annotations"])
            ),
            PublicationOptions(rebuild=True, evidence={"historicalReview": evidence}),
        )

    def review_edition(
        self, target: AnnotationTarget, user: User, review: TextReview, entries: list
    ) -> dict:
        snapshot = self._read(target, user, review)
        evidence = review.verify(snapshot)
        return self._publish(
            snapshot,
            user,
            parse_annotations(entries),
            PublicationOptions(evidence={"textReview": evidence}),
        )

    def _publish(
        self,
        snapshot: AnnotationSnapshot,
        user: User,
        entries: Sequence[Annotation],
        options: PublicationOptions = DEFAULT_PUBLICATION,
    ) -> dict:
        text = snapshot.text
        labels = validate_annotations(entries, text, self.repository.verify_readings)
        document = snapshot.envelope()
        previous = {row["data"]["id"]: row for row in document["annotations"]}
        if len(previous) != len(document["annotations"]):
            raise ConflictError("Duplicate stored IDs require curator review.")
        rows = []
        changed = []
        schema = AnnotationSchema()
        for entry in entries:
            editable = cast(dict, schema.dump(entry))
            identifier = entry.data.id
            old = previous.get(identifier, {})
            row = {**old, **editable}
            if old.get("geometry") != row["geometry"] or old.get("data") != row["data"]:
                row.pop("pcaClustering", None)
            if (
                options.rebuild
                or old.get("geometry") != row["geometry"]
                or not old.get("croppedSign")
            ):
                changed.append(entry)
            rows.append(row)

        with SpooledTemporaryFile(max_size=8 * 1024 * 1024) as stream:
            crops = CropStage(stream, snapshot.stored, snapshot.target.number)
            crops.prepare(
                AnnotationImages(self.runtime, self.client), changed, options.rebuild
            )
            for row in rows:
                identifier = row["data"]["id"]
                if identifier in crops.ids:
                    row["croppedSign"] = {"imageId": crops.ids[identifier]}
                row["croppedSign"] = {**row["croppedSign"], "label": labels[identifier]}
            document.update(
                annotations=rows,
                annotationRevision=snapshot.version + 1,
                textRevision=snapshot.text_revision,
            )
            if options.evidence:
                document.update(options.evidence)
            require_ready(self.runtime, snapshot.stored)
            self.repository.publish(
                snapshot, document, crops, self.changelog, user.profile
            )
            return response(document)

"""Offline curator attestation. Never accept this evidence through the web API."""

from collections import Counter
from dataclasses import asdict, dataclass
from hashlib import sha256
from typing import Sequence

import attr
import bson

from ebl.errors import ConflictError, DataError
from ebl.fragmentarium.application.annotation_pixels import MAX_BOXES
from ebl.fragmentarium.application.annotation_target import HISTORICAL
from ebl.fragmentarium.application.annotations_repository import AnnotationSnapshot
from ebl.fragmentarium.domain.annotation import Annotation, AnnotationValueType


@dataclass(frozen=True)
class PathCorrection:
    annotation_id: str
    original_path: tuple[int, ...]
    reviewed_path: tuple[int, ...]
    value: str
    sign_name: str
    kind: str = "HasSign"

    def apply(self, row: Annotation) -> Annotation:
        if not self.reviewed_path or self.reviewed_path == self.original_path:
            raise DataError("Choose a different reading for the duplicate.")
        try:
            kind = AnnotationValueType(self.kind)
        except ValueError as error:
            raise DataError("Invalid annotation type.") from error
        data = attr.evolve(
            row.data,
            path=list(self.reviewed_path),
            type=kind,
            value=self.value,
            sign_name=self.sign_name,
        )
        return attr.evolve(row, data=data)


@dataclass(frozen=True)
class HistoricalReview:
    archive_reference: str
    file_id: str
    original_sha256: str
    document_sha256: str
    text_sha256: str
    reviewed_boxes: int
    frame: str
    path_corrections: tuple[PathCorrection, ...] = ()

    def corrected_entries(self, entries: Sequence[Annotation]) -> Sequence[Annotation]:
        if not self.path_corrections:
            return entries
        counts = Counter(tuple(row.data.path) for row in entries if row.data.path)
        pending = {item.annotation_id: item for item in self.path_corrections}
        if len(pending) != len(self.path_corrections):
            raise DataError("Supply only one correction per annotation.")
        result = []
        for row in entries:
            change = pending.pop(row.data.id, None)
            if change:
                path = tuple(row.data.path)
                if counts[path] < 2 or path != change.original_path:
                    raise ConflictError("Review the duplicate path in the archive.")
                row = change.apply(row)
            result.append(row)
        if pending:
            raise ConflictError("Correction does not match an archived annotation.")
        return result

    def verify(self, snapshot: AnnotationSnapshot) -> dict:
        media = snapshot.stored.media
        source = media.import_source
        checksum = media.representations.original.checksum
        if not self.archive_reference.strip() or self.frame != "upright-percent-v1":
            raise ConflictError(HISTORICAL)
        if not source or source.system != "gridfs" or source.container != "photos":
            raise ConflictError(HISTORICAL)
        if (
            not source.file_id.startswith(("str:", "ObjectId:"))
            or source.file_id != self.file_id
            or not checksum
            or checksum.value != self.original_sha256
        ):
            raise ConflictError(HISTORICAL)
        old = snapshot.previous
        if (
            not old
            or sha256(bson.encode(old)).hexdigest() != self.document_sha256
            or snapshot.text_revision != self.text_sha256
        ):
            raise ConflictError(HISTORICAL)
        if (
            type(self.reviewed_boxes) is not int
            or not 0 <= self.reviewed_boxes <= MAX_BOXES
            or self.reviewed_boxes != len(old["annotations"])
        ):
            raise ConflictError(HISTORICAL)
        return asdict(self)


@dataclass(frozen=True)
class TextReview:
    archive_reference: str
    annotation_revision: int
    previous_text_sha256: str
    reviewed_text_sha256: str

    def verify(self, snapshot: AnnotationSnapshot) -> dict:
        if not self.archive_reference.strip() or not snapshot.previous:
            raise ConflictError("Identify the archived annotation set.")
        if (
            type(self.annotation_revision) is not int
            or snapshot.version != self.annotation_revision
        ):
            raise ConflictError("Review the current annotation revision.")
        if (
            self.previous_text_sha256 != snapshot.previous.get("textRevision")
            or self.reviewed_text_sha256 != snapshot.text_revision
            or self.previous_text_sha256 == self.reviewed_text_sha256
        ):
            raise ConflictError("Review the current annotation set and both editions.")
        return asdict(self)

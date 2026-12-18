"""Offline curator attestation. Never accept this evidence through the web API."""

from dataclasses import asdict, dataclass
from hashlib import sha256

import bson

from ebl.errors import ConflictError
from ebl.fragmentarium.application.annotation_pixels import MAX_BOXES
from ebl.fragmentarium.application.annotation_target import HISTORICAL
from ebl.fragmentarium.application.annotations_repository import AnnotationSnapshot


@dataclass(frozen=True)
class HistoricalReview:
    archive_reference: str
    file_id: str
    original_sha256: str
    document_sha256: str
    text_sha256: str
    reviewed_boxes: int
    frame: str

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

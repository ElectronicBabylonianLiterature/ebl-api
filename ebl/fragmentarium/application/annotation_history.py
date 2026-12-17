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
    # Derived independently from the historical archive and reviewed overlay.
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
        old = snapshot.previous
        if (
            not old
            or not self.archive_reference.strip()
            or self.frame != "upright-percent-v1"
            or not source
            or source.system != "gridfs"
            or source.container != "photos"
            or not source.file_id.startswith(("str:", "ObjectId:"))
            or source.file_id != self.file_id
            or not checksum
            or checksum.value != self.original_sha256
            or sha256(bson.encode(old)).hexdigest() != self.document_sha256
            or snapshot.text_revision != self.text_sha256
            or type(self.reviewed_boxes) is not int
            or not 0 < self.reviewed_boxes <= MAX_BOXES
            or self.reviewed_boxes != len(old["annotations"])
        ):
            raise ConflictError(HISTORICAL)
        return asdict(self)

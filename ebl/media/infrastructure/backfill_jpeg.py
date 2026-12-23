from typing import BinaryIO

from ebl.media.application.backfill_plan import ExifCreditEncoding
from ebl.media.infrastructure.backfill_jpeg_segments import (
    SOF_MARKERS,
    frame_dimensions,
    invalid_jpeg,
    read_exif,
    read_marker,
    read_payload,
    scan_payload,
    skip_entropy,
)


class JpegInspection:
    def __init__(self, encoding: ExifCreditEncoding) -> None:
        self.encoding = encoding
        self.width = 0
        self.height = 0
        self.frames = 0
        self.baseline_components = 0
        self.scans = 0
        self.interleaved_scan = False
        self.evidence: dict[str, str] = {}

    def inspect_segment(self, marker: int, payload: bytes, content: BinaryIO) -> None:
        if marker in SOF_MARKERS:
            self.width, self.height = frame_dimensions(payload)
            self.frames += 1
            self.baseline_components = payload[5] if marker == 0xC0 else 0
        elif marker == 0xE1 and payload.startswith(b"Exif\x00\x00"):
            self.evidence.update(read_exif(payload, self.encoding))
        elif marker == 0xDA:
            if not self.frames or not self.width or not self.height:
                raise invalid_jpeg()
            scan_payload(payload)
            self.scans += 1
            self.interleaved_scan = payload[0] == self.baseline_components
            skip_entropy(content)

    @property
    def supports_scaled_decode(self) -> bool:
        return self.frames == self.scans == 1 and self.interleaved_scan

    def finish(self, content: BinaryIO) -> None:
        if not self.scans or not self.width or not self.height:
            raise invalid_jpeg()
        content.seek(0)


def inspect_jpeg(
    content: BinaryIO,
    length: int,
    encoding: ExifCreditEncoding = ExifCreditEncoding.LATIN1,
) -> tuple[int, int, dict[str, str]]:
    inspection = inspect_jpeg_structure(content, length, encoding)
    return inspection.width, inspection.height, inspection.evidence


def inspect_jpeg_structure(
    content: BinaryIO,
    length: int,
    encoding: ExifCreditEncoding = ExifCreditEncoding.LATIN1,
) -> JpegInspection:
    content.seek(0)
    if content.read(2) != b"\xff\xd8":
        raise invalid_jpeg()
    inspection = JpegInspection(encoding)
    while content.tell() < length:
        marker = read_marker(content)
        if marker == 0xD9:
            inspection.finish(content)
            return inspection
        if marker in {0, 0xD8} or 0xD0 <= marker <= 0xD7:
            raise invalid_jpeg()
        if marker != 1:
            inspection.inspect_segment(marker, read_payload(content, length), content)
    raise invalid_jpeg()

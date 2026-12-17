"""Byte verification shared by storage and revision-bound HTTP delivery."""

from hashlib import sha256
from tempfile import SpooledTemporaryFile
from typing import BinaryIO, cast

from ebl.media.domain import MediaRepresentation


def verify_bytes(
    content: BinaryIO,
    representation: MediaRepresentation,
    target: BinaryIO | None = None,
) -> None:
    checksum = sha256()
    count = 0
    while chunk := content.read(65536):
        count += len(chunk)
        if count > representation.file_size:
            raise ValueError("Media representation exceeds its declared size.")
        checksum.update(chunk)
        if target is not None:
            target.write(chunk)
    if count != representation.file_size:
        raise ValueError("Media representation byte count does not match.")
    expected = representation.checksum
    if expected and checksum.hexdigest() != expected.value:
        raise ValueError("Media representation checksum does not match.")


def checked_copy(
    content: BinaryIO, representation: MediaRepresentation, max_file_size: int
) -> BinaryIO:
    if representation.file_size > max_file_size:
        raise ValueError("Media representation exceeds the file size limit.")
    temporary = cast(BinaryIO, SpooledTemporaryFile(max_size=8 * 1024 * 1024))
    try:
        verify_bytes(content, representation, temporary)
        temporary.seek(0)
        return temporary
    except BaseException:
        temporary.close()
        raise

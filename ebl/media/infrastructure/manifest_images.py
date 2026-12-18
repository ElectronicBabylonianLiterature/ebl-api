import io
import warnings
from pathlib import Path
from typing import BinaryIO, Optional

from PIL import Image

from ebl.media.application.photo_frame import photo_orientation, validate_photo_frame
from ebl.media.domain import MediaChecksum, MediaRepresentation, MediaType
from ebl.media.infrastructure.backfill_images import checksum
from ebl.media.infrastructure.manifest_parsing import ManifestError
from ebl.media.infrastructure.media_binary_validation import (
    RasterValidation,
    verified_content,
)
from ebl.media.infrastructure.media_webp import webp_dimensions

MAX_PIXELS = 40_000_000
SUPPORTED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}
IMAGE_ERRORS = (
    OSError,
    SyntaxError,
    Image.DecompressionBombError,
    Image.DecompressionBombWarning,
)


READ_CHUNK_SIZE = 1024 * 1024


def read_bounded(path: Path, max_file_size: int) -> bytes:
    with path.open("rb") as file:
        content = read_limited(file, max_file_size)
    if content is None:
        raise ManifestError(f"file {path.name} exceeds the file size limit")
    return content


def read_limited(file: BinaryIO, max_file_size: int) -> Optional[bytes]:
    """Read in chunks, stopping one byte past the limit; None when exceeded.

    Each read asks for at most READ_CHUNK_SIZE bytes, so a small image never
    reserves a buffer of the full limit, and a file that grows while it is
    read is still cut off one byte past the limit.
    """
    chunks: list[bytes] = []
    remaining = max_file_size + 1
    while remaining > 0:
        chunk = file.read(min(READ_CHUNK_SIZE, remaining))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return None if remaining == 0 else b"".join(chunks)


def _check_webp_geometry(content: bytes) -> None:
    try:
        dimensions = webp_dimensions(io.BytesIO(content))
    except ValueError as error:
        raise ManifestError(f"unreadable image: {error}") from error
    if dimensions and dimensions[0] * dimensions[1] > MAX_PIXELS:
        raise ManifestError("image exceeds the pixel limit")


def _first_frame(content: bytes, media_type: MediaType) -> tuple[str, int, int]:
    _check_webp_geometry(content)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                mime_type = Image.MIME.get(image.format or "", "")
                if mime_type not in SUPPORTED_MIME_TYPES:
                    raise ManifestError(f"unsupported image type {mime_type!r}")
                if image.width * image.height > MAX_PIXELS:
                    raise ManifestError("image exceeds the pixel limit")
                if media_type is MediaType.PHOTO:
                    validate_photo_frame(image)
                image.load()
                if media_type is MediaType.PHOTO:
                    photo_orientation(image)
                return mime_type, image.width, image.height
    except ManifestError:
        raise
    except (ValueError, *IMAGE_ERRORS) as error:
        raise ManifestError(f"unreadable image: {error}") from error


def inspect_original(
    content: bytes, max_file_size: int, *, media_type: MediaType = MediaType.COPY
) -> MediaRepresentation:
    mime_type, width, height = _first_frame(content, media_type)
    representation = MediaRepresentation(
        mime_type,
        width,
        height,
        len(content),
        MediaChecksum(value=checksum(io.BytesIO(content))),
    )
    try:
        with verified_content(
            io.BytesIO(content),
            representation,
            max_file_size,
            validation=RasterValidation.OWNED_ORIGINAL,
        ):
            pass
    except (ValueError, *IMAGE_ERRORS) as error:
        raise ManifestError(f"rejected by media storage: {error}") from error
    return representation

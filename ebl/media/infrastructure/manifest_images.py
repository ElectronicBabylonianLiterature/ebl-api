import io
import warnings

from PIL import Image

from ebl.media.domain import MediaChecksum, MediaRepresentation
from ebl.media.infrastructure.backfill_images import checksum
from ebl.media.infrastructure.manifest_parsing import ManifestError
from ebl.media.infrastructure.media_binary_validation import (
    RasterValidation,
    verified_content,
)

MAX_PIXELS = 40_000_000
SUPPORTED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}
IMAGE_ERRORS = (
    OSError,
    SyntaxError,
    Image.DecompressionBombError,
    Image.DecompressionBombWarning,
)


def _first_frame(content: bytes) -> tuple[str, int, int]:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                mime_type = Image.MIME.get(image.format or "", "")
                if mime_type not in SUPPORTED_MIME_TYPES:
                    raise ManifestError(f"unsupported image type {mime_type!r}")
                if image.width * image.height > MAX_PIXELS:
                    raise ManifestError("image exceeds the pixel limit")
                image.load()
                return mime_type, image.width, image.height
    except IMAGE_ERRORS as error:
        raise ManifestError(f"unreadable image: {error}") from error


def inspect_original(content: bytes, max_file_size: int) -> MediaRepresentation:
    mime_type, width, height = _first_frame(content)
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

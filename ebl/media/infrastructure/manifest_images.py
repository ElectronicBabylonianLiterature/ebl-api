import io
import warnings

from PIL import Image

from ebl.media.domain import MediaChecksum, MediaRepresentation
from ebl.media.infrastructure.backfill_images import checksum
from ebl.media.infrastructure.manifest_parsing import ManifestError

MAX_PIXELS = 40_000_000
SUPPORTED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}


def inspect_original(content: bytes) -> MediaRepresentation:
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
                width, height = image.width, image.height
    except (
        OSError,
        SyntaxError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as error:
        raise ManifestError(f"unreadable image: {error}") from error
    return MediaRepresentation(
        mime_type,
        width,
        height,
        len(content),
        MediaChecksum(value=checksum(io.BytesIO(content))),
    )

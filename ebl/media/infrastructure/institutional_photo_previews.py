import io
import warnings
from typing import BinaryIO

from PIL import Image, ImageOps

from ebl.media.application.backfill_plan import SourceRejected
from ebl.media.domain import MediaRepresentation
from ebl.media.infrastructure.backfill_jpeg import inspect_jpeg_structure


def scaled_jpeg_display(
    content: BinaryIO, original: MediaRepresentation, size: int, max_pixels: int
) -> bytes | None:
    """Decode a large single-scan baseline JPEG at a reduced native scale."""
    if original.mime_type != "image/jpeg":
        return None
    header = inspect_jpeg_structure(content, original.file_size)
    if not header.supports_scaled_decode:
        return None
    # libjpeg supports native scales of 1/2, 1/4 and 1/8. Choose a scale
    # from header dimensions, then verify the decoder actually accepted it.
    for divisor in (2, 4, 8):
        decoded_width = (header.width + divisor - 1) // divisor
        decoded_height = (header.height + divisor - 1) // divisor
        if decoded_width * decoded_height <= max_pixels:
            break
    else:
        return None
    try:
        with warnings.catch_warnings():
            # Pillow warns about the full canvas before draft() can scale it.
            # Its hard limit still applies and we bound the scaled dimensions.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(content, formats=["JPEG"]) as source:
                if source.size != (header.width, header.height):
                    raise ValueError("JPEG decoder dimensions differ from its header.")
                source.draft(
                    None,
                    (max(1, header.width // divisor), max(1, header.height // divisor)),
                )
                if source.width * source.height > max_pixels:
                    return None
                with ImageOps.exif_transpose(source) as oriented:
                    oriented.thumbnail((size, size))
                    with oriented.convert("RGB") as image, io.BytesIO() as output:
                        image.save(output, format="JPEG", quality=85, optimize=True)
                        return output.getvalue()
    except Image.DecompressionBombError:
        return None
    except (OSError, ValueError) as error:
        raise SourceRejected("blocked", "preview-decode-failed") from error
    finally:
        content.seek(0)

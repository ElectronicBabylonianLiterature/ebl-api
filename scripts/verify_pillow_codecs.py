from io import BytesIO
from tempfile import TemporaryFile
from typing import BinaryIO, cast

from PIL import Image, features

from ebl.media.application.backfill_plan import SourceRejected
from ebl.media.infrastructure.large_jpeg_validation import validate_large_jpeg


def verify_pillow_codecs() -> None:
    if not features.check_codec("jpg"):
        raise SystemExit("Pillow must provide JPEG support")
    if not features.check_codec("zlib"):
        raise SystemExit("Pillow must provide PNG support")
    if not features.check("webp"):
        raise SystemExit("Pillow must provide WebP support")
    if not features.check("littlecms2"):
        raise SystemExit("Pillow must provide ICC color management")
    for image_format in ("JPEG", "PNG", "WEBP"):
        with BytesIO() as content:
            with Image.new("RGB", (16, 12)) as original:
                original.save(content, format=image_format)
            content.seek(0)
            with Image.open(content) as image:
                image.load()
                if image.format != image_format:
                    raise SystemExit(f"Pillow must preserve {image_format} format")
                image.thumbnail((8, 8))
                if image.size != (8, 6):
                    raise SystemExit(f"Pillow must thumbnail {image_format} to 8x6")
                image.save(BytesIO(), format=image_format)
        print(f"{image_format}: encode, decode and thumbnail passed")


def verify_bounded_jpeg_decoder() -> None:
    with TemporaryFile() as document, Image.new("RGB", (16, 12)) as image:
        image.save(document, format="JPEG")
        try:
            validate_large_jpeg(cast(BinaryIO, document))
        except SourceRejected as error:
            raise SystemExit(
                f"Bounded JPEG decoder check failed: {error.reason}"
            ) from error
    print("JPEG: bounded djpeg validation passed")


if __name__ == "__main__":
    verify_pillow_codecs()
    verify_bounded_jpeg_decoder()

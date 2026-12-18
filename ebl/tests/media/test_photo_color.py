from io import BytesIO
from pathlib import Path
from struct import pack_into, unpack_from

import pytest
from PIL import Image, ImageCms

from ebl.fragmentarium.application.annotation_raster import run
from ebl.media.application.photo_color import display_pixels
from ebl.media.infrastructure.backfill_images import preview_bytes


def swapped_primaries() -> bytes:
    profile = bytearray(
        ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    )
    count = int.from_bytes(profile[128:132], "big")
    tags = {}
    for start in range(132, 132 + count * 12, 12):
        tag, offset = unpack_from(">4sI", profile, start)
        tags[tag] = (offset, start + 4)
    red, blue = tags[b"rXYZ"], tags[b"bXYZ"]
    pack_into(">I", profile, red[1], blue[0])
    pack_into(">I", profile, blue[1], red[0])
    return bytes(profile)


@pytest.mark.parametrize("tiled", [True, False])
def test_crops_and_previews_use_srgb_without_exif(tmp_path: Path, tiled: bool) -> None:
    exif = Image.Exif()
    exif[315] = "private"
    path = tmp_path / ("0-0" if tiled else "source")
    with Image.new("RGB", (20, 10), "red") as source:
        source.save(path, "PNG", icc_profile=swapped_primaries(), exif=exif)
    job = {
        "width": 20,
        "height": 10,
        "geometry": [(0, 0, 100, 100)],
        "tileSize": 20 if tiled else None,
        "mime": "image/png",
        "overview": False,
    }
    run(tmp_path, job)
    with path.open("rb") as content:
        preview = preview_bytes(content, 240)
    for result in (tmp_path / "0.png", BytesIO(preview)):
        with Image.open(result) as image:
            pixel = image.getpixel((0, 0))
            assert isinstance(pixel, tuple) and pixel[2] > 245 and pixel[0] < 10
            assert not image.getexif()
            assert "icc_profile" not in image.info


def test_alpha_survives_color_conversion() -> None:
    with Image.new("RGBA", (1, 1), (255, 0, 0, 76)) as source:
        source.info["icc_profile"] = swapped_primaries()
        converted = display_pixels(source)
        assert converted.getchannel("A").getpixel((0, 0)) == 76


def test_invalid_profile_does_not_break_untagged_fallback() -> None:
    with Image.new("RGB", (1, 1), "red") as source:
        source.info["icc_profile"] = b"bad"
        assert display_pixels(source).getpixel((0, 0)) == (255, 0, 0)

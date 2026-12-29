import hashlib
import io
from typing import BinaryIO
from unittest.mock import Mock, patch

import attr
import pytest
from PIL import Image, ImageOps

from ebl.media.domain import MediaChecksum, MediaRepresentation
from ebl.media.infrastructure import photo_tiles
from ebl.tests.media.tile_profiles import rgb_profile


def _jpeg(width: int = 17, height: int = 13, orientation: int = 1) -> bytes:
    exif = Image.Exif()
    exif[274] = orientation
    with Image.new("RGB", (width, height), "teal") as image, io.BytesIO() as data:
        image.save(data, "JPEG", exif=exif)
        return data.getvalue()


def _representation(
    content: bytes, width: int = 17, height: int = 13
) -> MediaRepresentation:
    return MediaRepresentation(
        "image/jpeg",
        width,
        height,
        len(content),
        MediaChecksum(value=hashlib.sha256(content).hexdigest()),
    )


def _reject(
    content: bytes, representation: MediaRepresentation, expected_error: str
) -> None:
    emit = Mock()
    with pytest.raises(ValueError, match=expected_error):
        photo_tiles.build_tiles(io.BytesIO(content), representation, emit)
    emit.assert_not_called()


def test_odd_rotated_coarse_edges_and_native_coordinates() -> None:
    content = _jpeg(10241, 5, 6)
    sizes: dict[tuple[int, int, int], tuple[int, int]] = {}

    def collect(divisor: int, x: int, y: int, png: bytes) -> None:
        key = (divisor, x, y)
        assert key not in sizes
        with Image.open(io.BytesIO(png)) as image:
            sizes[key] = image.size

    result = photo_tiles.build_tiles(
        io.BytesIO(content), _representation(content, 10241, 5), collect
    )
    assert result.info.max_divisor == 2
    assert (result.info.width, result.info.height) == (5, 10241)
    assert result.info.display_height == 5120
    assert len(sizes) == 32
    assert sizes[1, 0, 0] == (5, 512)
    assert sizes[1, 0, 20] == (5, 1)
    assert sizes[2, 0, 0] == (3, 512)
    assert sizes[2, 0, 10] == (3, 1)


def test_runaway_or_mismatched_original_never_reaches_decoder() -> None:
    content = _jpeg()
    representation = _representation(content)
    with patch.object(photo_tiles.subprocess, "run") as decode:
        _reject(content, attr.evolve(representation, checksum=None), "bounded JPEG")
        _reject(content, attr.evolve(representation, width=18), "geometry")
        _reject(content + b"extra", representation, "exceeds declared length")
        _reject(
            content,
            attr.evolve(representation, file_size=photo_tiles.MAX_BYTES + 1),
            "bounded JPEG",
        )
        _reject(
            content,
            attr.evolve(representation, width=60000, height=60000),
            "bounded JPEG",
        )
    decode.assert_not_called()


def _icc(chunk: bytes) -> bytes:
    payload = b"ICC_PROFILE\0" + chunk
    return b"\xff\xe2" + (len(payload) + 2).to_bytes(2, "big") + payload


@pytest.mark.parametrize(
    "segments",
    [
        _icc(b"\x01"),
        _icc(b"\x01\x01"),
        _icc(b"\x00\x01a"),
        _icc(b"\x02\x01a"),
        _icc(b"\x01\x02a"),
        _icc(b"\x01\x01a") * 2,
        _icc(b"\x01\x02a") + _icc(b"\x02\x03b"),
        _icc(b"\x01\x01junk"),
        pytest.param(
            _icc(b"\x01\x01" + rgb_profile()[:-1]), id="truncated-rgb-profile"
        ),
    ],
)
def test_reject_incomplete_or_conflicting_icc_metadata(segments: bytes) -> None:
    content = _jpeg()
    malformed = content[:2] + segments + content[2:]
    source = io.BytesIO(malformed)
    with pytest.raises(photo_tiles.InvalidTileProfileError):
        photo_tiles.verify_tile_profile(source, len(malformed))
    assert source.tell() == 0
    emit = Mock()
    with pytest.raises(photo_tiles.InvalidTileProfileError):
        photo_tiles.build_tiles(source, _representation(malformed), emit)
    emit.assert_not_called()


@pytest.mark.parametrize(
    "offset, replacement",
    [
        (16, b"GRAY"),
        (36, b"bad!"),
        (128, b"\xff" * 4),
        (136, b"\xff" * 4),
    ],
)
def test_complete_segments_still_require_a_usable_rgb_profile(offset, replacement):
    profile = bytearray(rgb_profile())
    profile[offset : offset + 4] = replacement
    content = _jpeg()
    bad = content[:2] + _icc(b"\x01\x01" + bytes(profile)) + content[2:]
    with patch.object(photo_tiles.subprocess, "run") as decode:
        _reject(bad, _representation(bad), "ICC")
    decode.assert_not_called()


def test_rgb_profile_on_grayscale_original_is_incompatible():
    with Image.new("L", (2, 2)) as image, io.BytesIO() as data:
        image.save(data, "JPEG", icc_profile=rgb_profile())
        with pytest.raises(photo_tiles.InvalidTileProfileError, match="incompatible"):
            photo_tiles.verify_tile_profile(data, len(data.getvalue()))
        assert data.tell() == 0


def test_profile_that_cannot_build_a_color_transform_is_permanently_rejected():
    profile = bytearray(rgb_profile())
    profile[12:16] = b"bad!"
    content = _jpeg()
    bad = content[:2] + _icc(b"\x01\x01" + bytes(profile)) + content[2:]
    with pytest.raises(photo_tiles.InvalidTileProfileError, match="Unusable"):
        photo_tiles.verify_tile_profile(io.BytesIO(bad), len(bad))


@pytest.mark.parametrize("extra", [0, 1])
def test_tile_profile_boundary_and_permanent_rejection(extra: int) -> None:
    source = io.BytesIO()
    with Image.new("RGB", (4, 4)) as image:
        image.save(source, "JPEG", icc_profile=rgb_profile(1024 * 1024 + extra))
    data = source.getvalue()
    if not extra:
        photo_tiles.verify_tile_profile(source, len(data))
    else:
        with pytest.raises(photo_tiles.UnsupportedTileSourceError, match="exceeds"):
            photo_tiles.verify_tile_profile(source, len(data))
        with pytest.raises(photo_tiles.UnsupportedTileSourceError, match="exceeds"):
            photo_tiles.build_tiles(
                io.BytesIO(data), _representation(data, 4, 4), Mock()
            )
    assert source.tell() == 0


def test_oversized_profile_and_invalid_orientation_fail_before_decode() -> None:
    with Image.new("RGB", (2, 2)) as image, io.BytesIO() as data:
        image.save(data, "JPEG", icc_profile=b"x" * (1024 * 1024 + 1))
        content = data.getvalue()
    _reject(content, _representation(content, 2, 2), "ICC profile exceeds 1 MiB")
    invalid = _jpeg(orientation=9)
    _reject(invalid, _representation(invalid), "invalid-exif-orientation")


def test_overview_budget_and_encoded_document_limit() -> None:
    content = _jpeg()
    representation = _representation(content)
    with patch.object(photo_tiles, "MAX_RASTER_PIXELS", 1):
        _reject(content, representation, "No bounded overview")
    with patch.object(photo_tiles, "MAX_OVERVIEW_BYTES", 1):
        _reject(content, representation, "cache document limit")


def test_oversized_overview_shrinks_without_resampling_native_tiles() -> None:
    profile = rgb_profile()
    exif = Image.Exif()
    exif[274] = 6
    with Image.new("RGB", (4096, 1536), "teal") as image, io.BytesIO() as data:
        with Image.new("RGB", (580, 310), "red") as corner:
            image.paste(corner, (0, 0))
        image.save(data, "JPEG", exif=exif, icc_profile=profile)
        content = data.getvalue()
    limit = 16 * 1024
    native = set()
    with (
        Image.open(io.BytesIO(content)) as raw,
        ImageOps.exif_transpose(raw) as upright,
    ):

        def verify(divisor: int, x: int, y: int, png: bytes) -> None:
            if divisor != 1:
                return
            native.add((x, y))
            box = (512 * x, 512 * y, 512 * (x + 1), 512 * (y + 1))
            with Image.open(io.BytesIO(png)) as tile, upright.crop(box) as expected:
                assert tile.tobytes() == expected.tobytes()

        with patch.object(photo_tiles, "MAX_OVERVIEW_BYTES", limit):
            built = photo_tiles.build_tiles(
                io.BytesIO(content), _representation(content, 4096, 1536), verify
            )
    info = built.info
    assert (info.width, info.height) == (1536, 4096)
    assert native == {(x, y) for x in range(3) for y in range(8)}
    assert info.max_divisor == 2
    assert len(built.overview) <= limit
    assert 1024 <= info.display_height < 1536
    assert info.display_width * 8 == info.display_height * 3
    with Image.open(io.BytesIO(built.overview)) as overview:
        assert overview.size == (info.display_width, info.display_height)
        assert overview.info["icc_profile"] == profile


@pytest.mark.parametrize("output", [b"invalid", b"P6\n9 7\n255\n"])
def test_invalid_decoder_output_never_yields_tiles(output: bytes) -> None:
    content = _jpeg()
    expected_error = (
        "declared dimensions" if output == b"invalid" else "Incomplete decoder"
    )

    def fake_decode(*args: object, stdout: BinaryIO, **kwargs: object) -> None:
        stdout.write(output)

    with patch.object(photo_tiles.subprocess, "run", side_effect=fake_decode):
        _reject(content, _representation(content), expected_error)

"""Offline-only generation. Stream native JPEG samples in strips, then encode PNG."""

import hashlib
import io
import subprocess
from collections.abc import Callable
from tempfile import TemporaryFile
from typing import IO, BinaryIO, Literal, cast

from PIL import Image

from ebl.media.application.media_tiles import TileSet
from ebl.media.domain import MediaRepresentation
from ebl.media.infrastructure.backfill_jpeg import inspect_jpeg_structure
from ebl.media.infrastructure.backfill_jpeg_segments import read_marker, read_payload
from ebl.media.infrastructure.media_binary_validation import MAX_RASTER_PIXELS

TILE_SIZE = 512
MAX_BYTES = 512 * 1024 * 1024
MAX_PIXELS = 512_000_000
TileSink = Callable[[int, int, int, bytes], None]
_TRANSPOSE = {
    2: Image.FLIP_LEFT_RIGHT,
    3: Image.ROTATE_180,
    4: Image.FLIP_TOP_BOTTOM,
    5: Image.TRANSPOSE,
    6: Image.ROTATE_270,
    7: Image.TRANSVERSE,
    8: Image.ROTATE_90,
}


def _metadata(content: BinaryIO, size: int) -> tuple[int, bytes | None]:
    content.seek(2)
    orientation = 1
    chunks: dict[int, bytes] = {}
    count = 0
    while (marker := read_marker(content)) != 0xDA:
        data = read_payload(content, size)
        if marker == 0xE1 and data.startswith(b"Exif\0\0"):
            exif = Image.Exif()
            exif.load(data)
            orientation = int(exif.get(274, 1))
        if marker == 0xE2 and data.startswith(b"ICC_PROFILE\0"):
            if len(data) < 14:
                raise ValueError("Invalid ICC profile")
            count = data[13]
            chunks[data[12]] = data[14:]
    if orientation not in range(1, 9) or set(chunks) != set(range(1, count + 1)):
        raise ValueError("Inconsistent JPEG metadata")
    profile = b"".join(chunks[i] for i in sorted(chunks))
    if len(profile) > 1024 * 1024:
        raise ValueError("Review oversized ICC profile before making tiles")
    return orientation, profile or None


def _oriented(image: Image.Image, orientation: int) -> Image.Image:
    if orientation == 1:
        return image
    method = cast(Literal[0, 1, 2, 3, 4, 5, 6], _TRANSPOSE[orientation])
    return image.transpose(method)


def _strips(
    raw: IO[bytes],
    width: int,
    height: int,
    orientation: int,
    profile: bytes | None,
    divisor: int,
    emit: TileSink,
) -> None:
    reverse = orientation in (3, 4, 6, 7)
    vertical = orientation >= 5
    offset = 0
    while offset < height:
        rows = min(TILE_SIZE, height - offset)
        if reverse and offset == 0:
            rows = height % TILE_SIZE or TILE_SIZE
        start = height - offset - rows if reverse else offset
        with Image.frombytes("RGB", (width, rows), raw.read(width * rows * 3)) as band:
            with _oriented(band, orientation) as strip:
                for pos in range(0, width, TILE_SIZE):
                    end = min(pos + TILE_SIZE, width)
                    box = (0, pos, rows, end) if vertical else (pos, 0, end, rows)
                    x, y = (start, pos) if vertical else (pos, start)
                    with strip.crop(box) as tile, io.BytesIO() as data:
                        tile.save(data, "PNG", compress_level=2, icc_profile=profile)
                        emit(divisor, x // TILE_SIZE, y // TILE_SIZE, data.getvalue())
        offset += rows


def _decode(
    source: BinaryIO, raw: IO[bytes], divisor: int, width: int, height: int
) -> None:
    source.seek(0, 2)
    source.seek(0)
    subprocess.run(
        [
            "djpeg",
            "-strict",
            "-maxmemory",
            "256m",
            "-maxscans",
            "100",
            "-rgb",
            "-pnm",
            "-scale",
            f"1/{divisor}",
        ],
        stdin=source,
        stdout=raw,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=120,
    )
    raw.seek(0)
    if (raw.readline(20), raw.readline(40), raw.readline(20)) != (
        b"P6\n",
        f"{width} {height}\n".encode(),
        b"255\n",
    ):
        raise ValueError("Decoder output differs from declared dimensions")
    start = raw.tell()
    if raw.seek(0, 2) != start + width * height * 3:
        raise ValueError("Incomplete decoder output")
    raw.seek(start)


def _overview(
    raw: IO[bytes], width: int, height: int, orientation: int, profile: bytes | None
) -> tuple[bytes, int, int]:
    if width * height > MAX_RASTER_PIXELS:
        raise ValueError("Preview decode budget exceeded")
    with Image.frombytes(
        "RGB", (width, height), raw.read(width * height * 3)
    ) as decoded:
        with _oriented(decoded, orientation) as view:
            view.thumbnail((5120, 5120), Image.LANCZOS)
            with io.BytesIO() as data:
                view.save(data, "JPEG", quality=92, subsampling=0, icc_profile=profile)
                if data.tell() > 14 * 1024 * 1024:
                    raise ValueError("Overview exceeds the cache document limit")
                return data.getvalue(), view.width, view.height


def _prepare_overview(
    source: BinaryIO,
    representation: MediaRepresentation,
    orientation: int,
    profile: bytes | None,
) -> tuple[bytes, int, int]:
    for divisor in (2, 4, 8):
        scaled_width, scaled_height = (
            (v + divisor - 1) // divisor
            for v in (representation.width, representation.height)
        )
        if scaled_width * scaled_height <= MAX_RASTER_PIXELS:
            with TemporaryFile() as raw:
                _decode(source, raw, divisor, scaled_width, scaled_height)
                return _overview(raw, scaled_width, scaled_height, orientation, profile)
    raise ValueError("No bounded overview")


def build_tiles(
    original: BinaryIO, representation: MediaRepresentation, emit: TileSink
) -> tuple[TileSet, bytes]:
    checksum = representation.checksum
    if (
        checksum is None
        or representation.mime_type != "image/jpeg"
        or representation.file_size > MAX_BYTES
        or representation.width * representation.height > MAX_PIXELS
    ):
        raise ValueError("Expected bounded JPEG with SHA-256")
    with TemporaryFile() as temp:
        source = cast(BinaryIO, temp)
        digest = hashlib.sha256()
        while chunk := original.read(1024 * 1024):
            if source.tell() + len(chunk) > representation.file_size:
                raise ValueError("Original exceeds declared length")
            source.write(chunk)
            digest.update(chunk)
        if (
            source.tell() != representation.file_size
            or digest.hexdigest() != checksum.value
        ):
            raise ValueError("Original checksum mismatch")
        header = inspect_jpeg_structure(source, representation.file_size)
        if (header.width, header.height) != (
            representation.width,
            representation.height,
        ) or header.frames != 1:
            raise ValueError("Unexpected JPEG geometry")
        orientation, profile = _metadata(source, representation.file_size)
        overview, display_width, display_height = _prepare_overview(
            source, representation, orientation, profile
        )
        width, height = (
            (representation.height, representation.width)
            if orientation >= 5
            else (representation.width, representation.height)
        )
        maximum = 1
        for divisor in (1, 2, 4, 8):
            scaled_width, scaled_height = (
                (v + divisor - 1) // divisor
                for v in (representation.width, representation.height)
            )
            if divisor > 1 and max(scaled_width, scaled_height) <= max(
                display_width, display_height
            ):
                break
            with TemporaryFile() as raw:
                _decode(source, raw, divisor, scaled_width, scaled_height)
                _strips(
                    raw,
                    scaled_width,
                    scaled_height,
                    orientation,
                    profile,
                    divisor,
                    emit,
                )
            maximum = divisor
        return TileSet(
            width, height, maximum, display_width, display_height, TILE_SIZE
        ), overview

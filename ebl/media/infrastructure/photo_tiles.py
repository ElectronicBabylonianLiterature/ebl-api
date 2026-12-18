"""Offline-only generation. Stream native JPEG samples in strips, then encode PNG."""

import hashlib
import io
import subprocess
from collections.abc import Callable
from tempfile import TemporaryFile
from typing import IO, BinaryIO, cast

import attr
from PIL import Image, ImageOps

from ebl.media.application.media_tiles import TileSet
from ebl.media.application.media_runtime import (
    MAX_TILE_SOURCE_BYTES as MAX_BYTES,
    MAX_TILE_SOURCE_PIXELS as MAX_PIXELS,
    MAX_DISPLAY_BYTES as MAX_OVERVIEW_BYTES,
    MAX_DISPLAY_EDGE,
)
from ebl.media.domain import MediaRepresentation
from ebl.media.infrastructure.backfill_jpeg import inspect_jpeg_structure
from ebl.media.infrastructure.backfill_jpeg_segments import read_marker, read_payload
from ebl.media.infrastructure.media_binary_validation import MAX_RASTER_PIXELS

TILE_SIZE = 512
TileSink = Callable[[int, int, int, bytes], None]


class UnsupportedTileSourceError(ValueError):
    """The original can be archived but cannot be tiled without modification."""


class InvalidTileProfileError(UnsupportedTileSourceError):
    """The embedded ICC segments do not form a complete profile."""


@attr.s(auto_attribs=True, frozen=True)
class BuiltTiles:
    info: TileSet
    overview: bytes


@attr.s(auto_attribs=True, frozen=True)
class _Metadata:
    orientation: int
    profile: bytes | None


@attr.s(auto_attribs=True, frozen=True)
class _Overview:
    content: bytes
    width: int
    height: int


def _metadata(content: BinaryIO, size: int) -> _Metadata:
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
            if (
                len(data) <= 14
                or not 1 <= data[12] <= data[13]
                or data[12] in chunks
                or (chunks and count != data[13])
            ):
                raise InvalidTileProfileError("Invalid ICC profile")
            count = data[13]
            chunks[data[12]] = data[14:]
    if len(chunks) != count:
        raise InvalidTileProfileError("Incomplete ICC profile")
    if orientation not in range(1, 9):
        raise ValueError("Inconsistent JPEG metadata")
    if sum(map(len, chunks.values())) > 1024 * 1024:
        raise UnsupportedTileSourceError("JPEG tile ICC profile exceeds 1 MiB")
    profile = b"".join(chunks[i] for i in sorted(chunks))
    return _Metadata(orientation, profile or None)


def verify_tile_profile(content: BinaryIO, size: int) -> None:
    """Check JPEG metadata during upload validation without decoding tiles."""
    try:
        _metadata(content, size)
    finally:
        content.seek(0)


def _oriented(image: Image.Image, orientation: int) -> Image.Image:
    if orientation == 1:
        return image
    image.getexif()[274] = orientation
    return ImageOps.exif_transpose(image)


def _strips(
    raw: IO[bytes],
    size: tuple[int, int],
    metadata: _Metadata,
    divisor: int,
    emit: TileSink,
) -> None:
    width, height = size
    reverse = metadata.orientation in (3, 4, 6, 7)
    vertical = metadata.orientation >= 5
    offset = 0
    while offset < height:
        rows = min(TILE_SIZE, height - offset)
        if reverse and offset == 0:
            rows = height % TILE_SIZE or TILE_SIZE
        start = height - offset - rows if reverse else offset
        with Image.frombytes("RGB", (width, rows), raw.read(width * rows * 3)) as band:
            with _oriented(band, metadata.orientation) as strip:
                for left in range(0, width, TILE_SIZE):
                    end = min(left + TILE_SIZE, width)
                    box = (0, left, rows, end) if vertical else (left, 0, end, rows)
                    x, y = (start, left) if vertical else (left, start)
                    with strip.crop(box) as tile, io.BytesIO() as data:
                        tile.save(
                            data, "PNG", compress_level=2, icc_profile=metadata.profile
                        )
                        emit(divisor, x // TILE_SIZE, y // TILE_SIZE, data.getvalue())
        offset += rows


def _decode(
    source: BinaryIO, raw: IO[bytes], divisor: int, size: tuple[int, int]
) -> None:
    width, height = size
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


def _overview(raw: IO[bytes], size: tuple[int, int], metadata: _Metadata) -> _Overview:
    resampling = getattr(Image, "Resampling", None)
    assert resampling is not None, "Tile generation requires Pillow with Resampling"
    width, height = size
    with Image.frombytes("RGB", size, raw.read(width * height * 3)) as decoded:
        with _oriented(decoded, metadata.orientation) as view:
            view.thumbnail((MAX_DISPLAY_EDGE, MAX_DISPLAY_EDGE), resampling.LANCZOS)
            with io.BytesIO() as data:
                view.save(
                    data,
                    "JPEG",
                    quality=92,
                    subsampling=0,
                    icc_profile=metadata.profile,
                )
                if data.tell() > MAX_OVERVIEW_BYTES:
                    raise ValueError("Overview exceeds the cache document limit")
                return _Overview(data.getvalue(), view.width, view.height)


def _scaled_size(representation: MediaRepresentation, divisor: int) -> tuple[int, int]:
    return (
        (representation.width + divisor - 1) // divisor,
        (representation.height + divisor - 1) // divisor,
    )


def _prepare_overview(
    source: BinaryIO,
    representation: MediaRepresentation,
    metadata: _Metadata,
) -> _Overview:
    for divisor in (2, 4, 8):
        size = _scaled_size(representation, divisor)
        if size[0] * size[1] <= MAX_RASTER_PIXELS:
            with TemporaryFile() as raw:
                _decode(source, raw, divisor, size)
                return _overview(raw, size, metadata)
    raise ValueError("No bounded overview")


def build_tiles(
    original: BinaryIO, representation: MediaRepresentation, emit: TileSink
) -> BuiltTiles:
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
        metadata = _metadata(source, representation.file_size)
        overview = _prepare_overview(source, representation, metadata)
        width, height = (
            (representation.height, representation.width)
            if metadata.orientation >= 5
            else (representation.width, representation.height)
        )
        maximum = 1
        for divisor in (1, 2, 4, 8):
            size = _scaled_size(representation, divisor)
            if divisor > 1 and max(size) <= max(overview.width, overview.height):
                break
            with TemporaryFile() as raw:
                _decode(source, raw, divisor, size)
                _strips(raw, size, metadata, divisor, emit)
            maximum = divisor
        info = TileSet(
            width, height, maximum, overview.width, overview.height, TILE_SIZE
        )
        return BuiltTiles(info, overview.content)

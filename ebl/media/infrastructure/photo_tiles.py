"""Offline-only generation. Stream native JPEG samples in strips, then encode PNG."""

import hashlib
import io
import subprocess
from collections.abc import Callable
from tempfile import TemporaryFile
from typing import BinaryIO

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
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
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
    return image.transpose(_TRANSPOSE[orientation]) if orientation != 1 else image


def _strips(
    raw: BinaryIO,
    width: int,
    height: int,
    orientation: int,
    profile: bytes | None,
    divisor: int,
    emit: TileSink,
) -> None:
    # Align the short edge with the right/bottom of the *oriented* image.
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
    source: BinaryIO, raw: BinaryIO, divisor: int, width: int, height: int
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
    raw: BinaryIO, width: int, height: int, orientation: int, profile: bytes | None
) -> tuple[bytes, int, int]:
    if width * height > MAX_RASTER_PIXELS:
        raise ValueError("Preview decode budget exceeded")
    with Image.frombytes(
        "RGB", (width, height), raw.read(width * height * 3)
    ) as decoded:
        with _oriented(decoded, orientation) as view:
            view.thumbnail((5120, 5120), Image.Resampling.LANCZOS)
            with io.BytesIO() as data:
                view.save(data, "JPEG", quality=92, subsampling=0, icc_profile=profile)
                if data.tell() > 14 * 1024 * 1024:
                    raise ValueError("Overview exceeds the cache document limit")
                return data.getvalue(), view.width, view.height


def build_tiles(
    original: BinaryIO, rep: MediaRepresentation, emit: TileSink
) -> tuple[TileSet, bytes]:
    if (
        not rep.checksum
        or rep.mime_type != "image/jpeg"
        or rep.file_size > MAX_BYTES
        or rep.width * rep.height > MAX_PIXELS
    ):
        raise ValueError("Expected bounded JPEG with SHA-256")
    with TemporaryFile() as source:
        digest = hashlib.sha256()
        while chunk := original.read(1024 * 1024):
            if source.tell() + len(chunk) > rep.file_size:
                raise ValueError("Original exceeds declared length")
            source.write(chunk)
            digest.update(chunk)
        if source.tell() != rep.file_size or digest.hexdigest() != rep.checksum.value:
            raise ValueError("Original checksum mismatch")
        header = inspect_jpeg_structure(source, rep.file_size)
        if (header.width, header.height) != (
            rep.width,
            rep.height,
        ) or header.frames != 1:
            raise ValueError("Unexpected JPEG geometry")
        orientation, profile = _metadata(source, rep.file_size)
        for divisor in (2, 4, 8):
            w, h = ((v + divisor - 1) // divisor for v in (rep.width, rep.height))
            if w * h <= MAX_RASTER_PIXELS:
                with TemporaryFile() as raw:
                    _decode(source, raw, divisor, w, h)
                    overview, dw, dh = _overview(raw, w, h, orientation, profile)
                break
        else:
            raise ValueError("No bounded overview")
        width, height = (
            (rep.height, rep.width) if orientation >= 5 else (rep.width, rep.height)
        )
        maximum = 1
        for divisor in (1, 2, 4, 8):
            w, h = ((v + divisor - 1) // divisor for v in (rep.width, rep.height))
            if divisor > 1 and max(w, h) <= max(dw, dh):
                break
            with TemporaryFile() as raw:
                _decode(source, raw, divisor, w, h)
                _strips(raw, w, h, orientation, profile, divisor, emit)
            maximum = divisor
        return TileSet(width, height, maximum, dw, dh, TILE_SIZE), overview

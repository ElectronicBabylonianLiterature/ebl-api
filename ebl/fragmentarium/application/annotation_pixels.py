"""Half-open rectangles in the upright, full-resolution pixel grid."""

from collections.abc import Iterator, Sequence
from math import isfinite

from ebl.fragmentarium.domain.annotation_geometry import (
    Box,
    GeometryValues,
    Size,
    edges,
)

BATCH_LIMIT_EXIT = 42
OUTPUT_LIMIT_EXIT = 43


class CropBatchLimit(ValueError):
    pass


class CropOutputLimit(CropBatchLimit):
    """Only the encoded output exceeded its budget."""


MAX_BOXES = 4096
MAX_CROP_PIXELS = 2_500_000
MAX_BATCH_PIXELS = 32_000_000
MAX_TILE_PIXELS = 160_000_000
MAX_TILE_BYTES = 256 * 1024 * 1024
MAX_OUTPUT_BYTES = 32 * 1024 * 1024
MAX_DETECTION_SIDE = 2560


def regions(size: Size, geometries: Sequence[GeometryValues]) -> list[Box]:
    if len(geometries) > MAX_BOXES:
        raise ValueError("Too many changed annotation boxes.")
    total = 0
    boxes = []
    for geometry in geometries:
        x, y, w, h = geometry
        if (
            not all(isfinite(v) for v in geometry)
            or min(x, y) < 0
            or min(w, h) <= 0
            or max(x + w, y + h) > 100 + 1e-9
        ):
            raise ValueError("Annotation outside the photo.")
        box = edges(size, geometry)
        left, top, right, bottom = box
        pixels = (right - left) * (bottom - top)
        total += pixels
        if not pixels:
            raise ValueError("Annotation smaller than one pixel.")
        if pixels > MAX_CROP_PIXELS:
            raise ValueError("Annotation exceeds the pixel budget of 2.5 MP per box.")
        if total > MAX_BATCH_PIXELS:
            raise CropBatchLimit(
                "Annotation crops exceed the pixel budget of 32 MP per save."
            )
        boxes.append(box)
    return boxes


def positions(box: Box, step: int) -> Iterator[Size]:
    left, top, right, bottom = box
    for y in range(top // step, (bottom - 1) // step + 1):
        for x in range(left // step, (right - 1) // step + 1):
            yield x, y


def required_tiles(boxes: Sequence[Box], step: int) -> set[Size]:
    required: set[Size] = set()
    for box in boxes:
        required.update(positions(box, step))
        if len(required) * step * step > MAX_TILE_PIXELS:
            raise CropBatchLimit("Too many native photo tiles. Save fewer changes.")
    return required


def checked_tile_bytes(total: int, length: int) -> int:
    if length > 3 * 1024 * 1024 or total + length > MAX_TILE_BYTES:
        raise CropBatchLimit("Native tiles exceed the byte limit. Save fewer changes.")
    return total + length

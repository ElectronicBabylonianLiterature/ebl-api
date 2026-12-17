"""Half-open rectangles in the upright, full-resolution pixel grid."""

from collections.abc import Iterator, Sequence
from math import isfinite

Size = tuple[int, int]
Box = tuple[int, int, int, int]
GeometryValues = tuple[float, float, float, float]
MAX_BOXES = 4096
MAX_CROP_PIXELS = 2_500_000
MAX_BATCH_PIXELS = 32_000_000
MAX_OUTPUT_BYTES = 32 * 1024 * 1024
MAX_DETECTION_SIDE = 2560


def edges(size: Size, geometry: GeometryValues) -> Box:
    width, height = size
    x, y, w, h = geometry
    return (
        round(x / 100 * width),
        round(y / 100 * height),
        round((x + w) / 100 * width),
        round((y + h) / 100 * height),
    )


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
        if pixels > MAX_CROP_PIXELS or total > MAX_BATCH_PIXELS:
            raise ValueError("Annotation crops exceed the pixel budget.")
        boxes.append(box)
    return boxes


def positions(box: Box, step: int) -> Iterator[Size]:
    left, top, right, bottom = box
    for y in range(top // step, (bottom - 1) // step + 1):
        for x in range(left // step, (right - 1) // step + 1):
            yield x, y

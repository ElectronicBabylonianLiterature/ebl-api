"""Short-lived, resource-limited raster process. No database or HTTP access."""

import json
from functools import lru_cache
from pathlib import Path
import sys
import warnings

from PIL import Image, ImageOps

from ebl.fragmentarium.application.annotation_limits import limit_resources
from ebl.fragmentarium.application.annotation_pixels import (
    BATCH_LIMIT_EXIT,
    CropBatchLimit,
    CropOutputLimit,
    MAX_DETECTION_SIDE,
    MAX_OUTPUT_BYTES,
    OUTPUT_LIMIT_EXIT,
    positions,
    regions,
)
from ebl.fragmentarium.domain.annotation_geometry import Box, Size
from ebl.media.application.photo_frame import photo_orientation, validate_photo_frame
from ebl.media.domain.representations import MAX_RASTER_PIXELS

FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}


def decode(path: Path, mime: str, size: Size, *, canonical: bool) -> Image.Image:
    formats = [FORMATS[mime]]
    with Image.open(path, formats=formats) as source:
        validate_photo_frame(source)
        if source.size != size or source.width * source.height > MAX_RASTER_PIXELS:
            raise ValueError("Invalid raster dimensions")
        source.verify()
    with Image.open(path, formats=formats) as image:
        image.load()
        orientation = photo_orientation(image)
        if canonical and orientation != 1:
            raise ValueError("Invalid raster orientation")
        if canonical and image.mode != "RGB":
            raise ValueError("Expected RGB tile or overview")
        normalized = image if orientation == 1 else ImageOps.exif_transpose(image)
        if "transparency" in normalized.info or normalized.mode in ("P", "PA"):
            normalized = normalized.convert("RGBA")
        elif normalized.mode == "CMYK":
            normalized = normalized.convert("RGB")
        normalized.info.clear()
        return normalized


class NativeFrame:
    def __init__(self, path: Path, size: Size, step: int):
        self.path = path
        self.size = size
        self.step = step
        self.tile = lru_cache(maxsize=32)(self._tile)

    def _tile(self, x: int, y: int) -> Image.Image:
        width, height = self.size
        size = (
            min(self.step, width - x * self.step),
            min(self.step, height - y * self.step),
        )
        return decode(self.path / f"{x}-{y}", "image/png", size, canonical=True)

    def crop(self, box: Box) -> Image.Image:
        left, top, right, bottom = box
        result = Image.new("RGB", (right - left, bottom - top))
        for x, y in positions(box, self.step):
            result.paste(self.tile(x, y), (x * self.step - left, y * self.step - top))
        return result


def write_crops(path: Path, frame: NativeFrame | Image.Image, geometry: list) -> None:
    boxes = regions(frame.size, geometry)
    order = list(range(len(boxes)))
    if isinstance(frame, NativeFrame):
        step = frame.step
        order.sort(key=lambda i: (boxes[i][1] // step, boxes[i][0] // step))
    total = 0
    for index in order:
        output = path / f"{index}.png"
        with frame.crop(boxes[index]) as crop:
            crop.save(output, "PNG", compress_level=2)
        total += output.stat().st_size
        if total > MAX_OUTPUT_BYTES:
            raise CropOutputLimit("Crop output exceeds the batch limit")


def run(path: Path, job: dict) -> None:
    size = (job["width"], job["height"])
    if job.get("tileSize"):
        native = NativeFrame(path, size, job["tileSize"])
        write_crops(path, native, job["geometry"])
        return
    with decode(path / "source", job["mime"], size, canonical=job["overview"]) as image:
        if "geometry" in job:
            write_crops(path, image, job["geometry"])
        else:
            if not job["overview"]:
                (path / "frame.json").write_text(json.dumps(image.size))
            image.thumbnail((MAX_DETECTION_SIDE, MAX_DETECTION_SIDE))
            with image.convert("RGB") as rgb:
                rgb.save(path / "detection.png", "PNG", compress_level=2)


if __name__ == "__main__":
    limit_resources(memory_mib=768, cpu_seconds=12, file_bytes=MAX_OUTPUT_BYTES)
    warnings.simplefilter("error", Image.DecompressionBombWarning)
    try:
        run(Path(sys.argv[1]), json.load(sys.stdin))
    except CropOutputLimit:
        raise SystemExit(OUTPUT_LIMIT_EXIT) from None
    except CropBatchLimit:
        raise SystemExit(BATCH_LIMIT_EXIT) from None

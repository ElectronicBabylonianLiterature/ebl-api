"""Prepare immutable owned photos for detection and native-resolution sign crops."""

from base64 import b64encode
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from time import monotonic

import attr
import pymongo

from ebl.ebl_ai_client import EblAiApiError, EblAiClient
from ebl.errors import DataError, ServiceBusyError
from ebl.fragmentarium.application.annotation_pixels import (
    BATCH_LIMIT_EXIT,
    CropBatchLimit,
    CropOutputLimit,
    MAX_BOXES,
    MAX_OUTPUT_BYTES,
    OUTPUT_LIMIT_EXIT,
    checked_tile_bytes,
    regions,
    required_tiles,
)
from ebl.fragmentarium.application.cropped_sign_image import Base64
from ebl.fragmentarium.domain.annotation import Annotation, Annotations
from ebl.fragmentarium.domain.annotation_geometry import GeometryValues
from ebl.media.application.media_stored import StoredMedia
from ebl.media.application.media_tiles import PinnedTiles
from ebl.media.domain import MediaType
from ebl.media.domain.representations import MAX_RASTER_PIXELS
from ebl.media.application.media_runtime import (
    MAX_SOURCE_BYTES,
    MediaRuntime,
    MAX_TILE_SOURCE_BYTES,
    MAX_DISPLAY_BYTES,
    MAX_TILE_SOURCE_PIXELS,
    valid_tiles,
)
from ebl.transliteration.domain.museum_number import MuseumNumber

IMAGE_TIMEOUT = 20
_SLOTS = BoundedSemaphore(2)


def _tiles(path: Path, pinned: PinnedTiles, geometry: Sequence[GeometryValues]) -> dict:
    info = pinned.info
    size = info.width, info.height
    step = info.tile_size
    required = required_tiles(regions(size, geometry), step)
    total = 0
    for (x, y), png in pinned.native_tiles(required):
        total = checked_tile_bytes(total, len(png))
        (path / f"{x}-{y}").write_bytes(png)
    return {"width": info.width, "height": info.height, "tileSize": step}


def _overview(path: Path, pinned: PinnedTiles) -> dict:
    info = pinned.info
    data = pinned.overview()
    if len(data) > MAX_DISPLAY_BYTES:
        raise ValueError("Photo overview exceeds the byte limit.")
    (path / "source").write_bytes(data)
    return {
        "width": info.display_width,
        "height": info.display_height,
        "mime": "image/jpeg",
        "overview": True,
    }


def _verify_current(pinned: PinnedTiles | None) -> None:
    if pinned:
        with pymongo.timeout(3):
            pinned.verify_current()


def _raster(path: Path, job: dict, deadline: float) -> None:
    try:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "ebl.fragmentarium.application.annotation_raster",
                str(path),
            ],
            input=json.dumps(job, allow_nan=False).encode(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=max(0, deadline - monotonic()),
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError(
            "Photo processing timed out. Retry with fewer changes."
        ) from error
    except subprocess.CalledProcessError as error:
        if error.returncode == OUTPUT_LIMIT_EXIT:
            raise CropOutputLimit("Crop output exceeds the batch limit.") from error
        if error.returncode == BATCH_LIMIT_EXIT:
            raise CropBatchLimit("Crop batch exceeds processing limits.") from error
        raise ValueError(
            "Invalid photo, tiles or crop dimensions, or processing limit exceeded."
        ) from error


@attr.s(auto_attribs=True, frozen=True)
class AnnotationImages:
    runtime: MediaRuntime
    client: EblAiClient

    def _original(self, path: Path, stored: StoredMedia) -> dict:
        handle = stored.representations.original
        rep = handle.representation
        expected = rep.checksum
        if not expected or rep.file_size > MAX_SOURCE_BYTES:
            raise ValueError("Expected a bounded photo with a checksum.")
        opened = self.runtime.store.open_representation(handle)
        digest = sha256()
        with closing(opened.content) as stream, (path / "source").open("wb") as target:
            if opened.media_id != stored.media.id or opened.representation != rep:
                raise ValueError("Photo changed. Reload and retry.")
            while chunk := stream.read(65536):
                if target.tell() + len(chunk) > rep.file_size:
                    raise ValueError("Photo exceeds its declared length.")
                target.write(chunk)
                digest.update(chunk)
            if target.tell() != rep.file_size or digest.hexdigest() != expected.value:
                raise ValueError("Photo length or checksum mismatch.")
        return {
            "width": rep.width,
            "height": rep.height,
            "mime": rep.mime_type,
            "overview": False,
        }

    def _pin(self, stored: StoredMedia) -> PinnedTiles | None:
        handle = stored.representations.original
        rep = handle.representation
        exceeds_budget = (
            rep.file_size > MAX_TILE_SOURCE_BYTES
            or rep.width * rep.height > MAX_TILE_SOURCE_PIXELS
        )
        if (
            stored.media.type is not MediaType.PHOTO
            or not rep.checksum
            or exceeds_budget
            or not self.runtime.store.is_owned(handle)
        ):
            raise ValueError("An owned, checksummed photo is required.")
        if rep.width * rep.height <= MAX_RASTER_PIXELS:
            return None
        if not self.runtime.tiles or rep.mime_type != "image/jpeg":
            raise ValueError("Prepare verified photo tiles first.")
        pinned = self.runtime.tiles.pin(stored.media)
        if not valid_tiles(rep, pinned.info):
            raise ValueError("Tile frame does not match the photo. Rebuild tiles.")
        return pinned

    @contextmanager
    def _prepare(
        self, stored: StoredMedia, annotations: Sequence[Annotation] | None
    ) -> Iterator[tuple[Path, PinnedTiles | None]]:
        if not _SLOTS.acquire(timeout=2):
            raise ServiceBusyError("Photo processing is busy. Please retry.")
        try:
            with TemporaryDirectory() as directory:
                deadline = monotonic() + IMAGE_TIMEOUT
                path = Path(directory)
                with pymongo.timeout(IMAGE_TIMEOUT):
                    pinned = self._pin(stored)
                    geometry = [attr.astuple(a.geometry) for a in annotations or ()]
                    if not pinned:
                        job = self._original(path, stored)
                    elif annotations is None:
                        job = _overview(path, pinned)
                    else:
                        job = _tiles(path, pinned, geometry)
                if annotations is not None:
                    job["geometry"] = geometry
                _raster(path, job, deadline)
                yield path, pinned
        finally:
            _SLOTS.release()

    def generate(self, number: MuseumNumber, stored: StoredMedia) -> Annotations:
        try:
            with self._prepare(stored, None) as (path, pinned):
                png = (path / "detection.png").read_bytes()
                size = (
                    (pinned.info.width, pinned.info.height)
                    if pinned
                    else json.loads((path / "frame.json").read_text())
                )
            # The detector has its own concurrency limit. Free the raster slot
            # and temporary files before waiting for a network response.
            annotations = self.client.generate_annotations(number, png)
        except EblAiApiError as error:
            raise DataError(
                "Sign detection failed. Retry or annotate manually."
            ) from error
        except ValueError as error:
            raise DataError(
                "Verify the photo and its tiles before detection."
            ) from error
        try:
            boxes = regions(
                size, [attr.astuple(a.geometry) for a in annotations.annotations]
            )
            if pinned:
                required = required_tiles(boxes, pinned.info.tile_size)
                total = 0
                with pymongo.timeout(IMAGE_TIMEOUT):
                    for length in pinned.native_sizes(required):
                        total = checked_tile_bytes(total, length)
                _verify_current(pinned)
        except ValueError as error:
            raise DataError(f"Cannot use these predictions. {error}") from error
        return annotations

    def crops(
        self, stored: StoredMedia, annotations: Sequence[Annotation]
    ) -> Sequence[Base64]:
        if not annotations:
            return ()
        if len(annotations) > MAX_BOXES:
            raise ValueError("Too many changed annotation boxes.")
        with self._prepare(stored, annotations) as (path, pinned):
            crops = []
            total = 0
            for index in range(len(annotations)):
                output = path / f"{index}.png"
                total += output.stat().st_size
                if total > MAX_OUTPUT_BYTES:
                    raise CropOutputLimit("Crop output exceeds the batch limit.")
                crops.append(Base64(b64encode(output.read_bytes()).decode("ascii")))
        _verify_current(pinned)
        return tuple(crops)

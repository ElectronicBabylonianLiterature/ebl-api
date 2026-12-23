from io import BytesIO
from pathlib import Path
from tempfile import SpooledTemporaryFile
from threading import BoundedSemaphore
from unittest.mock import Mock, patch

import pytest

from ebl.ebl_ai_client import EblAiApiError
from ebl.errors import DataError
from ebl.fragmentarium.application import annotation_images, annotation_raster
from ebl.fragmentarium.application.annotation_images import AnnotationImages
from ebl.fragmentarium.application.crop_stage import CropStage
from ebl.fragmentarium.application.cropped_sign_image import Base64
from ebl.fragmentarium.domain.annotation import Annotation
from ebl.media.application.media_runtime import MediaRuntime
from ebl.media.application.media_stored import OpenRepresentation
from ebl.media.application.media_tiles import TileSet
from ebl.tests.fragmentarium.test_annotation_images import (
    BOX,
    NUMBER,
    setup_image,
    source,
)
from ebl.tests.media.factories import SECOND_PHOTO_MEDIA_ID, media_id, stored_media


@pytest.mark.parametrize(
    "changed, message",
    [(True, "Photo changed"), (False, "exceeds its declared length")],
)
def test_invalid_original_closes_stream_and_frees_slot(
    changed: bool, message: str
) -> None:
    images, stored = setup_image(b"abc")
    identifier = media_id(SECOND_PHOTO_MEDIA_ID) if changed else stored.media.id
    content = BytesIO(b"abc" if changed else b"abcd")
    opened = OpenRepresentation(
        identifier, stored.representations.original.representation, content, 3
    )
    slots = BoundedSemaphore(1)
    with (
        patch.object(images.runtime.store, "open_representation", return_value=opened),
        patch.object(annotation_images, "_SLOTS", slots),
        patch.object(annotation_images, "_raster") as raster,
        pytest.raises(ValueError, match=message),
    ):
        images.crops(stored, [BOX])
    assert content.closed
    assert slots.acquire(blocking=False)
    raster.assert_not_called()


@pytest.mark.parametrize(
    "failure, message",
    [
        ("missing", "Prepare verified photo tiles first"),
        ("frame", "Tile frame does not match"),
        ("overview", "Photo overview exceeds the byte limit"),
    ],
)
def test_invalid_large_photo_stops_before_detection(failure: str, message: str) -> None:
    original, stored = setup_image(b"photo", width=8192, height=6144)
    tiles = Mock()
    pinned = tiles.pin.return_value
    width = 8191 if failure == "frame" else 8192
    pinned.info = TileSet(width, 6144, 1, 4096, 3072)
    pinned.overview.return_value = b"abcd"
    runtime = MediaRuntime(
        original.runtime.service,
        original.runtime.store,
        None if failure == "missing" else tiles,
    )
    client = Mock()
    with (
        patch.object(annotation_images, "MAX_DISPLAY_BYTES", 3),
        patch.object(annotation_images, "_raster") as raster,
        pytest.raises(DataError, match="Verify the photo") as error,
    ):
        AnnotationImages(runtime, client).generate(NUMBER, stored)
    assert isinstance(error.value.__cause__, ValueError)
    assert message in str(error.value.__cause__)
    raster.assert_not_called()
    client.generate_annotations.assert_not_called()


def test_detector_failure_after_raster_cleanup() -> None:
    images, stored = setup_image(source())
    slots = BoundedSemaphore(1)
    failure = EblAiApiError("unavailable")

    directories: list[Path] = []

    def render(path: Path, job: dict[str, object], _deadline: float) -> None:
        directories.append(path)
        annotation_raster.run(path, job)

    def detect(png: bytes) -> None:
        assert png
        assert not directories[0].exists()
        assert slots.acquire(blocking=False)
        raise failure

    with (
        patch.object(annotation_images, "_SLOTS", slots),
        patch.object(annotation_images, "_raster", render),
        patch.object(images.client, "_request_generate_annotations", detect),
        pytest.raises(DataError, match="Sign detection failed") as error,
    ):
        images.generate(NUMBER, stored)
    assert error.value.__cause__ is failure


def test_incomplete_crop_batch_stages_nothing() -> None:
    images = Mock(spec=AnnotationImages)
    images.crops.return_value = (Base64("YQ=="),)
    entries = [BOX, Annotation.from_prediction(BOX.geometry)]
    with SpooledTemporaryFile() as stream:
        stage = CropStage(stream, stored_media(), NUMBER)
        with pytest.raises(DataError, match="Incomplete crops"):
            stage.prepare(images, entries, rebuild=False)
        assert not stage.ids
        assert stream.tell() == 0


def test_staged_crops_rewind_and_reject_a_truncated_last_record() -> None:
    images = Mock(spec=AnnotationImages)
    images.crops.return_value = (Base64("YQ=="), Base64("Yg=="))
    entries = [BOX, Annotation.from_prediction(BOX.geometry)]
    with SpooledTemporaryFile() as stream:
        stage = CropStage(stream, stored_media(), NUMBER)
        stage.prepare(images, entries, rebuild=False)
        first, second = stage
        assert first.image == "YQ=="
        assert second.image == "Yg=="
        stream.truncate(stream.tell() - 1)
        retry = iter(stage)
        assert next(retry) == first
        with pytest.raises(DataError, match="Incomplete staged crop"):
            next(retry)

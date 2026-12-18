import base64
from hashlib import sha256
from io import BytesIO
from subprocess import CalledProcessError, TimeoutExpired
from threading import BoundedSemaphore
from unittest.mock import Mock, patch

import attr
import pytest
from PIL import Image, ImageOps

from ebl.ebl_ai_client import EblAiClient
from ebl.errors import DataError
from ebl.fragmentarium.application.annotation_images import AnnotationImages
from ebl.fragmentarium.application.annotation_pixels import (
    CropBatchLimit,
    CropOutputLimit,
    OUTPUT_LIMIT_EXIT,
    regions,
)
from ebl.fragmentarium.domain.annotation import (
    Annotation,
    BoundingBoxPrediction,
    Geometry,
)
from ebl.media.application.media_runtime import MAX_SOURCE_BYTES, MediaRuntime
from ebl.media.application.media_stored import OpenRepresentation, StoredMedia
from ebl.media.domain import MediaRepresentation, MediaRepresentations
from ebl.tests.media.factories import checksum, photo_media, stored_media
from ebl.transliteration.domain.museum_number import MuseumNumber

NUMBER = MuseumNumber.of("K.1")
BOX = Annotation.from_prediction(Geometry(1, 2, 20, 10))


def source(orientation: int = 1, fmt: str = "JPEG") -> bytes:
    exif = Image.Exif()
    exif[274] = orientation
    with Image.new("RGB", (601, 403), "navy") as image, BytesIO() as data:
        for i, color in enumerate(("red", "green", "white", "orange")):
            x, y = 501 * (i % 2), 303 * (i // 2)
            with Image.new("RGB", (100, 100), color) as landmark:
                image.paste(landmark, (x, y))
        image.save(data, fmt, exif=exif)
        return data.getvalue()


def setup_image(
    data: bytes, fmt: str = "JPEG", owned: bool = True, **changes
) -> tuple[AnnotationImages, StoredMedia]:
    rep = attr.evolve(
        MediaRepresentation(
            "image/" + fmt.lower(),
            601,
            403,
            len(data),
            checksum(value=sha256(data).hexdigest()),
        ),
        **changes,
    )
    stored = stored_media(photo_media(media_representations=MediaRepresentations(rep)))
    store = Mock()
    store.is_owned.return_value = owned
    store.open_representation.side_effect = lambda handle: OpenRepresentation(
        handle.media_id, rep, BytesIO(data), len(data)
    )
    return (
        AnnotationImages(MediaRuntime(Mock(), store), EblAiClient("http://mock")),
        stored,
    )


@pytest.mark.parametrize("orientation", range(1, 9))
@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_prediction_recrops_exact_upright_pixels(orientation: int, fmt: str) -> None:
    data = source(orientation, fmt)
    images, stored = setup_image(data, fmt)
    prediction = BoundingBoxPrediction(20, 30, 8, 18, 0.99)
    with (
        Image.open(BytesIO(data)) as raw,
        ImageOps.exif_transpose(raw) as reference,
        patch.object(
            EblAiClient, "_request_generate_annotations", return_value=[prediction]
        ) as detect,
    ):
        annotations = images.generate(NUMBER, stored).annotations
        with Image.open(BytesIO(detect.call_args.args[0])) as sent:
            assert sent.format == "PNG"
            assert sent.size == reference.size
            assert not sent.getexif()
            assert sent.tobytes() == reference.tobytes()
        assert annotations[0].geometry.height == 18 / reference.height * 100
        (result,) = images.crops(stored, annotations)
        with Image.open(BytesIO(base64.b64decode(result))) as crop:
            assert crop.size == (8, 18)
            assert crop.tobytes() == reference.crop((20, 30, 28, 48)).tobytes()


@pytest.mark.parametrize("generate", [True, False])
@pytest.mark.parametrize(
    "issue",
    ["unowned", "checksum", "size", "format", "truncated", "orientation", "limit"],
)
def test_failed_original_never_reaches_detector(issue: str, generate: bool) -> None:
    data = source(9 if issue == "orientation" else 1)
    changes: dict[str, dict] = {
        "checksum": {"checksum": checksum()},
        "size": {"width": 600},
        "format": {"mime_type": "image/png"},
        "limit": {"file_size": MAX_SOURCE_BYTES + 1},
    }
    images, stored = setup_image(
        data[:-30] if issue == "truncated" else data,
        owned=issue != "unowned",
        **changes.get(issue, {}),
    )
    with (
        patch.object(EblAiClient, "generate_annotations") as detect,
        pytest.raises(DataError if generate else ValueError),
    ):
        if generate:
            images.generate(NUMBER, stored)
        else:
            images.crops(stored, [BOX])
    detect.assert_not_called()
    if issue in {"unowned", "limit"}:
        assert isinstance(images.runtime.store, Mock)
        images.runtime.store.open_representation.assert_not_called()


def test_slow_detector_does_not_hold_the_raster_slot() -> None:
    images, stored = setup_image(source())

    def while_detecting(_png):
        assert images.crops(stored, [BOX])
        return []

    with (
        patch(
            "ebl.fragmentarium.application.annotation_images._SLOTS",
            BoundedSemaphore(1),
        ),
        patch.object(
            EblAiClient, "_request_generate_annotations", side_effect=while_detecting
        ),
    ):
        assert not images.generate(NUMBER, stored).annotations


def test_detection_uses_exact_upright_dimensions_for_subpixel_boxes() -> None:
    images, stored = setup_image(source(6))
    with (
        patch.object(
            EblAiClient,
            "_request_generate_annotations",
            return_value=[BoundingBoxPrediction(0, 0, 0.4, 10, 0.9)],
        ),
        pytest.raises(DataError, match="smaller than one pixel"),
    ):
        images.generate(NUMBER, stored)


def test_no_work_or_unbounded_work() -> None:
    images, stored = setup_image(source())
    assert images.crops(stored, []) == ()
    with pytest.raises(ValueError):
        images.crops(stored, [BOX] * 4097)
    assert isinstance(images.runtime.store, Mock)
    images.runtime.store.open_representation.assert_not_called()
    with (
        patch("subprocess.run", side_effect=TimeoutExpired("test", 20)),
        pytest.raises(ValueError, match="timed out"),
    ):
        images.crops(stored, [BOX])


def test_pixel_and_batch_guards() -> None:
    with pytest.raises(ValueError, match="pixel budget"):
        regions((1600, 1600), [(0, 0, 100, 100)])
    with pytest.raises(ValueError, match="pixel budget"):
        regions((1000, 1000), [(0, 0, 100, 100)] * 33)
    for invalid in [
        (-1, 0, 5, 5),
        (0, 0, 0.01, 1),
        (99, 99, 5, 5),
        (0, 0, float("nan"), 1),
    ]:
        with pytest.raises(ValueError):
            regions((100, 100), [invalid])


def test_real_worker_reports_recoverable_batch_limit() -> None:
    images, stored = setup_image(source())
    full = Annotation.from_prediction(Geometry(0, 0, 100, 100))
    with pytest.raises(CropBatchLimit) as failure:
        images.crops(stored, [full] * 140)
    assert not isinstance(failure.value, CropOutputLimit)


def test_output_limit_is_distinct_from_input_limit() -> None:
    images, stored = setup_image(source())
    with (
        patch(
            "subprocess.run",
            side_effect=CalledProcessError(OUTPUT_LIMIT_EXIT, "raster"),
        ),
        pytest.raises(CropOutputLimit),
    ):
        images.crops(stored, [BOX])
    with (
        patch("ebl.fragmentarium.application.annotation_images.MAX_OUTPUT_BYTES", 1),
        pytest.raises(CropOutputLimit),
    ):
        images.crops(stored, [BOX])

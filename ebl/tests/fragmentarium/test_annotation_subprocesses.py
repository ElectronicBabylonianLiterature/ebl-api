from collections.abc import Iterator
from contextlib import contextmanager
from io import BytesIO, StringIO, TextIOWrapper
import json
from pathlib import Path
import runpy
import sys
from typing import Literal
from unittest.mock import Mock, patch
import warnings

from PIL import Image
import pytest
import requests

from ebl.fragmentarium.application import (
    annotation_detection,
    annotation_limits,
    annotation_pixels,
    annotation_raster,
)

ENDPOINT = "https://detector.invalid/generate"
BOX = {"top_left_x": 0, "top_left_y": 1, "width": 3, "height": 1, "probability": 0.8}


@contextmanager
def detector_response(
    body: bytes, *, status: int = 200, encoding: str = "identity"
) -> Iterator[Mock]:
    response = requests.Response()
    response.status_code = status
    response.headers["Content-Encoding"] = encoding
    with (
        patch.object(response, "raw", BytesIO(body)),
        patch.object(requests, "post", return_value=response) as post,
    ):
        yield post


def test_detection_main_preserves_binary_input_and_accepts_exact_byte_limit() -> None:
    with Image.new("RGB", (4, 2)) as image, BytesIO() as data:
        image.save(data, "PNG")
        png = data.getvalue()
    payload = json.dumps(ENDPOINT).encode() + b"\n" + png
    body = json.dumps({"boundaryResults": [BOX]}).encode()
    output = BytesIO()
    with (
        detector_response(body.ljust(annotation_detection.MAX_RESPONSE_BYTES)) as post,
        patch.object(annotation_limits, "limit_resources") as limits,
        patch.object(sys, "stdin", TextIOWrapper(BytesIO(payload))),
        TextIOWrapper(output) as stdout,
        patch.object(sys, "stdout", stdout),
    ):
        runpy.run_path(annotation_detection.__file__, run_name="__main__")
        assert json.loads(output.getvalue()) == {"status": 200, "boxes": [BOX]}
    limits.assert_called_once_with(memory_mib=384, cpu_seconds=6)
    post.assert_called_once_with(
        ENDPOINT,
        data=png,
        headers={"content-type": "image/png", "Accept-Encoding": "identity"},
        timeout=(3, 20),
        stream=True,
        allow_redirects=False,
    )


def test_detection_returns_redirect_status_without_parsing_body() -> None:
    with detector_response(b"redirect", status=307):
        assert json.loads(annotation_detection.request(ENDPOINT, b"")) == {
            "status": 307
        }


def test_detection_rejects_encoded_body_before_decoding() -> None:
    with (
        detector_response(b"", encoding="gzip"),
        pytest.raises(ValueError, match="Unexpected response encoding"),
    ):
        annotation_detection.request(ENDPOINT, b"")


def test_detection_rejects_one_byte_over_stream_limit() -> None:
    body = b'{"boundaryResults":[]}'.ljust(annotation_detection.MAX_RESPONSE_BYTES + 1)
    with detector_response(body), pytest.raises(ValueError, match="exceeded limits"):
        annotation_detection.request(ENDPOINT, b"")


@pytest.mark.parametrize(
    "results",
    [
        "{}",
        "[null]",
        '[{"width": 3}]',
        json.dumps([{**BOX, "width": True}]),
        json.dumps([BOX] * (annotation_pixels.MAX_BOXES + 1)),
    ],
    ids=["object", "null-box", "missing-fields", "boolean", "too-many"],
)
def test_detection_rejects_invalid_results(results: str) -> None:
    body = f'{{"boundaryResults":{results}}}'.encode()
    with detector_response(body), pytest.raises(ValueError, match="Invalid detection"):
        annotation_detection.request(ENDPOINT, b"")


def test_detection_cannot_emit_nonfinite_json() -> None:
    body = json.dumps({"boundaryResults": [{**BOX, "width": float("inf")}]}).encode()
    with detector_response(body), pytest.raises(ValueError, match="JSON compliant"):
        annotation_detection.request(ENDPOINT, b"")


def raster_main(path: Path, job: dict[str, object]) -> None:
    with (
        warnings.catch_warnings(),
        patch.object(annotation_limits, "limit_resources") as limits,
        patch.object(sys, "argv", [annotation_raster.__file__, str(path)]),
        patch.object(sys, "stdin", StringIO(json.dumps(job))),
    ):
        try:
            runpy.run_path(annotation_raster.__file__, run_name="__main__")
        finally:
            limits.assert_called_once_with(
                memory_mib=768,
                cpu_seconds=12,
                file_bytes=annotation_pixels.MAX_OUTPUT_BYTES,
            )


def test_raster_main_reports_upright_frame_before_downsampling(tmp_path: Path) -> None:
    exif = Image.Exif()
    exif[274] = 6
    width = 2 * annotation_pixels.MAX_DETECTION_SIDE
    with Image.new("RGB", (width, 8)) as image:
        image.save(tmp_path / "source", "PNG", exif=exif)
    raster_main(
        tmp_path, {"width": width, "height": 8, "mime": "image/png", "overview": False}
    )
    assert json.loads((tmp_path / "frame.json").read_text()) == [8, width]
    with Image.open(tmp_path / "detection.png") as detection:
        assert detection.size == (4, annotation_pixels.MAX_DETECTION_SIDE)
        assert detection.mode == "RGB"
        assert not detection.getexif()


@pytest.mark.parametrize(
    "limit,exit_code",
    [
        ("MAX_BATCH_PIXELS", annotation_pixels.BATCH_LIMIT_EXIT),
        ("MAX_OUTPUT_BYTES", annotation_pixels.OUTPUT_LIMIT_EXIT),
    ],
)
def test_raster_main_distinguishes_crop_limits(
    tmp_path: Path, limit: str, exit_code: int
) -> None:
    with Image.new("RGB", (4, 2)) as tile:
        tile.save(tmp_path / "0-0", "PNG")
    with patch.object(annotation_pixels, limit, 1), pytest.raises(SystemExit) as error:
        raster_main(
            tmp_path,
            {"width": 4, "height": 2, "tileSize": 4, "geometry": [[0, 0, 100, 100]]},
        )
    assert error.value.code == exit_code


@pytest.mark.parametrize(
    "mode,orientation,width,message",
    [
        ("RGB", 1, 3, "Invalid raster dimensions"),
        ("RGB", 6, 4, "Invalid raster orientation"),
        ("L", 1, 4, "Expected RGB tile or overview"),
    ],
)
def test_raster_rejects_noncanonical_tiles(
    tmp_path: Path,
    mode: Literal["RGB", "L"],
    orientation: int,
    width: int,
    message: str,
) -> None:
    exif = Image.Exif()
    exif[274] = orientation
    path = tmp_path / "0-0"
    with Image.new(mode, (4, 2)) as tile:
        tile.save(path, "PNG", exif=exif)
    with pytest.raises(ValueError, match=message):
        annotation_raster.decode(path, "image/png", (width, 2), canonical=True)

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
import json
from threading import BoundedSemaphore, Event, Thread
from unittest.mock import patch

from PIL import Image
import pytest

from ebl.ebl_ai_client import EblAiClient, BoundingBoxPredictionSchema, EblAiApiError
from ebl.fragmentarium.domain.annotation import BoundingBoxPrediction, Geometry
from ebl.transliteration.domain.museum_number import MuseumNumber

NUMBER = MuseumNumber.of("X.0")
BOX = {
    "top_left_x": 0.0,
    "top_left_y": 0.1,
    "width": 8.0,
    "height": 18.0,
    "probability": 0.9,
}


def png() -> bytes:
    with Image.new("RGB", (600, 400)) as image, BytesIO() as data:
        image.save(data, format="PNG")
        return data.getvalue()


@contextmanager
def detector(body: bytes, *, status=200, encoding="identity", trickle=False):
    """Serve exactly one synthetic response on an ephemeral loopback port."""
    closed = Event()
    stop = Event()
    posted = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            posted["path"] = self.path
            posted["type"] = self.headers["Content-Type"]
            posted["body"] = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Encoding", encoding)
            self.end_headers()
            try:
                if trickle:
                    while not stop.wait(0.05):
                        self.wfile.write(b" ")
                else:
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                closed.set()

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 5
        thread = Thread(target=server.handle_request, daemon=True)
        thread.start()
        try:
            yield EblAiClient(f"http://127.0.0.1:{server.server_port}"), posted, closed
        finally:
            stop.set()
            thread.join(timeout=6)


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")


def test_bounding_box_prediction_schema() -> None:
    assert BoundingBoxPredictionSchema().load(BOX) == BoundingBoxPrediction(
        0, 0.1, 8, 18, 0.9
    )


def test_generate_annotations() -> None:
    image = png()
    body = json.dumps({"boundaryResults": [BOX, {**BOX, "probability": 0.1}]}).encode()
    with detector(body) as (client, posted, _):
        result = client.generate_annotations(NUMBER, image)
        assert result.fragment_number == NUMBER
        (prediction,) = result.annotations
        assert prediction.geometry == Geometry(0.0, 0.1 / 400 * 100, 8 / 600 * 100, 4.5)
        assert posted == {"path": "/generate", "type": "image/png", "body": image}


@pytest.mark.parametrize("status", [307, 404])
def test_generate_annotations_error(status) -> None:
    with (
        detector(b"", status=status) as (client, _, _),
        pytest.raises(EblAiApiError, match=f"status code: {status}"),
    ):
        client.generate_annotations(NUMBER, png())


def test_detection_response_limits() -> None:
    for body, encoding in [
        (b"a" * (2 * 1024 * 1024 + 1), "identity"),
        (b'{"boundaryResults":[]}', "gzip"),
        (b"invalid", "identity"),
        (json.dumps({"boundaryResults": [BOX] * 4097}).encode(), "identity"),
    ]:
        with (
            detector(body, encoding=encoding) as (client, _, _),
            pytest.raises(EblAiApiError),
        ):
            client.generate_annotations(NUMBER, png())


@pytest.mark.parametrize(
    "fields",
    [
        {"top_left_x": -10.0, "top_left_y": -5.0, "width": 10000.0, "height": 9000.0},
        {"extra": "value"},
        {"probability": float("nan")},
    ],
)
def test_generate_annotations_invalid_results(fields) -> None:
    body = json.dumps({"boundaryResults": [{**BOX, **fields}]}).encode()
    with detector(body) as (client, _, _), pytest.raises(EblAiApiError):
        client.generate_annotations(NUMBER, png())


def test_trickling_response_closes_connection_and_releases_permit(monkeypatch) -> None:
    monkeypatch.setattr("ebl.ebl_ai_client._SLOTS", BoundedSemaphore(1))
    with detector(b"", trickle=True) as (client, posted, closed):
        with (
            patch("ebl.ebl_ai_client.DETECTION_TIMEOUT", 2),
            pytest.raises(EblAiApiError),
        ):
            client.generate_annotations(NUMBER, png())
        assert posted["body"] == png()
        assert closed.wait(timeout=2)
    with detector(b'{"boundaryResults":[]}') as (client, _, _):
        assert client.generate_annotations(NUMBER, png()).annotations == ()


def test_detection_rejects_jpeg_or_oversized_input_before_post() -> None:
    with patch("subprocess.run") as process:
        for data in [
            b"\xff\xd8\xff",
            png()[:16] + (2561).to_bytes(4, "big") + png()[20:],
        ]:
            with pytest.raises(ValueError):
                EblAiClient("http://mock").generate_annotations(NUMBER, data)
        process.assert_not_called()

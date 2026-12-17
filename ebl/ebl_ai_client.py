import json
from struct import unpack
import subprocess
import sys
from threading import BoundedSemaphore

from marshmallow import Schema, ValidationError, fields, post_load

from ebl.fragmentarium.application.annotation_pixels import MAX_DETECTION_SIDE
from ebl.fragmentarium.domain.annotation import Annotations, BoundingBoxPrediction
from ebl.transliteration.domain.museum_number import MuseumNumber

MAX_REQUEST_BYTES = 20 * 1024 * 1024
DETECTION_TIMEOUT = 20
_SLOTS = BoundedSemaphore(2)


class EblAiApiError(Exception):
    pass


class BoundingBoxPredictionSchema(Schema):
    top_left_x = fields.Float(required=True)
    top_left_y = fields.Float(required=True)
    width = fields.Float(required=True)
    height = fields.Float(required=True)
    probability = fields.Float(required=True)

    @post_load
    def make_prediction(self, data: dict, **kwargs) -> BoundingBoxPrediction:
        return BoundingBoxPrediction(
            data["top_left_x"],
            data["top_left_y"],
            data["width"],
            data["height"],
            data["probability"],
        )


class EblAiClient:
    api_url: str

    def __init__(self, api_url: str):
        self.api_url = api_url
        self.generate_endpoint = f"{self.api_url}/generate"

    def _request_generate_annotations(self, data: bytes) -> list[BoundingBoxPrediction]:
        # subprocess.run kills and reaps on deadline, even when a peer drips
        # bytes slowly enough to prevent a socket read timeout.
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "ebl.fragmentarium.application.annotation_detection",
            ],
            input=json.dumps(self.generate_endpoint).encode() + b"\n" + data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=DETECTION_TIMEOUT,
        )
        response = json.loads(completed.stdout)
        if response["status"] != 200:
            raise EblAiApiError(
                f"Ebl-Ai-Api Error with status code: {response['status']}"
            )
        return BoundingBoxPredictionSchema().load(response["boxes"], many=True)

    def generate_annotations(
        self, number: MuseumNumber, png: bytes, threshold: float = 0.3
    ) -> Annotations:
        """Accept only the upright, metadata-free PNG produced by AnnotationImages."""
        if not 24 <= len(png) <= MAX_REQUEST_BYTES or not png.startswith(
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        ):
            raise ValueError("Expected bounded PNG detection input.")
        width, height = unpack(">II", png[16:24])
        if not (0 < min(width, height) and max(width, height) <= MAX_DETECTION_SIDE):
            raise ValueError("Invalid detection image dimensions.")
        if not _SLOTS.acquire(blocking=False):
            raise EblAiApiError("Detection is busy. Please retry.")
        try:
            results = self._request_generate_annotations(png)
        except (
            subprocess.SubprocessError,
            OSError,
            ValidationError,
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
            RecursionError,
        ) as error:
            raise EblAiApiError("Detection failed. Please retry.") from error
        finally:
            _SLOTS.release()
        if any(
            not (
                0 <= box.probability <= 1
                and 0 <= box.top_left_x < box.top_left_x + box.width <= width
                and 0 <= box.top_left_y < box.top_left_y + box.height <= height
            )
            for box in results
        ):
            raise EblAiApiError("Detection returned invalid coordinates.")
        # Normalizing separately by each actual input axis also undoes rounding
        # in both the offline overview and the detector's full-frame resize.
        return Annotations.from_bounding_boxes_predictions(
            number,
            [box for box in results if box.probability >= threshold],
            height,
            width,
        )

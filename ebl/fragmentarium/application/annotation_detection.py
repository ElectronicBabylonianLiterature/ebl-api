"""Run one cancellable detector request, including DNS, TLS and body transfer."""

import json
import sys

import requests

from ebl.fragmentarium.application.annotation_limits import limit_resources
from ebl.fragmentarium.application.annotation_pixels import MAX_BOXES

MAX_RESPONSE_BYTES = 2 * 1024 * 1024


def request(endpoint: str, png: bytes) -> bytes:
    with requests.post(
        endpoint,
        data=png,
        headers={"content-type": "image/png", "Accept-Encoding": "identity"},
        timeout=(3, 20),
        stream=True,
        allow_redirects=False,
    ) as response:
        if response.status_code != 200:
            return json.dumps({"status": response.status_code}).encode()
        if response.headers.get("Content-Encoding", "identity") != "identity":
            raise ValueError("Unexpected response encoding.")
        body = bytearray()
        for block in response.iter_content(64 * 1024):
            if len(body) + len(block) > MAX_RESPONSE_BYTES:
                raise ValueError("Detection response exceeded limits.")
            body.extend(block)
    results = json.loads(bytes(body))["boundaryResults"]
    if (
        not isinstance(results, list)
        or len(results) > MAX_BOXES
        or any(
            not isinstance(box, dict)
            or len(box) != 5
            or any(type(value) not in (int, float) for value in box.values())
            for box in results
        )
    ):
        raise ValueError("Invalid detection response.")
    return json.dumps({"status": 200, "boxes": results}, allow_nan=False).encode()


if __name__ == "__main__":
    limit_resources(memory_mib=384, cpu_seconds=6)
    url = json.loads(sys.stdin.buffer.readline())
    sys.stdout.buffer.write(request(url, sys.stdin.buffer.read()))

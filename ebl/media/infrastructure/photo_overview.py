"""Fit the upright JPEG overview in one cache document."""

import io

import attr
from PIL import Image

from ebl.media.application.media_runtime import MAX_DISPLAY_EDGE

MIN_OVERVIEW_EDGE = 1024


@attr.s(auto_attribs=True, frozen=True)
class Overview:
    content: bytes
    width: int
    height: int


def encode_overview(
    view: Image.Image, profile: bytes | None, byte_limit: int
) -> Overview:
    """Keep JPEG quality and color sampling fixed, reducing only preview size."""
    resampling = getattr(Image, "Resampling", None)
    assert resampling is not None, "Tile generation requires Pillow with Resampling"
    view.thumbnail((MAX_DISPLAY_EDGE, MAX_DISPLAY_EDGE), resampling.LANCZOS)
    longest = edge = max(view.size)
    candidate = view
    while True:
        with io.BytesIO() as data:
            candidate.save(data, "JPEG", quality=92, subsampling=0, icc_profile=profile)
            if data.tell() <= byte_limit:
                return Overview(data.getvalue(), candidate.width, candidate.height)
        if edge <= MIN_OVERVIEW_EDGE:
            raise ValueError("Overview exceeds the cache document limit")
        edge = max(MIN_OVERVIEW_EDGE, edge * 3 // 4)
        size = (
            max(1, round(view.width * edge / longest)),
            max(1, round(view.height * edge / longest)),
        )
        candidate = view.resize(size, resampling.LANCZOS)

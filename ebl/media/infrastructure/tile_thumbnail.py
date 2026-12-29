from hashlib import sha256
from io import BytesIO

from ebl.media.application.media_tiles import ThumbnailDimensions
from ebl.media.infrastructure.backfill_images import preview_bytes
from ebl.media.infrastructure.backfill_previews import preview_representation


def _digest(key: str, generation: str, width: int, height: int, image: bytes) -> str:
    return sha256(f"{key}:{generation}:{width}:{height}:".encode() + image).hexdigest()


def small_thumbnail(key: str, generation: str, overview: bytes) -> dict:
    image = preview_bytes(BytesIO(overview), 240)
    rep = preview_representation(image)
    return {
        "image": image,
        "width": rep.width,
        "height": rep.height,
        "digest": _digest(key, generation, rep.width, rep.height, image),
    }


def dimensions(doc: dict) -> ThumbnailDimensions | None:
    small = doc.get("small")
    if not isinstance(small, dict):
        return None
    width, height = small.get("width"), small.get("height")
    if (
        type(width) is int
        and type(height) is int
        and 0 < width <= 240
        and 0 < height <= 240
    ):
        return ThumbnailDimensions(width=width, height=height)
    return None


def verified_dimensions(doc: dict) -> ThumbnailDimensions | None:
    size = dimensions(doc)
    generation = doc.get("generation")
    if not size or not isinstance(generation, str):
        return None
    small = doc["small"]
    image = small.get("image")
    if (
        isinstance(image, bytes)
        and image
        and _digest(doc["_id"], generation, size.width, size.height, image)
        == small.get("digest")
    ):
        return size
    return None


def verified_thumbnail(doc: dict) -> bytes | None:
    return doc["small"]["image"] if verified_dimensions(doc) else None

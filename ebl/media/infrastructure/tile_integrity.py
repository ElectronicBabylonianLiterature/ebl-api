"""A publication binds content hashes to the original, geometry and generation."""

from collections.abc import Iterator
from hashlib import sha256
import json

import attr
from pymongo.collection import Collection

from ebl.errors import ConflictError
from ebl.media.application.media_runtime import valid_tiles
from ebl.media.application.media_tiles import PinnedTiles, TileSet
from ebl.media.domain import MediaRepresentation


def expected_images(info: TileSet) -> Iterator[str]:
    yield "display"
    for divisor in (1, 2, 4, 8):
        if divisor <= info.max_divisor:
            step = divisor * info.tile_size
            for x in range((info.width + step - 1) // step):
                for y in range((info.height + step - 1) // step):
                    yield f"{divisor}:{x}:{y}"


def fingerprint(manifest: dict) -> str:
    fields = {k: manifest[k] for k in ("_id", "generation", "info", "hashes")}
    return sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def verified_info(manifest: dict, original: MediaRepresentation) -> TileSet | None:
    try:
        info = TileSet(**manifest["info"])
        if (
            not isinstance(manifest.get("generation"), str)
            or not manifest["generation"]
            or not isinstance(manifest.get("hashes"), dict)
            or any(type(n) is not int or n <= 0 for n in attr.astuple(info))
            or max(info.width, info.height) > 65535
            or info.tile_size != 512
            or info.max_divisor not in (1, 2, 4, 8)
            or not valid_tiles(original, info)
            or manifest.get("fingerprint") != fingerprint(manifest)
            or manifest["hashes"].keys() != set(expected_images(info))
        ):
            return None
        return info
    except (KeyError, TypeError, ValueError):
        return None


class MongoPinnedTiles(PinnedTiles):
    def __init__(self, collection: Collection, manifest: dict, info: TileSet):
        self.collection = collection
        self.manifest = manifest
        self.info = info

    def read(self, suffix: str) -> bytes:
        generation = self.manifest["generation"]
        key = self.manifest["_id"]
        doc = self.collection.find_one(
            {"_id": f"{key}:{generation}:{suffix}", "generation": generation}
        )
        data = doc.get("image") if doc else None
        if (
            not isinstance(data, bytes)
            or not data
            or sha256(data).hexdigest() != self.manifest["hashes"].get(suffix)
        ):
            raise ValueError("Missing or corrupt photo tile. Rebuild the tile set.")
        return data

    def native(self, x: int, y: int) -> bytes:
        if not self.info.contains(1, x, y):
            raise ValueError("Tile outside the native photo frame.")
        return self.read(f"1:{x}:{y}")

    def overview(self) -> bytes:
        return self.read("display")

    def verify_current(self) -> None:
        if self.collection.find_one({"_id": self.manifest["_id"]}) != self.manifest:
            raise ConflictError("Photo tiles changed. Reload the photo and retry.")

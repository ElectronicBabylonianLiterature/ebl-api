"""A publication binds content hashes to the original, geometry and generation."""

from collections.abc import Iterator, Set
from hashlib import sha256
import json

import attr
from pymongo.collection import Collection

from ebl.errors import ConflictError
from ebl.media.application.media_runtime import valid_tiles
from ebl.media.application.media_tiles import PinnedTiles, TilePosition, TileSet
from ebl.media.domain import MediaRepresentation

NATIVE_BATCH_SIZE = 16
SIZE_PROJECTION = {
    "size": {
        "$cond": [
            {"$eq": [{"$type": "$image"}, "binData"]},
            {"$binarySize": "$image"},
            0,
        ]
    }
}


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
        return self._checked(suffix, doc.get("image") if doc else None)

    def _checked(self, suffix: str, data: object) -> bytes:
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

    def _native_documents(
        self, positions: Set[TilePosition], *, sizes_only: bool
    ) -> Iterator[tuple[TilePosition, dict]]:
        if not positions:
            return
        generation = self.manifest["generation"]
        prefix = f"{self.manifest['_id']}:{generation}:1"
        pending = {}
        for x, y in positions:
            if not self.info.contains(1, x, y):
                raise ValueError("Tile outside the native photo frame.")
            pending[f"{prefix}:{x}:{y}"] = (x, y)
        query = {"_id": {"$in": list(pending)}, "generation": generation}
        # All lengths fit in one response. Stream PNGs in bounded cursor batches.
        projection = SIZE_PROJECTION if sizes_only else {"image": 1}
        with self.collection.aggregate(
            [{"$match": query}, {"$project": projection}],
            batchSize=len(pending) if sizes_only else NATIVE_BATCH_SIZE,
        ) as documents:
            for doc in documents:
                position = pending.pop(doc["_id"], None)
                if position is None:
                    raise ValueError("Unexpected photo tile.")
                yield position, doc
        if pending:
            raise ValueError("Missing photo tiles. Rebuild the tile set.")

    def native_sizes(self, positions: Set[TilePosition]) -> Iterator[int]:
        for _, doc in self._native_documents(positions, sizes_only=True):
            if not doc["size"]:
                raise ValueError("Empty or invalid photo tile. Rebuild the tile set.")
            yield doc["size"]

    def native_tiles(
        self, positions: Set[TilePosition]
    ) -> Iterator[tuple[TilePosition, bytes]]:
        for (x, y), doc in self._native_documents(positions, sizes_only=False):
            yield (x, y), self._checked(f"1:{x}:{y}", doc.get("image"))

    def overview(self) -> bytes:
        return self.read("display")

    def verify_current(self) -> None:
        # Repairing a search thumbnail does not change the pinned pixels.
        if (
            self.collection.find_one({"_id": self.manifest["_id"]}, {"small": 0})
            != self.manifest
        ):
            raise ConflictError("Photo tiles changed. Reload the photo and retry.")

from hashlib import sha256
from unittest.mock import Mock

import pytest

from ebl.fragmentarium.application.annotation_pixels import (
    CropBatchLimit,
    checked_tile_bytes,
)
from ebl.media.application.media_tiles import TileSet
from ebl.media.infrastructure.tile_integrity import MongoPinnedTiles, NATIVE_BATCH_SIZE


def test_native_cursor_projects_lengths_and_batches_verified_content(media_database):
    collection = media_database["mediaTiles"]
    count = NATIVE_BATCH_SIZE + 1
    info = TileSet(count * 512, 512, 1, count, 1)
    images = {(x, 0): b"a" * (x + 1) for x in reversed(range(count))}
    hashes = {}
    for (x, y), data in images.items():
        suffix = f"1:{x}:{y}"
        hashes[suffix] = sha256(data).hexdigest()
        collection.insert_one(
            {"_id": f"k:g:{suffix}", "generation": "g", "image": data}
        )
    manifest = {"_id": "k", "generation": "g", "hashes": hashes}
    spy = Mock(wraps=collection)
    pinned = MongoPinnedTiles(spy, manifest, info)
    positions = set(images)
    assert sorted(pinned.native_sizes(positions)) == list(range(1, count + 1))
    assert "image" not in spy.aggregate.call_args.args[0][-1]["$project"]
    assert dict(pinned.native_tiles(positions)) == images
    assert spy.aggregate.call_count == 2
    assert spy.aggregate.call_args.kwargs["batchSize"] == NATIVE_BATCH_SIZE
    spy.find_one.assert_not_called()
    assert not list(pinned.native_sizes(set()))
    assert not list(pinned.native_tiles(set()))
    assert spy.aggregate.call_count == 2
    with pytest.raises(ValueError, match="outside"):
        list(pinned.native_sizes({(count, 0)}))


@pytest.mark.parametrize(
    "fields",
    [
        {"image": b""},
        {"image": "not binary"},
        {"generation": "old", "image": b"data"},
        {},
    ],
)
def test_native_size_preflight_rejects_unavailable_tiles(media_database, fields):
    collection = media_database["mediaTiles"]
    collection.insert_one({"_id": "k:g:1:0:0", "generation": "g", **fields})
    pinned = MongoPinnedTiles(
        collection, {"_id": "k", "generation": "g"}, TileSet(512, 512, 1, 50, 50)
    )
    with pytest.raises(ValueError, match="photo tile"):
        list(pinned.native_sizes({(0, 0)}))


def test_single_tile_size_limit_applies_before_aggregate_limit():
    limit = 3 * 1024 * 1024
    assert checked_tile_bytes(0, limit) == limit
    with pytest.raises(CropBatchLimit, match="byte limit"):
        checked_tile_bytes(0, limit + 1)

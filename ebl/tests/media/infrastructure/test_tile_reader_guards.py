from unittest.mock import MagicMock, Mock, patch

import attr
import pytest
from pymongo.database import Database
from pymongo.errors import PyMongoError

from ebl.media.application.media_tiles import TileReader, TileSet
from ebl.media.domain import Media
from ebl.media.infrastructure.mongo_media_tiles import MongoMediaTiles
from ebl.media.infrastructure.tile_integrity import (
    MongoPinnedTiles,
    expected_images,
    fingerprint,
    verified_info,
)
from ebl.tests.media.infrastructure.test_tile_preparation import photo

FRAME = TileSet(8001, 5000, 1, 4001, 2500)


@pytest.fixture
def large_photo() -> Media:
    return photo(FRAME.width).media


def test_reader_without_optional_features_cannot_pin(large_photo: Media) -> None:
    reader = Mock(spec=TileReader)
    assert TileReader.thumbnail_sizes(reader, [large_photo]) == {}
    assert TileReader.thumbnail(reader, large_photo) is None
    with pytest.raises(ValueError, match="Rebuild verified tiles"):
        TileReader.pin(reader, large_photo)


def test_thumbnail_queries_degrade_on_database_failure(
    media_database: Database, large_photo: Media
) -> None:
    cache = MongoMediaTiles(media_database)
    with (
        patch.object(cache.collection, "find", side_effect=PyMongoError) as listing,
        patch.object(cache.collection, "find_one", side_effect=PyMongoError) as read,
    ):
        assert cache.thumbnail(photo(8000).media) is None
        listing.assert_not_called()
        read.assert_not_called()
        assert cache.thumbnail_sizes([large_photo]) == {}
        listing.assert_called_once()
        read.assert_not_called()
        assert cache.thumbnail(large_photo) is None
        read.assert_called_once()


@pytest.mark.parametrize("divisor", [True, 0, 3])
def test_matching_fingerprint_cannot_authorize_invalid_divisor(
    large_photo: Media, divisor: int
) -> None:
    manifest: dict[str, object] = {
        "_id": "photo",
        "generation": "current",
        "info": attr.asdict(FRAME),
        "hashes": dict.fromkeys(expected_images(FRAME), "a" * 64),
    }
    original = large_photo.representations.original
    manifest["fingerprint"] = fingerprint(manifest)
    assert verified_info(manifest, original) == FRAME
    invalid = attr.evolve(FRAME, max_divisor=divisor)
    manifest["info"] = attr.asdict(invalid)
    manifest["hashes"] = dict.fromkeys(expected_images(invalid), "a" * 64)
    manifest["fingerprint"] = fingerprint(manifest)
    assert verified_info(manifest, original) is None


def test_native_rejects_first_column_beyond_partial_edge() -> None:
    collection = Mock()
    pinned = MongoPinnedTiles(collection, {}, FRAME)
    with pytest.raises(ValueError, match="outside the native photo frame"):
        pinned.native(16, 0)
    collection.find_one.assert_not_called()


def test_native_batch_rejects_same_coordinates_from_another_generation() -> None:
    collection = MagicMock()
    collection.aggregate.return_value.__enter__.return_value = [
        {"_id": "photo:retired:1:0:0", "size": 42}
    ]
    manifest = {"_id": "photo", "generation": "current"}
    pinned = MongoPinnedTiles(collection, manifest, FRAME)
    with pytest.raises(ValueError, match="Unexpected photo tile"):
        list(pinned.native_sizes({(0, 0)}))

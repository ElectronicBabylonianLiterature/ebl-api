from io import BytesIO

import pytest
from PIL import Image
from pymongo.database import Database

from ebl.media.application.media_summary_dtos import MediaSummaryDto
from ebl.media.application.photo_color import display_pixels
from ebl.media.infrastructure.media_documents import stored_document
from ebl.media.infrastructure.mongo_media_tiles import MongoMediaTiles, cache_key
from ebl.media.infrastructure.photo_tiles import verify_tile_profile
from ebl.media.infrastructure.tile_preparation import prepare
from ebl.media.infrastructure.tile_thumbnail import small_thumbnail
from ebl.tests.media.factories import SECOND_PHOTO_MEDIA_ID, association, photo_media
from ebl.tests.media.infrastructure.persistence_helpers import image_bytes
from ebl.tests.media.infrastructure.test_tile_preparation import photo
from ebl.transliteration.domain.museum_number import MuseumNumber


def test_invalid_profile_preserves_palette_transparency() -> None:
    with Image.new("P", (2, 1)) as source:
        source.putpalette([255, 0, 0, 0, 0, 255])
        source.putpixel((1, 0), 1)
        source.info.update(transparency=0, icc_profile=b"invalid", exif=b"private")
        with display_pixels(source) as result:
            assert result.mode == "RGBA"
            assert result.getpixel((0, 0)) == (255, 0, 0, 0)
            assert result.getpixel((1, 0)) == (0, 0, 255, 255)
            assert not result.info


@pytest.mark.parametrize("orientation", [0, 9])
def test_profile_validation_rewinds_invalid_orientation(orientation: int) -> None:
    metadata = Image.Exif()
    metadata[274] = orientation
    with Image.new("RGB", (2, 1)) as image, BytesIO() as source:
        image.save(source, "JPEG", exif=metadata)
        with pytest.raises(ValueError, match="Inconsistent JPEG metadata"):
            verify_tile_profile(source, source.tell())
        assert source.tell() == 0


@pytest.mark.parametrize("apply", [False, True])
def test_unowned_original_cannot_reserve_tiles(
    media_database: Database, apply: bool
) -> None:
    stored = photo(8001)
    media_database["media"].insert_one(stored_document(stored))
    with pytest.raises(ValueError, match="Migrate the original to owned storage"):
        prepare(media_database, stored.media.id, apply=apply)
    assert media_database["mediaTiles"].count_documents({}) == 0


@pytest.mark.parametrize(
    "change",
    [
        {"small.width": 0},
        {"small.width": 241},
        {"small.width": True},
        {"small.digest": "corrupt"},
        {"generation": "replaced"},
        {"generation": None},
    ],
)
def test_invalid_tile_thumbnail_leaves_the_stored_fallback_visible(
    media_database: Database, change: dict[str, object]
) -> None:
    primary = photo(8001).media
    other = photo_media(
        media_id_=SECOND_PHOTO_MEDIA_ID,
        associations=(association(sort_order=1, is_primary=False),),
    )
    tiles = MongoMediaTiles(media_database)
    assert tiles.thumbnail_sizes([other]) == {}
    key = cache_key(primary)
    assert key
    small = small_thumbnail(key, "current", image_bytes("JPEG"))
    tiles.collection.insert_one(
        {"_id": key, "info": {}, "generation": "current", "small": small}
    )
    items = (primary, other)
    original = tiles.thumbnail_sizes(items)[str(primary.id)]
    assert original.width == 8 and original.height == 6
    assert tiles.thumbnail(primary) == small["image"]
    tiles.collection.update_one({"_id": key}, {"$set": change})
    sizes = tiles.thumbnail_sizes(items)
    assert sizes == {}
    assert tiles.thumbnail(primary) is None
    summary = MediaSummaryDto.of(MuseumNumber.of("K.1"), items, sizes)
    assert summary.primary and summary.primary.thumbnail is None
    assert summary.thumbnail_media_id == SECOND_PHOTO_MEDIA_ID
    assert summary.thumbnail and summary.thumbnail.url == (
        f"/media/{SECOND_PHOTO_MEDIA_ID}/thumbnail/small?fragment=K.1"
    )

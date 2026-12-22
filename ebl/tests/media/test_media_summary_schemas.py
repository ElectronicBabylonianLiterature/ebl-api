from typing import Sequence, cast

from ebl.media.application.media_schemas import FragmentMediaSummaryDtoSchema
from ebl.media.application.media_summary_dtos import (
    FragmentMediaSummaryDto,
    MediaSummaryDto,
)
from ebl.media.domain import Media, MediaRepresentation, ThumbnailSize
from ebl.tests.media.factories import (
    DEFAULT_COPY_MEDIA_ID,
    DEFAULT_MEDIA_ID,
    SECOND_PHOTO_MEDIA_ID,
    association,
    copy_media,
    medium_thumbnail_representation,
    photo_media,
    representations,
)
from ebl.transliteration.domain.museum_number import MuseumNumber

FRAGMENT_ID = MuseumNumber.of("K.1")
LEGACY_THUMBNAIL_PATH = "/fragments/K.1/thumbnail/small"


def dump(media: Sequence[Media]) -> dict[str, object]:
    return cast(
        dict[str, object],
        FragmentMediaSummaryDtoSchema().dump(
            FragmentMediaSummaryDto.of(FRAGMENT_ID, media)
        ),
    )


def mapped(value: object) -> dict[str, object]:
    return cast(dict[str, object], value)


def test_media_summary_serializes_primary_photo_and_legacy_fields() -> None:
    copy = copy_media(associations=(association(sort_order=0, is_primary=True),))
    photo = photo_media(associations=(association(sort_order=1, is_primary=True),))

    assert dump((copy, photo)) == {
        "mediaSummary": {
            "count": 2,
            "types": ["COPY", "PHOTO"],
            "primary": {
                "id": DEFAULT_MEDIA_ID,
                "type": "PHOTO",
                "thumbnail": {
                    "url": f"/media/{DEFAULT_MEDIA_ID}/thumbnail/small?fragment=K.1",
                    "mimeType": "image/jpeg",
                    "width": 240,
                    "height": 180,
                },
            },
        },
        "hasPhoto": True,
        "thumbnailPath": LEGACY_THUMBNAIL_PATH,
    }


def test_media_summary_for_copy_only_fragment_has_no_legacy_photo_flag() -> None:
    copy = copy_media(associations=(association(sort_order=0, is_primary=True),))

    result = dump((copy,))

    assert result["hasPhoto"] is False
    assert result["thumbnailPath"] == LEGACY_THUMBNAIL_PATH
    assert mapped(result["mediaSummary"])["primary"] == {
        "id": DEFAULT_COPY_MEDIA_ID,
        "type": "COPY",
        "thumbnail": {
            "url": f"/media/{DEFAULT_COPY_MEDIA_ID}/thumbnail/small?fragment=K.1",
            "mimeType": "image/jpeg",
            "width": 240,
            "height": 180,
        },
    }


def test_media_summary_without_primary_uses_fragment_scoped_thumbnail() -> None:
    photo = photo_media(associations=(association(sort_order=0, is_primary=False),))

    result = dump((photo,))

    assert mapped(result["mediaSummary"]) == {
        "count": 1,
        "types": ["PHOTO"],
        "thumbnailMediaId": DEFAULT_MEDIA_ID,
        "thumbnail": {
            "url": f"/media/{DEFAULT_MEDIA_ID}/thumbnail/small?fragment=K.1",
            "mimeType": "image/jpeg",
            "width": 240,
            "height": 180,
        },
    }
    assert result["hasPhoto"] is True
    assert result["thumbnailPath"] == LEGACY_THUMBNAIL_PATH


def test_fallback_keeps_the_published_thumbnail_source_and_dimensions() -> None:
    primary = photo_media(media_representations=representations(thumbnails=()))
    small = MediaRepresentation(
        mime_type="image/png", width=180, height=240, file_size=15360
    )
    other = photo_media(
        media_id_=SECOND_PHOTO_MEDIA_ID,
        media_representations=representations(
            thumbnails=(
                (ThumbnailSize.MEDIUM, medium_thumbnail_representation()),
                (ThumbnailSize.SMALL, small),
            )
        ),
        associations=(association(sort_order=1, is_primary=False),),
    )

    summary = MediaSummaryDto.of(FRAGMENT_ID, (primary, other))

    assert summary.primary and summary.primary.id == DEFAULT_MEDIA_ID
    assert summary.primary.thumbnail is None
    assert summary.thumbnail_media_id == SECOND_PHOTO_MEDIA_ID
    assert summary.thumbnail is not None
    assert summary.thumbnail.url == (
        f"/media/{SECOND_PHOTO_MEDIA_ID}/thumbnail/small?fragment=K.1"
    )
    assert summary.thumbnail.mime_type == "image/png"
    assert summary.thumbnail.width == 180
    assert summary.thumbnail.height == 240


def test_media_summary_without_media_still_emits_legacy_fields() -> None:
    assert dump(()) == {
        "mediaSummary": {"count": 0, "types": []},
        "hasPhoto": False,
        "thumbnailPath": LEGACY_THUMBNAIL_PATH,
    }


def test_media_summary_without_small_photo_thumbnail_omits_primary_thumbnail() -> None:
    photo = photo_media(
        media_representations=representations(
            thumbnails=((ThumbnailSize.MEDIUM, medium_thumbnail_representation()),)
        )
    )

    result = dump((photo,))

    assert result["hasPhoto"] is True
    assert mapped(result["mediaSummary"])["primary"] == {
        "id": DEFAULT_MEDIA_ID,
        "type": "PHOTO",
    }
    assert "thumbnail" not in mapped(result["mediaSummary"])
    assert "thumbnailMediaId" not in mapped(result["mediaSummary"])
    assert result["thumbnailPath"] == LEGACY_THUMBNAIL_PATH


def test_media_summary_uses_first_ordered_thumbnail_if_primary_has_none() -> None:
    primary = photo_media(
        media_id_=SECOND_PHOTO_MEDIA_ID,
        media_representations=representations(thumbnails=()),
        associations=(association(sort_order=0, is_primary=True),),
    )
    earlier = copy_media(associations=(association(sort_order=1, is_primary=False),))
    later = photo_media(associations=(association(sort_order=2, is_primary=False),))

    summary = mapped(dump((later, earlier, primary))["mediaSummary"])

    assert summary["primary"] == {"id": SECOND_PHOTO_MEDIA_ID, "type": "PHOTO"}
    assert summary["thumbnailMediaId"] == DEFAULT_COPY_MEDIA_ID
    assert mapped(summary["thumbnail"])["url"] == (
        f"/media/{DEFAULT_COPY_MEDIA_ID}/thumbnail/small?fragment=K.1"
    )


def test_media_summary_never_promotes_medium_thumbnail_to_small() -> None:
    photo = photo_media(
        media_representations=representations(
            thumbnails=((ThumbnailSize.MEDIUM, medium_thumbnail_representation()),)
        )
    )

    primary = mapped(mapped(dump((photo,))["mediaSummary"])["primary"])

    assert "thumbnail" not in primary


def test_media_summary_legacy_thumbnail_path_ignores_primary_selection() -> None:
    copy = copy_media(associations=(association(sort_order=0, is_primary=True),))
    photo = photo_media(associations=(association(sort_order=1, is_primary=False),))

    result = dump((copy, photo))

    assert result["hasPhoto"] is True
    assert mapped(mapped(result["mediaSummary"])["primary"])["type"] == "COPY"
    assert result["thumbnailPath"] == LEGACY_THUMBNAIL_PATH


def test_media_summary_selects_first_primary_photo_by_sort_order() -> None:
    later_photo = photo_media(
        media_id_=SECOND_PHOTO_MEDIA_ID,
        associations=(association(sort_order=5, is_primary=True),),
    )
    earlier_photo = photo_media(
        associations=(association(sort_order=1, is_primary=True),)
    )

    result = dump((later_photo, earlier_photo))

    media_summary = mapped(result["mediaSummary"])
    assert media_summary["count"] == 2
    assert mapped(media_summary["primary"])["id"] == DEFAULT_MEDIA_ID
    assert result["thumbnailPath"] == LEGACY_THUMBNAIL_PATH

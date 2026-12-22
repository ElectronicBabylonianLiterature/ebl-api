from typing import Optional, Sequence

import attr

from ebl.media.application.media_dtos import MediaRepresentationDto
from ebl.media.application.media_selection import (
    fragment_media_in_order,
    has_photo,
    primary_media_for,
)
from ebl.media.application.media_tiles import ThumbnailSizes
from ebl.media.application.media_urls import (
    fragment_media_thumbnail_url,
    legacy_fragment_thumbnail_url,
)
from ebl.media.domain import Media, MediaType, ThumbnailSize
from ebl.transliteration.domain.museum_number import MuseumNumber


@attr.s(auto_attribs=True, frozen=True)
class MediaSummaryPrimaryDto:
    id: str
    type: MediaType
    thumbnail: Optional[MediaRepresentationDto] = None

    @classmethod
    def of(
        cls,
        fragment_id: MuseumNumber,
        media: Media,
        sizes: Optional[ThumbnailSizes] = None,
    ) -> "MediaSummaryPrimaryDto":
        return cls(
            id=str(media.id),
            type=media.type,
            thumbnail=_small_thumbnail_for(fragment_id, media, sizes),
        )


@attr.s(auto_attribs=True, frozen=True)
class MediaSummaryDto:
    count: int
    types: Sequence[MediaType]
    primary: Optional[MediaSummaryPrimaryDto] = None
    thumbnail_media_id: Optional[str] = None
    thumbnail: Optional[MediaRepresentationDto] = None

    @classmethod
    def of(
        cls,
        fragment_id: MuseumNumber,
        media: Sequence[Media],
        sizes: Optional[ThumbnailSizes] = None,
    ) -> "MediaSummaryDto":
        ordered_media = fragment_media_in_order(fragment_id, media)
        selected = primary_media_for(fragment_id, ordered_media)
        primary = (
            MediaSummaryPrimaryDto.of(fragment_id, selected, sizes)
            if selected
            else None
        )
        fallback = (
            _first_small_thumbnail(fragment_id, ordered_media, sizes)
            if primary is None or primary.thumbnail is None
            else None
        )
        return cls(
            count=len(ordered_media),
            types=tuple(dict.fromkeys(item.type for item in ordered_media)),
            primary=primary,
            thumbnail_media_id=fallback.id if fallback else None,
            thumbnail=fallback.thumbnail if fallback else None,
        )


@attr.s(auto_attribs=True, frozen=True)
class FragmentMediaSummaryDto:
    media_summary: MediaSummaryDto
    has_photo: bool
    thumbnail_path: str

    @classmethod
    def of(
        cls, fragment_id: MuseumNumber, media: Sequence[Media]
    ) -> "FragmentMediaSummaryDto":
        """Summarize one fragment's media for a query/list row.

        Every media in `media` must be associated with `fragment_id`, the
        precondition `media_selection` documents; an unassociated one raises
        `ValueError`. This runs per row inside a fragment query response, so
        the sequence must come from that row's own key of
        `MediaReader.find_by_fragments` — a mis-keyed batch fails the whole
        page rather than quietly degrading one summary.
        """
        return cls(
            media_summary=MediaSummaryDto.of(fragment_id, media),
            has_photo=has_photo(fragment_id, media),
            thumbnail_path=legacy_fragment_thumbnail_url(
                fragment_id, ThumbnailSize.SMALL
            ),
        )


def _first_small_thumbnail(
    fragment_id: MuseumNumber,
    media: Sequence[Media],
    sizes: Optional[ThumbnailSizes],
) -> Optional[MediaSummaryPrimaryDto]:
    candidates = (MediaSummaryPrimaryDto.of(fragment_id, item, sizes) for item in media)
    return next((item for item in candidates if item.thumbnail is not None), None)


def _small_thumbnail_for(
    fragment_id: MuseumNumber, media: Media, sizes: Optional[ThumbnailSizes]
) -> Optional[MediaRepresentationDto]:
    url = fragment_media_thumbnail_url(fragment_id, media.id, ThumbnailSize.SMALL)
    for size, representation in media.representations.thumbnails:
        if size is ThumbnailSize.SMALL:
            return MediaRepresentationDto.of(url, representation)
    dimensions = sizes.get(str(media.id)) if sizes else None
    if dimensions is None:
        return None
    return MediaRepresentationDto(
        url, "image/jpeg", width=dimensions.width, height=dimensions.height
    )

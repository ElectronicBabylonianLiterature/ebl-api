from types import MappingProxyType
from typing import AbstractSet, Mapping, Optional, Sequence

import attr

from ebl.media.application.media_tiles import TileSet, revision_for
from ebl.media.application.media_urls import (
    fragment_media_display_url,
    fragment_media_original_url,
    fragment_media_thumbnail_url,
)
from ebl.media.domain import Media, MediaRepresentation, MediaType
from ebl.transliteration.domain.museum_number import MuseumNumber


@attr.s(auto_attribs=True, frozen=True)
class MediaRepresentationDto:
    url: str
    mime_type: str
    width: int
    height: int
    revision: Optional[str] = None
    annotation_ready: Optional[bool] = None

    @classmethod
    def of(
        cls, url: str, representation: MediaRepresentation
    ) -> "MediaRepresentationDto":
        return cls(
            url=url,
            mime_type=representation.mime_type,
            width=representation.width,
            height=representation.height,
        )


@attr.s(auto_attribs=True, frozen=True)
class MediaReferenceDto:
    id: str
    pages: Optional[str] = None
    notes: Optional[str] = None


def _read_only_thumbnails(
    value: Mapping[str, MediaRepresentationDto],
) -> Mapping[str, MediaRepresentationDto]:
    return MappingProxyType(dict(value))


def _references_of(
    value: Sequence[MediaReferenceDto],
) -> tuple[MediaReferenceDto, ...]:
    return tuple(value)


def _media_items_of(
    value: Sequence["FragmentMediaItemDto"],
) -> tuple["FragmentMediaItemDto", ...]:
    return tuple(value)


@attr.s(auto_attribs=True, frozen=True)
class TileSetDto:
    width: int
    height: int
    max_divisor: int
    tile_size: int
    revision: str

    @classmethod
    def of(cls, media: Media, tiles: TileSet) -> "TileSetDto":
        return cls(
            width=tiles.width,
            height=tiles.height,
            max_divisor=tiles.max_divisor,
            tile_size=tiles.tile_size,
            revision=revision_for(media),
        )


@attr.s(auto_attribs=True, frozen=True)
class MediaRepresentationsDto:
    original: MediaRepresentationDto
    display: Optional[MediaRepresentationDto] = None
    thumbnails: Mapping[str, MediaRepresentationDto] = attr.ib(
        factory=dict, converter=_read_only_thumbnails, hash=False
    )
    tiles: Optional[TileSetDto] = None


@attr.s(auto_attribs=True, frozen=True)
class FragmentMediaItemDto:
    id: str
    type: MediaType
    sort_order: int
    is_primary: bool
    representations: MediaRepresentationsDto
    caption: Optional[str] = None
    attribution: Optional[str] = None
    references: Sequence[MediaReferenceDto] = attr.ib(
        factory=tuple, converter=_references_of
    )

    @classmethod
    def of(
        cls,
        fragment_id: MuseumNumber,
        media: Media,
        tiles: Optional[TileSet] = None,
        annotation_ready: bool = False,
    ) -> "FragmentMediaItemDto":
        association = media.association_for(fragment_id)
        display_representation = media.representations.display
        original = MediaRepresentationDto.of(
            fragment_media_original_url(fragment_id, media.id),
            media.representations.original,
        )
        if media.type is MediaType.PHOTO:
            revision = (
                revision_for(media) if media.representations.original.checksum else None
            )
            original = attr.evolve(
                original,
                revision=revision,
                annotation_ready=bool(revision) and annotation_ready,
            )
        return cls(
            id=str(media.id),
            type=media.type,
            sort_order=association.sort_order,
            is_primary=association.is_primary,
            caption=media.caption,
            attribution=media.attribution,
            references=tuple(
                MediaReferenceDto(
                    reference.bibliography_id, reference.pages, reference.notes
                )
                for reference in media.references
            ),
            representations=MediaRepresentationsDto(
                original=original,
                tiles=TileSetDto.of(media, tiles) if tiles else None,
                display=MediaRepresentationDto(
                    fragment_media_display_url(fragment_id, media.id),
                    "image/jpeg",
                    tiles.display_width,
                    tiles.display_height,
                )
                if tiles
                else (
                    MediaRepresentationDto.of(
                        fragment_media_display_url(fragment_id, media.id),
                        display_representation,
                    )
                    if display_representation is not None
                    else None
                ),
                thumbnails={
                    size.value: MediaRepresentationDto.of(
                        fragment_media_thumbnail_url(fragment_id, media.id, size),
                        representation,
                    )
                    for size, representation in media.representations.thumbnails
                },
            ),
        )


@attr.s(auto_attribs=True, frozen=True)
class FragmentMediaResponseDto:
    media: Sequence[FragmentMediaItemDto] = attr.ib(converter=_media_items_of)

    @classmethod
    def of(
        cls,
        fragment_id: MuseumNumber,
        media: Sequence[Media],
        tiles: Optional[Mapping[str, TileSet]] = None,
        annotation_ready: AbstractSet[str] = frozenset(),
    ) -> "FragmentMediaResponseDto":
        return cls(
            tuple(
                FragmentMediaItemDto.of(
                    fragment_id,
                    item,
                    (tiles or {}).get(str(item.id)),
                    str(item.id) in annotation_ready,
                )
                for item in media
            )
        )

from dataclasses import dataclass
from typing import Callable, Mapping, Optional, Sequence, cast

from ebl.media.application.media_access import (
    legacy_photo_allowed,
    legacy_photos_enabled,
    readable_media,
)
from ebl.media.application.media_schemas import MediaSummaryDtoSchema
from ebl.media.application.media_service import MediaService
from ebl.media.application.media_summary_dtos import MediaSummaryDto
from ebl.media.application.media_tiles import TileReader
from ebl.media.domain import Media
from ebl.transliteration.application.museum_number_schema import MuseumNumberSchema
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.users.domain.user import User


@dataclass(frozen=True)
class MediaVisibility:
    user: Optional[User]
    blocked: set[str]
    sizes: Mapping[str, tuple[int, int]]


class FragmentMediaEnricher:
    def __init__(
        self,
        service: Optional[MediaService] = None,
        legacy_exists: Callable[[str], bool] | None = None,
        tiles: TileReader | None = None,
    ) -> None:
        self._tiles = tiles
        self._legacy_exists = legacy_exists
        self._service = service

    def enrich(
        self, document: dict, number: MuseumNumber, user: Optional[User] = None
    ) -> dict:
        if self._service is None:
            return document
        media = self._service.list_fragment_media(number)
        blocked = self._blocked([number])
        return self._with_media(
            document,
            number,
            media,
            MediaVisibility(user, blocked, self._sizes(media, user)),
            self._legacy_exists,
        )

    def _sizes(
        self, items: Sequence[Media], user: Optional[User]
    ) -> Mapping[str, tuple[int, int]]:
        return (
            self._tiles.thumbnail_sizes(readable_media(user, items))
            if self._tiles
            else {}
        )

    def _blocked(self, numbers: Sequence[MuseumNumber]) -> set[str]:
        if not legacy_photos_enabled() or self._service is None:
            return set(map(str, numbers))
        return self._service.blocked_legacy_photos(numbers)

    def enrich_rows(
        self, documents: Sequence[dict], user: Optional[User] = None
    ) -> list[dict]:
        if self._service is None or not documents:
            return list(documents)
        numbers = [
            cast(MuseumNumber, MuseumNumberSchema().load(document["museumNumber"]))
            for document in documents
        ]
        media_by_fragment = self._service.find_media_by_fragments(numbers)
        blocked = self._blocked(numbers)
        sizes = self._sizes(
            [item for group in media_by_fragment.values() for item in group], user
        )
        visibility = MediaVisibility(user, blocked, sizes)
        return [
            self._with_media(
                document,
                numbers[index],
                media_by_fragment[numbers[index]],
                visibility,
            )
            for index, document in enumerate(documents)
        ]

    @staticmethod
    def _with_media(
        document: dict,
        number: MuseumNumber,
        media: Sequence[Media],
        visibility: MediaVisibility,
        legacy_exists: Callable[[str], bool] | None = None,
    ) -> dict:
        summary = MediaSummaryDto.of(
            number, readable_media(visibility.user, media), visibility.sizes
        )
        result = {**document, "mediaSummary": MediaSummaryDtoSchema().dump(summary)}
        if str(number) in visibility.blocked or not legacy_photo_allowed(
            visibility.user, media
        ):
            result.pop("thumbnailPath", None)
            if "hasPhoto" in result:
                result["hasPhoto"] = False
        elif legacy_exists:
            result["hasPhoto"] = legacy_exists(f"{number}.jpg")
        return result

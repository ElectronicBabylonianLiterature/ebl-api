from typing import Callable, Optional, Sequence, cast

from ebl.media.application.media_access import legacy_photo_allowed, readable_media
from ebl.media.application.media_schemas import FragmentMediaSummaryDtoSchema
from ebl.media.application.media_service import MediaService
from ebl.media.application.media_summary_dtos import FragmentMediaSummaryDto
from ebl.media.application.media_tiles import TileReader
from ebl.media.domain import Media, MediaType
from ebl.transliteration.application.museum_number_schema import MuseumNumberSchema
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.users.domain.user import User


class FragmentMediaEnricher:
    def __init__(
        self,
        service: Optional[MediaService] = None,
        legacy_exists: Callable[[str], bool] | None = None,
        tiles: TileReader | None = None,
    ) -> None:
        self._legacy_exists = legacy_exists
        self._tiles = tiles
        self._service = service

    def enrich(
        self, document: dict, number: MuseumNumber, user: Optional[User] = None
    ) -> dict:
        if self._service is None:
            return document
        media = self._service.list_fragment_media(number)
        if (
            self._legacy_exists
            and legacy_photo_allowed(user, media)
            and not any(
                item.type is MediaType.PHOTO and item.representations.display
                for item in media
            )
            and not (self._tiles and self._tiles.available(media))
        ):
            document = {**document, "hasPhoto": self._legacy_exists(f"{number}.jpg")}
        return self._with_media(document, number, media, user)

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
        return [
            self._with_media(
                document,
                numbers[index],
                media_by_fragment[numbers[index]],
                user,
            )
            for index, document in enumerate(documents)
        ]

    @staticmethod
    def _with_media(
        document: dict,
        number: MuseumNumber,
        media: Sequence[Media],
        user: Optional[User],
    ) -> dict:
        summary = FragmentMediaSummaryDto.of(number, readable_media(user, media))
        result = {
            **document,
            **cast(
                dict,
                FragmentMediaSummaryDtoSchema(only=("media_summary",)).dump(summary),
            ),
        }
        if not legacy_photo_allowed(user, media):
            result.pop("thumbnailPath", None)
            if "hasPhoto" in result:
                result["hasPhoto"] = False
        return result

from typing import Callable, Optional, Sequence, cast

from ebl.media.application.media_access import (
    legacy_photo_allowed,
    legacy_photos_enabled,
    readable_media,
)
from ebl.media.application.media_schemas import FragmentMediaSummaryDtoSchema
from ebl.media.application.media_service import MediaService
from ebl.media.application.media_summary_dtos import FragmentMediaSummaryDto
from ebl.media.domain import Media
from ebl.transliteration.application.museum_number_schema import MuseumNumberSchema
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.users.domain.user import User


class FragmentMediaEnricher:
    def __init__(
        self,
        service: Optional[MediaService] = None,
        legacy_exists: Callable[[str], bool] | None = None,
    ) -> None:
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
            document, number, media, user, blocked, self._legacy_exists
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
        return [
            self._with_media(
                document,
                numbers[index],
                media_by_fragment[numbers[index]],
                user,
                blocked,
            )
            for index, document in enumerate(documents)
        ]

    @staticmethod
    def _with_media(
        document: dict,
        number: MuseumNumber,
        media: Sequence[Media],
        user: Optional[User],
        blocked: set[str],
        legacy_exists: Callable[[str], bool] | None = None,
    ) -> dict:
        summary = FragmentMediaSummaryDto.of(number, readable_media(user, media))
        result = {
            **document,
            **cast(
                dict,
                FragmentMediaSummaryDtoSchema(only=("media_summary",)).dump(summary),
            ),
        }
        if str(number) in blocked or not legacy_photo_allowed(user, media):
            result.pop("thumbnailPath", None)
            if "hasPhoto" in result:
                result["hasPhoto"] = False
        elif legacy_exists:
            result["hasPhoto"] = legacy_exists(f"{number}.jpg")
        return result

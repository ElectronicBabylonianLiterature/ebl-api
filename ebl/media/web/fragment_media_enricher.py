from typing import Optional, Sequence, cast

from ebl.media.application.media_access import readable_media
from ebl.media.application.media_schemas import FragmentMediaSummaryDtoSchema
from ebl.media.application.media_service import MediaService
from ebl.media.application.media_summary_dtos import FragmentMediaSummaryDto
from ebl.media.domain import Media
from ebl.transliteration.application.museum_number_schema import MuseumNumberSchema
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.users.domain.user import User


class FragmentMediaEnricher:
    def __init__(self, service: Optional[MediaService] = None) -> None:
        self._service = service

    def enrich(
        self, document: dict, number: MuseumNumber, user: Optional[User] = None
    ) -> dict:
        """Add the media summary; restricted media the user cannot read is left out.

        Without a user only unrestricted media is summarised.
        """
        if self._service is None:
            return document
        return self._with_media(
            document,
            number,
            readable_media(user, self._service.list_fragment_media(number)),
        )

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
                readable_media(user, media_by_fragment[numbers[index]]),
            )
            for index, document in enumerate(documents)
        ]

    @staticmethod
    def _with_media(
        document: dict, number: MuseumNumber, media: Sequence[Media]
    ) -> dict:
        summary = FragmentMediaSummaryDto.of(number, media)
        result = {
            **document,
            **cast(
                dict,
                FragmentMediaSummaryDtoSchema(only=("media_summary",)).dump(summary),
            ),
        }
        return result

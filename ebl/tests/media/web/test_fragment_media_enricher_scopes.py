import attr

from ebl.common.domain.scopes import Scope
from ebl.media.application.default_media_service import DefaultMediaService
from ebl.media.web.fragment_media_enricher import FragmentMediaEnricher
from ebl.tests.media.factories import copy_media, photo_media, stored_media_sequence
from ebl.tests.media.in_memory_media import (
    InMemoryMediaRepository,
    InMemoryRepresentationStore,
)
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.users.domain.user import Guest
from ebl.users.infrastructure.auth0 import Auth0User

NUMBER = MuseumNumber.of("K.1")
DOCUMENT = {"museumNumber": {"prefix": "K", "number": "1", "suffix": ""}}
RESTRICTED_COPY = attr.evolve(
    copy_media(), authorized_scopes=(Scope.READ_ARNAUD_MEDIA,)
)


def enricher() -> FragmentMediaEnricher:
    return FragmentMediaEnricher(
        DefaultMediaService(
            InMemoryMediaRepository(
                stored_media_sequence(photo_media(), RESTRICTED_COPY)
            ),
            InMemoryRepresentationStore(),
        )
    )


def reader() -> Auth0User:
    return Auth0User({"scope": "read:ARNAUD-media"}, lambda: {"name": "john"})


def test_summary_leaves_out_media_the_user_cannot_read() -> None:
    for user in (None, Guest()):
        summary = enricher().enrich(DOCUMENT, NUMBER, user)["mediaSummary"]
        assert summary["count"] == 1
        assert summary["types"] == ["PHOTO"]


def test_summary_includes_media_the_user_can_read() -> None:
    summary = enricher().enrich(DOCUMENT, NUMBER, reader())["mediaSummary"]
    assert summary["count"] == 2
    assert sorted(summary["types"]) == ["COPY", "PHOTO"]


def test_rows_are_filtered_per_user() -> None:
    rows = enricher().enrich_rows([DOCUMENT], Guest())
    assert rows[0]["mediaSummary"]["count"] == 1
    rows = enricher().enrich_rows([DOCUMENT], reader())
    assert rows[0]["mediaSummary"]["count"] == 2

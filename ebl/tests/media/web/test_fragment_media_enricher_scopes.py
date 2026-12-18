import attr

from ebl.common.domain.scopes import Scope
from ebl.media.application.default_media_service import DefaultMediaService
from ebl.media.web.fragment_media_enricher import FragmentMediaEnricher
import json

from ebl.tests.media.factories import (
    SECOND_PHOTO_MEDIA_ID,
    association,
    copy_media,
    photo_media,
    representations,
    stored_media_sequence,
)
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


RESTRICTED_PRIMARY = attr.evolve(
    photo_media(associations=(association(sort_order=0, is_primary=True),)),
    authorized_scopes=(Scope.READ_ARNAUD_MEDIA,),
)
OPEN_PHOTO = photo_media(
    media_id_=SECOND_PHOTO_MEDIA_ID,
    associations=(association(sort_order=1, is_primary=False),),
)


def primary_enricher() -> FragmentMediaEnricher:
    return FragmentMediaEnricher(
        DefaultMediaService(
            InMemoryMediaRepository(
                stored_media_sequence(RESTRICTED_PRIMARY, OPEN_PHOTO, copy_media())
            ),
            InMemoryRepresentationStore(),
        )
    )


def test_restricted_primary_photo_is_hidden_from_unauthorized_users() -> None:
    restricted_id = str(RESTRICTED_PRIMARY.id)
    for user in (None, Guest()):
        result = primary_enricher().enrich(DOCUMENT, NUMBER, user)
        summary = result["mediaSummary"]
        assert summary["count"] == 2
        assert summary["primary"]["id"] != restricted_id
        assert restricted_id not in json.dumps(result)


def test_restricted_primary_photo_is_shown_to_authorized_users() -> None:
    summary = primary_enricher().enrich(DOCUMENT, NUMBER, reader())["mediaSummary"]
    assert summary["count"] == 3
    assert summary["primary"]["id"] == str(RESTRICTED_PRIMARY.id)


def test_fallback_uses_only_readable_media_in_canonical_order() -> None:
    primary = photo_media(media_representations=representations(thumbnails=()))
    restricted = attr.evolve(
        RESTRICTED_COPY,
        associations=(association(sort_order=1, is_primary=False),),
    )
    visible = attr.evolve(
        OPEN_PHOTO,
        associations=(association(sort_order=2, is_primary=False),),
    )
    service = DefaultMediaService(
        InMemoryMediaRepository(stored_media_sequence(primary, restricted, visible)),
        InMemoryRepresentationStore(),
    )
    summaries = FragmentMediaEnricher(service)
    for user, expected in ((Guest(), visible), (reader(), restricted)):
        detail = summaries.enrich(DOCUMENT, NUMBER, user)
        assert summaries.enrich_rows([DOCUMENT], user) == [detail]
        summary = detail["mediaSummary"]
        assert summary["thumbnailMediaId"] == str(expected.id)
        assert summary["thumbnail"]["url"] == (
            f"/media/{expected.id}/thumbnail/small?fragment=K.1"
        )
        assert summary["primary"]["id"] == str(primary.id)
        assert "thumbnail" not in summary["primary"]
    assert str(restricted.id) not in json.dumps(summaries.enrich(DOCUMENT, NUMBER))

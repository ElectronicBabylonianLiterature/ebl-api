from typing import Callable

import attr
import pytest
from falcon import testing
from pymongo.database import Database

from ebl.tests.media.web.helpers import body, get

from ebl.common.domain.scopes import Scope
from ebl.context import Context
from ebl.media.application.media_stored import StoredMedia
from ebl.tests.factories.fragment import FragmentFactory
from ebl.tests.factories.transliterated_fragment_text import (
    TRANSLITERATED_FRAGMENT_TEXT,
)
from ebl.tests.media.in_memory_media import InMemoryMediaRepository
from ebl.transliteration.application.text_schema import TextSchema
from ebl.transliteration.domain.museum_number import MuseumNumber


@pytest.fixture
def restricted_media(
    media_context: Context,
    create_media: Callable[..., StoredMedia],
) -> StoredMedia:
    stored = create_media()
    fragment = media_context.fragment_repository.query_by_museum_number(
        MuseumNumber.of("K.1")
    )
    media_context.fragment_repository.update_field(
        "authorized_scopes", fragment.set_scopes([Scope.READ_CAIC_FRAGMENTS])
    )
    return stored


@pytest.fixture
def deny_media_reads(
    media_repository: InMemoryMediaRepository, monkeypatch: pytest.MonkeyPatch
) -> Callable[[], None]:
    def forbidden_lookup(*_args: object) -> None:
        raise AssertionError("Unauthorized request reached media lookup.")

    def deny() -> None:
        monkeypatch.setattr(media_repository, "find_by_fragment", forbidden_lookup)
        monkeypatch.setattr(
            media_repository, "find_stored_by_fragment", forbidden_lookup
        )
        monkeypatch.setattr(
            media_repository, "find_stored_in_fragment", forbidden_lookup
        )

    return deny


@pytest.mark.parametrize("suffix", ["", "/file", "/display", "/thumbnail/small"])
def test_guest_cannot_read_restricted_media(
    guest_media_client: testing.TestClient,
    media_client: testing.TestClient,
    restricted_media: StoredMedia,
    deny_media_reads: Callable[[], None],
    suffix: str,
) -> None:
    stored = restricted_media
    path = f"/media/{stored.media.id}{suffix}" if suffix else "/media"
    path += "?fragment=K.1"
    assert get(media_client, path).status_code == 200

    deny_media_reads()
    assert get(guest_media_client, path).status_code == 403


def test_binary_cannot_be_read_through_another_fragment(
    media_client: testing.TestClient,
    media_context: Context,
    create_media: Callable[..., StoredMedia],
) -> None:
    stored = create_media()
    media_context.fragment_repository.create(
        FragmentFactory.build(number=MuseumNumber.of("K.2"), references=())
    )
    response = get(media_client, f"/media/{stored.media.id}/file?fragment=K.2")
    assert response.status_code == 404


def test_unknown_fragment_cannot_expose_orphaned_media(
    media_client: testing.TestClient, create_media: Callable[..., StoredMedia]
) -> None:
    stored = create_media()
    assert get(media_client, "/media?fragment=K.999").status_code == 404
    assert (
        get(media_client, f"/media/{stored.media.id}/file?fragment=K.999").status_code
        == 404
    )


@pytest.mark.parametrize("path", ["/media", "/media/invalid/file"])
def test_fragment_parameter_is_required(
    media_client: testing.TestClient, path: str
) -> None:
    assert get(media_client, path).status_code == 400


@pytest.mark.parametrize("fragment", ["invalid", ""])
def test_invalid_fragment_is_client_error(
    media_client: testing.TestClient, fragment: str
) -> None:
    assert get(media_client, f"/media?fragment={fragment}").status_code in {
        400,
        422,
    }


def test_invalid_media_identifier_is_client_error(
    media_client: testing.TestClient, create_media: Callable[..., StoredMedia]
) -> None:
    create_media()
    assert get(media_client, "/media/invalid/file?fragment=K.1").status_code == 422


def test_duplicate_fragment_parameter_is_rejected(
    media_client: testing.TestClient,
) -> None:
    assert get(media_client, "/media?fragment=K.1&fragment=K.2").status_code == 422


def _with_scopes(
    media_repository: InMemoryMediaRepository, stored: StoredMedia, *scopes: Scope
) -> StoredMedia:
    restricted = StoredMedia(
        attr.evolve(stored.media, authorized_scopes=scopes), stored.representations
    )
    return media_repository.replace(restricted)


@pytest.mark.parametrize("suffix", ["/file", "/display", "/thumbnail/small"])
def test_restricted_media_binaries_are_hidden_without_the_scope(
    media_client: testing.TestClient,
    media_repository: InMemoryMediaRepository,
    create_media: Callable[..., StoredMedia],
    suffix: str,
) -> None:
    stored = _with_scopes(media_repository, create_media(), Scope.READ_ARNAUD_MEDIA)
    path = f"/media/{stored.media.id}{suffix}?fragment=K.1"
    assert get(media_client, path).status_code == 404


def test_restricted_media_is_left_out_of_the_fragment_list(
    media_client: testing.TestClient,
    media_repository: InMemoryMediaRepository,
    create_media: Callable[..., StoredMedia],
) -> None:
    _with_scopes(media_repository, create_media(), Scope.READ_ARNAUD_MEDIA)
    response = get(media_client, "/media?fragment=K.1")
    assert response.status_code == 200
    assert body(response)["media"] == []


@pytest.mark.parametrize("suffix", ["", "/file", "/display", "/thumbnail/small"])
def test_media_restricted_to_a_held_scope_stays_readable(
    media_client: testing.TestClient,
    media_repository: InMemoryMediaRepository,
    create_media: Callable[..., StoredMedia],
    suffix: str,
) -> None:
    stored = _with_scopes(media_repository, create_media(), Scope.READ_CAIC_FRAGMENTS)
    path = f"/media/{stored.media.id}{suffix}" if suffix else "/media"
    response = get(media_client, path + "?fragment=K.1")
    assert response.status_code == 200
    if not suffix:
        assert len(body(response)["media"]) == 1


@pytest.mark.parametrize("suffix", ["photo", "thumbnail/small"])
@pytest.mark.usefixtures("legacy_photo_routes")
def test_scoped_photo_hides_legacy_duplicates(
    media_client: testing.TestClient,
    media_repository: InMemoryMediaRepository,
    create_media: Callable[..., StoredMedia],
    suffix: str,
) -> None:
    _with_scopes(
        media_repository, create_media(previews=False), Scope.READ_ARNAUD_MEDIA
    )
    result = get(media_client, f"/fragments/K.1/{suffix}")
    assert result.status_code == 404
    assert not body(get(media_client, "/fragments/K.1"))["hasPhoto"]
    [row] = body(get(media_client, "/fragments/query?number=K.1&limit=1"))["items"]
    assert row["hasPhoto"] is False
    assert "thumbnailPath" not in row


@pytest.mark.usefixtures("legacy_photo_routes")
def test_previewless_media_preserves_permitted_legacy_fallback(
    media_client: testing.TestClient,
    create_media: Callable[..., StoredMedia],
) -> None:
    create_media(previews=False)
    assert body(get(media_client, "/fragments/K.1"))["hasPhoto"]
    for path in ("photo", "thumbnail/small"):
        result = get(media_client, f"/fragments/K.1/{path}")
        assert result.status_code == 200
        assert result.headers["cache-control"] == "private, no-store"
        assert "Authorization" in result.headers["vary"]


@pytest.fixture
def restricted_excavation_media(
    database: Database, restricted_media: StoredMedia
) -> StoredMedia:
    alias = {"prefix": "F", "number": "23", "suffix": ""}
    database["fragments"].update_one(
        {"_id": "K.1"},
        {
            "$set": {
                "archaeology": {"excavationNumber": alias},
                "text": TextSchema().dump(TRANSLITERATED_FRAGMENT_TEXT),
            }
        },
    )
    return restricted_media


@pytest.mark.parametrize("query", ["", "?excludeLines=true", "?lines=0"])
def test_excavation_number_checks_resolved_fragment_before_media_lookup(
    restricted_excavation_media: StoredMedia,
    guest_media_client: testing.TestClient,
    media_client: testing.TestClient,
    deny_media_reads: Callable[[], None],
    query: str,
) -> None:
    path = "/fragments/F.23" + query
    allowed = get(media_client, path)
    assert allowed.status_code == 200
    assert body(allowed)["mediaSummary"]["primary"]["id"] == str(
        restricted_excavation_media.media.id
    )
    assert body(allowed)["textRevision"]
    deny_media_reads()
    assert get(guest_media_client, path).status_code == 403

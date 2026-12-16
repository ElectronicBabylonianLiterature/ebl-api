import attr
import pytest

from ebl.common.domain.scopes import Scope
from ebl.media.application.media_access import can_read, readable_media
from ebl.media.infrastructure.media_documents import load_stored, stored_document
from ebl.tests.media.factories import copy_media, photo_media, stored_media
from ebl.users.domain.user import Guest
from ebl.users.infrastructure.auth0 import Auth0User

RESTRICTED = (Scope.READ_ARNAUD_MEDIA,)


def arnaud_reader() -> Auth0User:
    return Auth0User({"scope": "read:ARNAUD-media"}, lambda: {"name": "john"})


def test_media_is_unrestricted_by_default() -> None:
    assert photo_media().authorized_scopes == ()


def test_authorized_scopes_are_scopes() -> None:
    with pytest.raises(ValueError, match="only Scope values"):
        attr.evolve(photo_media(), authorized_scopes=("read:ARNAUD-media",))


@pytest.mark.parametrize("value", [None, False, "", {}, "read:ARNAUD-media"])
def test_invalid_authorized_scopes_are_rejected(value: object) -> None:
    with pytest.raises(TypeError):
        attr.evolve(photo_media(), authorized_scopes=value)


def test_media_requiring_any_of_several_scopes_is_readable_with_one() -> None:
    media = attr.evolve(
        copy_media(),
        authorized_scopes=(Scope.READ_ARNAUD_MEDIA, Scope.READ_CAIC_FRAGMENTS),
    )
    assert can_read(arnaud_reader(), media) is True
    assert can_read(Guest(), media) is False
    assert (
        can_read(
            Auth0User({"scope": "read:WGL-folios"}, lambda: {"name": "john"}), media
        )
        is False
    )


def test_authorized_scopes_round_trip_through_the_document() -> None:
    media = attr.evolve(copy_media(), authorized_scopes=RESTRICTED)
    document = stored_document(stored_media(media))
    assert document["authorizedScopes"] == ["read:ARNAUD-media"]
    assert load_stored(document).media.authorized_scopes == RESTRICTED


def test_documents_without_scopes_load_as_unrestricted() -> None:
    document = stored_document(stored_media(photo_media()))
    del document["authorizedScopes"]
    assert load_stored(document).media.authorized_scopes == ()


def test_readable_media_filters_restricted_items() -> None:
    open_ = photo_media()
    restricted = attr.evolve(copy_media(), authorized_scopes=RESTRICTED)
    assert readable_media(Guest(), [open_, restricted]) == (open_,)
    assert readable_media(None, [open_, restricted]) == (open_,)
    assert readable_media(arnaud_reader(), [open_, restricted]) == (
        open_,
        restricted,
    )
    assert can_read(arnaud_reader(), restricted) is True


def test_authorized_scopes_are_keyword_only() -> None:
    fields = {field.name: field for field in attr.fields(type(photo_media()))}
    assert fields["authorized_scopes"].kw_only is True
    assert list(fields)[-1] == "authorized_scopes"


@pytest.mark.parametrize("value", [None, False, "", {}, "read:ARNAUD-media"])
def test_stored_documents_with_malformed_scopes_are_rejected(value: object) -> None:
    document = stored_document(stored_media(copy_media()))
    document["authorizedScopes"] = value
    with pytest.raises(ValueError, match="authorizedScopes must be a list"):
        load_stored(document)


def test_stored_documents_with_an_empty_scope_list_load_as_unrestricted() -> None:
    document = stored_document(stored_media(copy_media()))
    document["authorizedScopes"] = []
    assert load_stored(document).media.authorized_scopes == ()

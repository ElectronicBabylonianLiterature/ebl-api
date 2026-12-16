from ebl.common.domain.scopes import Scope
from ebl.users.domain.user import Guest
from ebl.users.infrastructure.auth0 import Auth0User


def user_with(*scopes: Scope) -> Auth0User:
    return Auth0User(
        {"scope": " ".join(str(scope) for scope in scopes)}, lambda: {"name": "john"}
    )


def test_unrestricted_media_is_readable_by_everyone() -> None:
    assert Guest().can_read_media([]) is True
    assert user_with().can_read_media([]) is True


def test_restricted_media_needs_one_of_its_scopes() -> None:
    restricted = [Scope.READ_ARNAUD_MEDIA]
    assert Guest().can_read_media(restricted) is False
    assert user_with(Scope.READ_CAIC_FRAGMENTS).can_read_media(restricted) is False
    assert user_with(Scope.READ_ARNAUD_MEDIA).can_read_media(restricted) is True


def test_media_can_be_gated_by_a_fragment_scope() -> None:
    restricted = [Scope.READ_CAIC_FRAGMENTS]
    assert user_with(Scope.READ_CAIC_FRAGMENTS).can_read_media(restricted) is True
    assert user_with(Scope.READ_ARNAUD_MEDIA).can_read_media(restricted) is False

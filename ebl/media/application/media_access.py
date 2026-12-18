from typing import Optional, Sequence

from ebl.media.domain import Media, MediaType
from ebl.users.domain.user import Guest, User


def can_read(user: Optional[User], media: Media) -> bool:
    return (user or Guest()).can_read_media(media.authorized_scopes)


def readable_media(user: Optional[User], media: Sequence[Media]) -> tuple[Media, ...]:
    return tuple(item for item in media if can_read(user, item))


def legacy_photo_allowed(user: Optional[User], media: Sequence[Media]) -> bool:
    return all(can_read(user, item) for item in media if item.type is MediaType.PHOTO)

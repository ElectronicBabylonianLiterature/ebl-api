"""Per-media read access.

A media item is readable when its fragment is readable (checked by the caller)
and, if the media carries `authorized_scopes`, when the user holds one of them.
Media without scopes behaves exactly as before.
"""

from typing import Optional, Sequence

from ebl.media.domain import Media
from ebl.users.domain.user import Guest, User


def can_read(user: Optional[User], media: Media) -> bool:
    return (user or Guest()).can_read_media(media.authorized_scopes)


def readable_media(user: Optional[User], media: Sequence[Media]) -> tuple[Media, ...]:
    return tuple(item for item in media if can_read(user, item))

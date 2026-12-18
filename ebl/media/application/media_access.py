import os
from typing import Optional, Sequence

from ebl.media.domain import Media, MediaType
from ebl.users.domain.user import Guest, User


def legacy_photos_enabled() -> bool:
    return os.environ.get("LEGACY_PHOTOS_ENABLED", "false").lower() == "true"


def can_read(user: Optional[User], media: Media) -> bool:
    return (user or Guest()).can_read_media(media.authorized_scopes)


def readable_media(user: Optional[User], media: Sequence[Media]) -> tuple[Media, ...]:
    return tuple(item for item in media if can_read(user, item))


def retired_legacy_fragments(
    previous: Media, replacement: Media | None = None
) -> set[str]:
    if previous.type is not MediaType.PHOTO or not previous.authorized_scopes:
        return set()
    affected = {str(a.fragment_id) for a in previous.associations}
    if (
        replacement
        and replacement.type is MediaType.PHOTO
        and replacement.representations.original == previous.representations.original
    ):
        affected.difference_update(str(a.fragment_id) for a in replacement.associations)
    return affected


def legacy_photo_allowed(user: Optional[User], media: Sequence[Media]) -> bool:
    return all(can_read(user, item) for item in media if item.type is MediaType.PHOTO)

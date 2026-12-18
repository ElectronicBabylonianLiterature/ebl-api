from typing import Optional

import falcon
from falcon import Request, Response

from ebl.fragmentarium.web.dtos import parse_museum_number
from ebl.media.application.media_access import legacy_photo_allowed
from ebl.media.application.media_service import MediaService

from ebl.fragmentarium.application.fragment_finder import FragmentFinder, ThumbnailSize
from ebl.users.web.require_scope import require_fragment_read_scope


class PhotoResource:
    def __init__(
        self, finder: FragmentFinder, media: MediaService | None = None
    ) -> None:
        self._media = media
        self._finder = finder

    @falcon.before(require_fragment_read_scope)
    def on_get(
        self,
        req: Request,
        resp: Response,
        number: str,
        resolution: Optional[str] = None,
    ) -> None:
        service = self._media
        if service is not None:
            resp.set_header("Cache-Control", "private, no-store")
            resp.set_header("Vary", "Authorization")
            fragment = parse_museum_number(number)
            media = service.list_fragment_media(fragment)
            if service.blocked_legacy_photos([fragment]) or not legacy_photo_allowed(
                req.context["user"], media
            ):
                raise falcon.HTTPNotFound()
        if resolution is None:
            file = self._finder.find_photo(number)
        else:
            width = ThumbnailSize.from_string(resolution)
            file = self._finder.find_thumbnail(number, width)

        resp.content_type = file.content_type
        resp.content_length = file.length
        resp.stream = file

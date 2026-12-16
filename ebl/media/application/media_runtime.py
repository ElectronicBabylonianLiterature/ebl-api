import attr

from ebl.media.application.media_service import MediaService
from ebl.media.application.media_store import MediaRepresentationStore
from ebl.media.application.media_tiles import TileReader


@attr.s(auto_attribs=True, frozen=True)
class MediaRuntime:
    service: MediaService
    store: MediaRepresentationStore
    tiles: TileReader | None = None

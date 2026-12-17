import attr

from ebl.media.application.media_service import MediaService
from ebl.media.application.media_store import MediaRepresentationStore
from ebl.media.application.media_stored import StoredMedia
from ebl.media.application.media_tiles import TileReader, TileSet
from ebl.media.domain import MediaRepresentation, MediaType
from ebl.media.domain.representations import MAX_RASTER_PIXELS

MAX_DISPLAY_EDGE = 5120
MAX_DISPLAY_BYTES = 14 * 1024 * 1024
MAX_SOURCE_BYTES = 128 * 1024 * 1024


def bounded_display(
    original: MediaRepresentation, display: MediaRepresentation
) -> bool:
    width, height = sorted((original.width, original.height))
    short, long = sorted((display.width, display.height))
    return (
        long <= MAX_DISPLAY_EDGE
        and display.file_size <= MAX_DISPLAY_BYTES
        and abs(short * height - long * width) <= 2 * height
    )


@attr.s(auto_attribs=True, frozen=True)
class MediaRuntime:
    service: MediaService
    store: MediaRepresentationStore
    tiles: TileReader | None = None

    def annotation_ready(self, stored: StoredMedia, tiles: TileSet | None) -> bool:
        """Check storage and publication metadata. Byte validation occurs on use."""
        media = stored.media
        original = media.representations.original
        if (
            media.type is not MediaType.PHOTO
            or not original.checksum
            or max(original.width, original.height) > 65535
            or not self.store.is_owned(stored.representations.original)
        ):
            return False
        if original.width * original.height > MAX_RASTER_PIXELS:
            return (
                self.tiles is not None
                and tiles is not None
                and original.mime_type == "image/jpeg"
                and original.file_size <= 512 * 1024 * 1024
                and original.width * original.height <= 512_000_000
                and (tiles.width, tiles.height)
                in (
                    (original.width, original.height),
                    (original.height, original.width),
                )
                and 0 < tiles.display_width <= MAX_DISPLAY_EDGE
                and 0 < tiles.display_height <= MAX_DISPLAY_EDGE
                and abs(
                    tiles.display_width * tiles.height
                    - tiles.display_height * tiles.width
                )
                <= 2 * max(tiles.width, tiles.height)
            )
        display = stored.representations.display
        return (
            display is not None
            and original.file_size <= MAX_SOURCE_BYTES
            and bounded_display(original, display.representation)
            and self.store.has_verified_display(
                stored.representations.original, display
            )
        )

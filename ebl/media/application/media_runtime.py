from typing import Mapping, Sequence

import attr

from ebl.media.application.media_service import MediaService
from ebl.media.application.media_storage_identity import StoredRepresentationHandle
from ebl.media.application.media_store import MediaRepresentationStore
from ebl.media.application.media_stored import StoredMedia
from ebl.media.application.media_tiles import TileReader, TileSet
from ebl.media.domain import MediaRepresentation, MediaType
from ebl.media.domain.representations import MAX_RASTER_PIXELS

MAX_TILE_SOURCE_BYTES = 512 * 1024 * 1024
MAX_TILE_SOURCE_PIXELS = 512_000_000
MAX_DISPLAY_EDGE = 5120
MAX_DISPLAY_BYTES = 14 * 1024 * 1024
MAX_SOURCE_BYTES = 128 * 1024 * 1024


def annotation_size_issue(original: MediaRepresentation) -> str | None:
    if (
        original.width * original.height <= MAX_RASTER_PIXELS
        and original.file_size > MAX_SOURCE_BYTES
    ):
        return (
            f"Tag Signs unavailable: original exceeds {MAX_SOURCE_BYTES // (1024 * 1024)} MiB "
            "for photos up to 40 MP."
        )
    return None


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


def valid_tiles(original: MediaRepresentation, tiles: TileSet) -> bool:
    if (
        original.mime_type != "image/jpeg"
        or original.file_size > MAX_TILE_SOURCE_BYTES
        or original.width * original.height > MAX_TILE_SOURCE_PIXELS
    ):
        return False
    axes = (original.width, original.height)
    return (
        (tiles.width, tiles.height) in (axes, axes[::-1])
        and 0 < tiles.display_width <= MAX_DISPLAY_EDGE
        and 0 < tiles.display_height <= MAX_DISPLAY_EDGE
        and abs(tiles.display_width * tiles.height - tiles.display_height * tiles.width)
        <= 2 * max(tiles.width, tiles.height)
    )


@attr.s(auto_attribs=True, frozen=True)
class MediaRuntime:
    service: MediaService
    store: MediaRepresentationStore
    tiles: TileReader | None = None

    def annotation_ready_ids(
        self, stored: Sequence[StoredMedia], tiles: Mapping[str, TileSet]
    ) -> set[str]:
        candidates = [
            entry
            for entry in stored
            if entry.media.type is MediaType.PHOTO
            and (entry.representations.display or str(entry.media.id) in tiles)
        ]
        if not candidates:
            return set()
        sources = self.store.owned_sources(
            [
                handle
                for entry in candidates
                for handle in (
                    entry.representations.original,
                    entry.representations.display,
                )
                if handle is not None
            ]
        )
        return {
            str(entry.media.id)
            for entry in candidates
            if self.annotation_ready(
                entry, tiles.get(str(entry.media.id)), sources=sources
            )
        }

    def annotation_ready(
        self,
        stored: StoredMedia,
        tiles: TileSet | None,
        *,
        sources: Mapping[StoredRepresentationHandle, str | None] | None = None,
    ) -> bool:
        """Check storage and publication metadata. Byte validation occurs on use."""
        media = stored.media
        original = media.representations.original
        if (
            media.type is not MediaType.PHOTO
            or not original.checksum
            or max(original.width, original.height) > 65535
            or not (
                stored.representations.original in sources
                if sources is not None
                else self.store.is_owned(stored.representations.original)
            )
        ):
            return False
        if original.width * original.height > MAX_RASTER_PIXELS:
            return (
                self.tiles is not None
                and tiles is not None
                and valid_tiles(original, tiles)
            )
        display = stored.representations.display
        return (
            display is not None
            and not annotation_size_issue(original)
            and bounded_display(original, display.representation)
            and self.store.has_verified_display(
                stored.representations.original, display, sources=sources
            )
        )

"""Offline publication for reviewed CLI builds and acknowledged uploads."""

from contextlib import closing

from pymongo.database import Database

from ebl.media.application.media_runtime import valid_tiles
from ebl.media.application.media_stored import StoredMedia
from ebl.media.domain import MediaId
from ebl.media.domain.representations import MAX_RASTER_PIXELS
from ebl.media.infrastructure.grid_fs_media_representation_store import (
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.mongo_media_reader import MongoMediaReader
from ebl.media.infrastructure.mongo_media_tiles import cache_key
from ebl.media.infrastructure.owned_photo_migration import OwnedPhotoMigration
from ebl.media.infrastructure.photo_tiles import BuiltTiles, build_tiles
from ebl.media.infrastructure.tile_publication import TilePublication


def _publication(database: Database, stored: StoredMedia) -> TilePublication:
    key = cache_key(stored.media)
    if not key:
        raise ValueError("Expected large JPEG photo with checksum")
    return TilePublication(database, stored, key)


def _build(
    publication: TilePublication,
    store: GridFsMediaRepresentationStore,
    *,
    apply: bool,
) -> tuple[BuiltTiles, str]:
    count = 0
    size = 0

    def emit(divisor: int, x: int, y: int, image: bytes) -> None:
        nonlocal count, size
        count += 1
        size += len(image)
        if apply:
            publication.write(f"{divisor}:{x}:{y}", image)

    if apply:
        publication.start()
    opened = store.open_representation(publication.handle)
    with closing(opened.content):
        built = build_tiles(opened.content, publication.handle.representation, emit)
    if not valid_tiles(publication.handle.representation, built.info):
        raise ValueError("Generated tiles do not match the original frame")
    if apply:
        publication.prepare_thumbnail(built.overview)
    return built, (
        f"{'published' if apply else 'dry run'} {count} tiles and "
        f"{built.info.display_width}x{built.info.display_height} display, "
        f"{size + len(built.overview)} bytes"
    )


def prepare(database: Database, identifier: MediaId, *, apply: bool = False) -> str:
    """Explicit CLI repair may supersede an incomplete generation."""
    stored = MongoMediaReader(database).find_stored_by_id(identifier)
    if stored is None:
        raise ValueError("Missing or inactive media")
    publication = _publication(database, stored)
    store = GridFsMediaRepresentationStore(database)
    if not store.is_owned(publication.handle):
        raise ValueError("Migrate the original to owned storage before tiling.")
    migration = OwnedPhotoMigration(database)
    damaged = migration.damaged_thumbnail(stored)
    if publication.already_published():
        if damaged:
            pinned = publication.tiles.pin(stored.media)
            overview = pinned.overview()
            pinned.verify_current()
            return migration.restore_thumbnail(stored, overview, apply=apply)
        return publication.repair_thumbnail(stored.media, apply=apply)
    try:
        built, result = _build(publication, store, apply=apply)
        if apply:
            publication.publish(built.info, built.overview)
    except (Exception, KeyboardInterrupt):
        if apply:
            publication.abort()
        raise
    if damaged:
        repair = migration.restore_thumbnail(stored, built.overview, apply=apply)
        return f"{result}, {repair}"
    return result


def ensure_uploaded_photo_tiles(database: Database, stored: StoredMedia) -> str:
    """Call under the upload receipt lock after verifying the committed record."""
    original = stored.representations.original.representation
    if original.width * original.height <= MAX_RASTER_PIXELS:
        return "not required"
    publication = _publication(database, stored)
    store = GridFsMediaRepresentationStore(database)

    def require_current() -> None:
        if publication.reader.find_stored_by_id(stored.media.id) != stored:
            raise ValueError("Committed photo changed during tile preparation")
        if not store.is_owned(publication.handle):
            raise ValueError("Tile preparation requires the committed owned original")

    require_current()
    if publication.previous is not None:
        if not publication.already_published():
            raise ValueError(
                "Tile generation in progress or incomplete. Retry after the worker "
                "finishes or review with scripts.build_media_tiles."
            )
        result = publication.repair_thumbnail(stored.media, apply=True)
        require_current()
        return result

    try:
        built, result = _build(publication, store, apply=True)
        require_current()
        publication.publish(built.info, built.overview)
    except (Exception, KeyboardInterrupt):
        publication.abort()
        raise
    require_current()
    return result

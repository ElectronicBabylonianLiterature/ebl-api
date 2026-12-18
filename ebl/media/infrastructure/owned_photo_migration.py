"""Offline migration of existing PHOTO records. Never retire the previous file."""

from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

import attr
from gridfs.errors import CorruptGridFile
from PIL import Image
from pymongo.database import Database

from ebl.errors import ConflictError
from ebl.media.application.media_errors import StoredRepresentationMissingError
from ebl.media.application.media_integrity import verify_bytes
from ebl.media.application.media_runtime import annotation_size_issue, bounded_display
from ebl.media.application.media_storage_identity import StoredRepresentationHandle
from ebl.media.application.media_stored import (
    DisplayRepresentationWriteRequest,
    OriginalRepresentationWriteRequest,
    StoredMedia,
    StoredThumbnailRepresentation,
    ThumbnailRepresentationWriteRequest,
)
from ebl.media.application.photo_frame import photo_orientation, validate_photo_frame
from ebl.media.domain import MediaId, MediaType, ThumbnailSize
from ebl.media.infrastructure.backfill_images import preview_bytes
from ebl.media.infrastructure.backfill_preflight import assert_apply_ready
from ebl.media.infrastructure.backfill_previews import preview_representation
from ebl.media.infrastructure.grid_fs_media_representation_store import (
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.media_binary_validation import (
    MAX_RASTER_PIXELS,
    RasterValidation,
    verified_content,
)
from ebl.media.infrastructure.mongo_media_repository import MongoMediaRepository
from ebl.media.infrastructure.photo_tiles import MAX_BYTES, MAX_PIXELS


class OwnedPhotoMigration:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.repository = MongoMediaRepository(database)
        self.store = GridFsMediaRepresentationStore(database)

    def _usable_display(self, stored: StoredMedia) -> bool:
        original = stored.representations.original
        display = stored.representations.display
        if not display or not bounded_display(
            original.representation, display.representation
        ):
            return False
        return self.store.has_verified_display(original, display) and self._intact(
            display
        )

    def migrate(
        self, identifier: MediaId, *, apply: bool = False, source: Path | None = None
    ) -> str:
        stored = self.repository.find_stored_by_id(identifier)
        if not stored or stored.media.type is not MediaType.PHOTO:
            raise ValueError("Missing or inactive PHOTO.")
        original = stored.representations.original
        representation = original.representation
        pixels = representation.width * representation.height
        if not representation.checksum or pixels > MAX_PIXELS:
            raise ValueError("Expected bounded photo with SHA-256.")
        owned = self.store.is_owned(original)
        needs_display = pixels <= MAX_RASTER_PIXELS and not self._usable_display(stored)
        small = stored.representations.thumbnail(ThumbnailSize.SMALL)
        damaged = self.damaged_thumbnail(stored)
        needs_small = pixels <= MAX_RASTER_PIXELS and (small is None or damaged)
        issue = annotation_size_issue(representation)
        if pixels > MAX_RASTER_PIXELS and damaged:
            issue = (
                "Damaged stored thumbnail. Run scripts.build_media_tiles for this ID."
            )
        note = f". {issue}" if issue else ""
        with (
            (
                source.open("rb")
                if source and not owned
                else self.store.open_representation(original).content
            ) as raw,
            verified_content(
                raw,
                representation,
                MAX_BYTES,
                validation=RasterValidation.OWNED_ORIGINAL,
            ) as content,
        ):
            if pixels <= MAX_RASTER_PIXELS:
                with Image.open(content) as image:
                    validate_photo_frame(image)
                    photo_orientation(image)
                content.seek(0)
            if owned and not needs_display and not needs_small:
                return (
                    "original owned and verified" + note
                    if issue
                    else "already owned and verified"
                )
            preview = preview_bytes(content, 2560) if needs_display else None
            thumbnail = preview_bytes(content, 240) if needs_small else None
            if not apply:
                return "dry run, verified" + note
            self._publish(stored, None if owned else content, preview, thumbnail)
        return "published owned photo" + note

    def damaged_thumbnail(self, stored: StoredMedia) -> bool:
        small = stored.representations.thumbnail(ThumbnailSize.SMALL)
        return small is not None and not self._intact(small)

    def restore_thumbnail(
        self, stored: StoredMedia, overview: bytes, *, apply: bool
    ) -> str:
        thumbnail = preview_bytes(BytesIO(overview), 240)
        if not apply:
            return "dry run: replace damaged stored thumbnail"
        self._publish(stored, None, None, thumbnail)
        return "replaced damaged stored thumbnail"

    def _intact(self, handle: StoredRepresentationHandle) -> bool:
        try:
            self._verify_staged(handle)
        except (ValueError, CorruptGridFile, StoredRepresentationMissingError):
            return False
        return True

    def _verify_staged(self, handle: StoredRepresentationHandle) -> None:
        expected = handle.representation.checksum
        if not expected or not self.store.is_owned(handle):
            raise StoredRepresentationMissingError(handle)
        with self.store.open_representation(handle).content as raw:
            verify_bytes(raw, handle.representation)

    def _publish(
        self,
        stored: StoredMedia,
        content: BinaryIO | None,
        preview: bytes | None,
        thumbnail: bytes | None,
    ) -> None:
        self.repository.assert_writable_topology()
        assert_apply_ready(self.database)
        media = stored.media
        handles = stored.representations
        with ExitStack() as staged:
            if content is not None:
                content.seek(0)
                original = self.store.write_original(
                    OriginalRepresentationWriteRequest(
                        media.id, content, media.representations.original
                    )
                )
                staged.callback(self.store.delete_representation, original)
                self._verify_staged(original)
                handles = attr.evolve(handles, original=original)
            if preview:
                representation = preview_representation(preview)
                display = self.store.write_display(
                    DisplayRepresentationWriteRequest(
                        media.id,
                        BytesIO(preview),
                        representation,
                        source_checksum=media.representations.original.checksum,
                    )
                )
                staged.callback(self.store.delete_representation, display)
                self._verify_staged(display)
                handles = attr.evolve(handles, display=display)
            if thumbnail:
                size = ThumbnailSize.SMALL
                representation = preview_representation(thumbnail)
                small = self.store.write_thumbnail(
                    ThumbnailRepresentationWriteRequest(
                        media.id, BytesIO(thumbnail), representation, size
                    )
                )
                staged.callback(self.store.delete_representation, small)
                self._verify_staged(small)
                thumbnails = {item.size: item for item in handles.thumbnails}
                thumbnails[size] = StoredThumbnailRepresentation(size, small)
                handles = attr.evolve(handles, thumbnails=tuple(thumbnails.values()))
            representations = attr.evolve(
                media.representations,
                display=handles.display.representation if handles.display else None,
                thumbnails=tuple(
                    (item.size, item.handle.representation)
                    for item in handles.thumbnails
                ),
            )
            replacement = StoredMedia(
                attr.evolve(media, representations=representations), handles
            )
            cleanup = staged.pop_all()
            try:
                self.repository.publish_owned_photo(stored, replacement)
            except ConflictError:
                cleanup.close()
                raise

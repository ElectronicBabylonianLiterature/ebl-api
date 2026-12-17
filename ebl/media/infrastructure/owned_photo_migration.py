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
from ebl.media.application.media_runtime import bounded_display
from ebl.media.application.media_storage_identity import StoredRepresentationHandle
from ebl.media.application.media_stored import (
    DisplayRepresentationWriteRequest,
    OriginalRepresentationWriteRequest,
    StoredMedia,
)
from ebl.media.domain import MediaId, MediaType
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
        display = stored.representations.display
        needs_display = pixels <= MAX_RASTER_PIXELS and (
            display is None
            or not bounded_display(representation, display.representation)
            or not self.store.has_verified_display(original, display)
            or not self._display_intact(display)
        )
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
                    if (
                        image.getexif().get(274, 1) not in range(1, 9)
                        or getattr(image, "n_frames", 1) != 1
                    ):
                        raise ValueError("Invalid photo orientation or frame count.")
                content.seek(0)
            if owned and not needs_display:
                return "already owned and verified"
            preview = preview_bytes(content, 2560) if needs_display else None
            if not apply:
                return "dry run, verified"
            self.repository.assert_writable_topology()
            assert_apply_ready(self.database)
            self._publish(stored, content, owned, preview)
        return "published owned photo"

    def _display_intact(self, display: StoredRepresentationHandle) -> bool:
        # A healthy registry entry alone cannot prove its chunks are intact.
        try:
            self._verify_staged(display)
        except (ValueError, CorruptGridFile, StoredRepresentationMissingError):
            return False
        return True

    def _verify_staged(self, handle: StoredRepresentationHandle) -> None:
        expected = handle.representation.checksum
        if not expected or not self.store.is_owned(handle):
            raise StoredRepresentationMissingError(handle)
        # Already decoded before writing. Verify every stored byte against
        # that same digest and length before allowing the reference swap.
        with self.store.open_representation(handle).content as raw:
            verify_bytes(raw, handle.representation)

    def _publish(
        self,
        stored: StoredMedia,
        content: BinaryIO,
        owned: bool,
        preview: bytes | None,
    ) -> None:
        media = stored.media
        handles = stored.representations
        with ExitStack() as staged:
            if not owned:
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
                media = attr.evolve(
                    media,
                    representations=attr.evolve(
                        media.representations, display=representation
                    ),
                )
            replacement = StoredMedia(media, handles)
            # If acknowledgement is lost, either generation may be live. Only
            # clean up after a definitive conflict, never an ambiguous commit.
            cleanup = staged.pop_all()
            try:
                self.repository.publish_owned_photo(stored, replacement)
            except ConflictError:
                cleanup.close()
                raise

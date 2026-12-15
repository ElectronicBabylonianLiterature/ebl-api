import io

from ebl.media.application.media_repository import MediaRepository
from ebl.media.application.media_store import MediaRepresentationStore
from ebl.media.application.media_storage_identity import StoredRepresentationHandle
from ebl.media.application.media_stored import OriginalRepresentationWriteRequest
from ebl.media.domain import Media
from ebl.media.infrastructure.backfill_previews import PreviewWriter
from ebl.media.infrastructure.manifest_images import MAX_PIXELS
from ebl.media.infrastructure.manifest_outcomes import ItemOutcome, UncertainCommit


class ManifestWriter:
    def __init__(
        self, repository: MediaRepository, store: MediaRepresentationStore
    ) -> None:
        self.repository = repository
        self.store = store

    def create(self, media: Media, content: bytes) -> ItemOutcome:
        handles: list[StoredRepresentationHandle] = []
        try:
            handles.append(
                self.store.write_original(
                    OriginalRepresentationWriteRequest(
                        media.id, io.BytesIO(content), media.representations.original
                    )
                )
            )
            previews = PreviewWriter(self.store, handles.append)
            stored = previews.create(media, handles[0], io.BytesIO(content), MAX_PIXELS)
            self.repository.create(stored)
        except Exception as error:
            self._recover(media, handles, error)
        return ItemOutcome(_file_id(media), "created", str(media.id))

    def _recover(
        self,
        media: Media,
        handles: list[StoredRepresentationHandle],
        error: Exception,
    ) -> None:
        try:
            stored = self.repository.find_stored_by_id(media.id)
        except Exception as lookup_error:
            raise UncertainCommit(
                ItemOutcome(
                    _file_id(media),
                    "uncertain",
                    str(media.id),
                    f"{error}; lookup failed: {lookup_error}",
                    tuple(handle.value for handle in handles),
                )
            ) from error
        if (
            stored is not None
            and handles
            and stored.representations.original.value == handles[0].value
        ):
            return
        for handle in handles:
            self.store.delete_representation(handle)
        raise error


def _file_id(media: Media) -> str:
    return media.import_source.file_id if media.import_source else ""

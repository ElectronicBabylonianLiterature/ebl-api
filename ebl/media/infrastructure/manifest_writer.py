import io

from pymongo.errors import PyMongoError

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
        if stored is None and _commit_result_unknown(error):
            raise UncertainCommit(
                ItemOutcome(
                    _file_id(media),
                    "uncertain",
                    str(media.id),
                    f"{error}; the transaction outcome is unknown, so the staged "
                    "representations were kept for reconciliation",
                    tuple(handle.value for handle in handles),
                )
            ) from error
        for handle in handles:
            self.store.delete_representation(handle)
        raise error


def _commit_result_unknown(error: Exception) -> bool:
    """A commit may still become visible after a lookup found nothing."""
    return isinstance(error, PyMongoError) and error.has_error_label(
        "UnknownTransactionCommitResult"
    )


def _file_id(media: Media) -> str:
    return media.import_source.file_id if media.import_source else ""

from typing import Sequence

import attr
from pymongo.database import Database

from ebl.media.application.media_store import MediaRepresentationStore
from ebl.media.domain import MediaId
from ebl.media.infrastructure.grid_fs_media_representation_store import (
    HANDLE_COLLECTION,
)
from ebl.media.infrastructure.manifest_parsing import Manifest, media_id_for
from ebl.media.infrastructure.media_documents import (
    load_handle,
    load_stored,
)
from ebl.media.infrastructure.mongo_media_reader import MEDIA_COLLECTION


@attr.s(auto_attribs=True, frozen=True)
class OrphanedRepresentations:
    media_id: str
    handles: tuple[str, ...]
    state: str

    def document(self) -> dict[str, object]:
        return {
            "mediaId": self.media_id,
            "state": self.state,
            "handles": list(self.handles),
        }


def _referenced(document: dict[str, object]) -> set[str]:
    stored = load_stored(document)
    return {handle.value for handle in stored.representations.handles}


def _orphans(database: Database, media_id: MediaId) -> OrphanedRepresentations:
    document = database[MEDIA_COLLECTION].find_one({"_id": str(media_id)})
    registered = [
        record["_id"]
        for record in database[HANDLE_COLLECTION].find(
            {"handle.mediaId": str(media_id), "deleted": False}, {"_id": 1}
        )
    ]
    if document is not None and document["state"] != "active":
        return OrphanedRepresentations(str(media_id), (), "pending-deletion")
    referenced = _referenced(document) if document is not None else set()
    orphaned = tuple(value for value in registered if value not in referenced)
    state = "active" if document is not None else "absent"
    return OrphanedRepresentations(str(media_id), orphaned, state)


def find_orphans(
    database: Database, manifest: Manifest
) -> Sequence[OrphanedRepresentations]:
    return [
        orphans
        for orphans in (
            _orphans(database, media_id_for(manifest.system, item.file_id))
            for item in manifest.items
        )
        if orphans.handles
    ]


def delete_orphans(
    database: Database,
    store: MediaRepresentationStore,
    orphans: Sequence[OrphanedRepresentations],
) -> None:
    registry = database[HANDLE_COLLECTION]
    for item in orphans:
        current = set(_orphans(database, MediaId(item.media_id)).handles)
        for value in item.handles:
            record = registry.find_one({"_id": value})
            if value in current and record is not None:
                store.delete_representation(load_handle(record["handle"]))

from collections.abc import Sequence
from datetime import datetime

from bson import ObjectId
from pymongo.database import Database

from ebl.media.application.media_storage_identity import StoredRepresentationHandle
from ebl.media.infrastructure.media_documents import handle_document


def owned_sources(
    database: Database, handles: Sequence[StoredRepresentationHandle]
) -> dict[StoredRepresentationHandle, str | None]:
    by_value = {handle.value: handle for handle in handles}
    records = database["mediaFiles"].find(
        {
            "_id": {"$in": list(by_value)},
            "ownership": "owned",
            "bucket": "media",
            "ready": True,
            "deleted": False,
        },
        {"handle": 1, "fileId": 1, "uploadDate": 1, "sourceChecksum": 1},
    )
    verified = {
        record["fileId"]: record
        for record in records
        if isinstance(record.get("fileId"), ObjectId)
        and isinstance(record.get("uploadDate"), datetime)
        and record.get("handle") == handle_document(by_value[record["_id"]])
    }
    if not verified:
        return {}
    files = database["media.files"].find(
        {"_id": {"$in": list(verified)}},
        {"metadata.handle": 1, "uploadDate": 1, "length": 1},
    )
    sources = {}
    for file in files:
        record = verified[file["_id"]]
        handle = by_value[record["_id"]]
        if (
            isinstance(file.get("metadata"), dict)
            and file["metadata"].get("handle") == handle.value
            and file.get("length") == handle.representation.file_size
            and file.get("uploadDate") == record["uploadDate"]
        ):
            sources[handle] = record.get("sourceChecksum")
    return sources

"""Serialize handle retirement with publication and annotation binding."""

from pymongo.client_session import ClientSession
from pymongo.database import Database

from ebl.errors import ConflictError
from ebl.media.application.media_storage_identity import StoredRepresentationHandle
from ebl.media.application.media_stored import StoredMedia
from ebl.media.application.media_access import retired_legacy_fragments
from ebl.media.domain import Media, MediaId
from ebl.media.infrastructure.media_documents import handle_document, load_stored
from ebl.mongo_transaction import run_in_transaction


def require_unbound(
    database: Database, media_id: MediaId, session: ClientSession
) -> None:
    if database["annotations"].find_one(
        {"mediaId": str(media_id)}, {"_id": 1}, session=session
    ):
        raise ConflictError(
            "This photo has bound annotations. Preserve the original and its "
            "fragment associations or review the annotation binding first."
        )


def block_legacy_photos(
    database: Database,
    session: ClientSession,
    previous: Media,
    replacement: Media | None = None,
) -> None:
    for number in retired_legacy_fragments(previous, replacement):
        database["mediaLegacyBlocks"].update_one(
            {"_id": number},
            {"$setOnInsert": {"mediaId": str(previous.id)}},
            upsert=True,
            session=session,
        )


def check_replacement(
    database: Database,
    previous: StoredMedia,
    replacement: StoredMedia,
    session: ClientSession,
) -> None:
    if (
        previous.representations.original != replacement.representations.original
        or previous.media.type != replacement.media.type
        or not {a.fragment_id for a in previous.media.associations}.issubset(
            a.fragment_id for a in replacement.media.associations
        )
    ):
        require_unbound(database, previous.media.id, session)
        block_legacy_photos(database, session, previous.media, replacement.media)


def check_not_retired(
    database: Database, stored: StoredMedia, session: ClientSession
) -> None:
    if database["mediaFiles"].find_one(
        {
            "_id": {"$in": [h.value for h in stored.representations.handles]},
            "deleted": True,
        },
        {"_id": 1},
        session=session,
    ):
        raise ConflictError("A retired media representation cannot be republished.")


def retire_handle(
    database: Database, handle: StoredRepresentationHandle
) -> dict | None:
    """Reserve cleanup before touching GridFS, which cannot join a transaction."""

    def retire(session: ClientSession) -> dict | None:
        database["mediaLocks"].update_one(
            {"_id": "writes"}, {"$inc": {"revision": 1}}, session=session
        )
        current = database["media"].find_one(
            {"_id": str(handle.media_id)}, session=session
        )
        if current and any(
            item.value == handle.value
            for item in load_stored(current).representations.handles
        ):
            if current["state"] != "deleted":
                return None
            require_unbound(database, handle.media_id, session)
        return database["mediaFiles"].find_one_and_update(
            {"_id": handle.value, "handle": handle_document(handle)},
            {"$set": {"deleted": True}},
            session=session,
        )

    return run_in_transaction(database.client, retire)

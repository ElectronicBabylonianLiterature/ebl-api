import uuid
from typing import Callable, Optional, Sequence, TypeVar

import attr
from pymongo.client_session import ClientSession
from pymongo.errors import DuplicateKeyError
from pymongo.write_concern import WriteConcern

from ebl.errors import ConflictError
from ebl.media.application.media_errors import (
    MediaAlreadyExistsError,
    MediaNotFoundError,
)
from ebl.media.application.media_repository import MediaRepository
from ebl.media.application.media_selection import fragment_media_in_order, with_primary
from ebl.media.application.media_stored import StoredMedia
from ebl.media.domain import Media, MediaId
from ebl.media.infrastructure.media_documents import (
    handle_document,
    load_stored,
    source_key,
    stored_document,
)
from ebl.media.infrastructure.mongo_media_reader import MongoMediaReader
from ebl.media.infrastructure.media_retention import (
    block_legacy_photos,
    check_not_retired,
    check_replacement,
    require_unbound,
)
from ebl.media.infrastructure.media_indexes import (
    MEDIA_REPOSITORY_INDEXES,
    create_media_indexes,
)
from ebl.media.infrastructure.mongo_media_sources import (
    SOURCE_COLLECTION,
    reserve_sources,
    verify_source_reservations,
)
from ebl.mongo_transaction import run_in_transaction, supports_transactions
from ebl.transliteration.domain.museum_number import MuseumNumber

Result = TypeVar("Result")


class MongoMediaRepository(MongoMediaReader, MediaRepository):
    def assert_writable_topology(self) -> None:
        if not supports_transactions(self._database.client):
            raise ValueError(
                "Media writes require a MongoDB replica set or sharded cluster."
            )

    def create_indexes(self) -> None:
        self.assert_writable_topology()
        verify_source_reservations(self._database)
        create_media_indexes(self._database, MEDIA_REPOSITORY_INDEXES)
        self._database.with_options(write_concern=WriteConcern("majority"))[
            "mediaLocks"
        ].update_one({"_id": "writes"}, {"$setOnInsert": {"revision": 0}}, upsert=True)

    def _transaction(self, operation: Callable[[ClientSession], Result]) -> Result:
        self.assert_writable_topology()

        def locked_operation(session: ClientSession) -> Result:
            result = self._database["mediaLocks"].update_one(
                {"_id": "writes"}, {"$inc": {"revision": 1}}, session=session
            )
            if result.matched_count != 1:
                raise ValueError("Media indexes must be initialized before writing.")
            return operation(session)

        return run_in_transaction(self._database.client, locked_operation)

    @staticmethod
    def _active_document(media: StoredMedia) -> dict:
        if media.deletion_token is not None:
            raise ValueError("A tombstoned media state cannot be written as active.")
        return stored_document(media)

    def create(self, media: StoredMedia) -> MediaId:
        document = self._active_document(media)

        def insert(session: ClientSession) -> None:
            check_not_retired(self._database, media, session)
            self._collection.insert_one(document, session=session)
            reserve_sources(self._database, (media,), session)

        try:
            self._transaction(insert)
        except DuplicateKeyError as error:
            raise MediaAlreadyExistsError(media.media.id) from error
        return media.media.id

    def _replace(self, media: StoredMedia, session: ClientSession) -> StoredMedia:
        previous = self._collection.find_one_and_replace(
            {"_id": str(media.media.id), "state": "active"},
            self._active_document(media),
            session=session,
        )
        if previous is None:
            raise MediaNotFoundError(media.media.id)
        stored = load_stored(previous)
        check_replacement(self._database, stored, media, session)
        check_not_retired(self._database, media, session)
        return stored

    def replace(self, media: StoredMedia) -> StoredMedia:
        return self.replace_many((media,))[0]

    def publish_owned_photo(
        self, expected: StoredMedia, replacement: StoredMedia
    ) -> None:
        """Switch only storage references, preserving concurrent metadata edits."""
        if (
            expected.media.id != replacement.media.id
            or expected.media.representations.original
            != replacement.media.representations.original
        ):
            raise ValueError("Migration cannot change photo identity or content.")
        changed = {
            f"representations.{role}": handle_document(handle)
            for role in ("original", "display")
            if (handle := getattr(replacement.representations, role))
            and handle != getattr(expected.representations, role)
        }

        def publish(session: ClientSession) -> None:
            previous = self._collection.find_one_and_update(
                {
                    "_id": str(expected.media.id),
                    "state": "active",
                    "type": "PHOTO",
                    "representations.original": handle_document(
                        expected.representations.original
                    ),
                    "representations.display": (
                        handle_document(expected.representations.display)
                        if expected.representations.display
                        else None
                    ),
                },
                {"$set": changed},
                session=session,
            )
            if previous is None:
                raise ConflictError("Photo changed during migration. Retry.")
            check_replacement(self._database, expected, replacement, session)
            check_not_retired(self._database, replacement, session)

        self._transaction(publish)

    def replace_many(self, media: Sequence[StoredMedia]) -> Sequence[StoredMedia]:
        identifiers = [item.media.id for item in media]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("Cannot replace the same media more than once.")
        sources = [
            source_key(item.media.import_source)
            for item in media
            if item.media.import_source is not None
        ]
        if len(set(sources)) != len(sources):
            raise MediaAlreadyExistsError(media[-1].media.id)
        if not media:
            return ()

        def replace_batch(session: ClientSession) -> Sequence[StoredMedia]:
            previous = tuple(self._replace(item, session) for item in media)
            reserve_sources(self._database, media, session)
            return previous

        return self._transaction(replace_batch)

    def set_primary(
        self, fragment_id: MuseumNumber, media_id: MediaId
    ) -> Sequence[Media]:
        def promote(session: ClientSession) -> Sequence[Media]:
            documents = self._collection.find(
                {"state": "active", "associations.fragmentId": str(fragment_id)},
                session=session,
            )
            stored = tuple(load_stored(document) for document in documents)
            if not any(item.media.id == media_id for item in stored):
                raise MediaNotFoundError(media_id)
            replacements = tuple(
                attr.evolve(
                    item,
                    media=with_primary(
                        item.media, fragment_id, item.media.id == media_id
                    ),
                )
                for item in stored
            )
            for replacement in replacements:
                self._replace(replacement, session)
            return fragment_media_in_order(
                fragment_id, tuple(item.media for item in replacements)
            )

        return self._transaction(promote)

    def delete(self, media_id: MediaId) -> Optional[StoredMedia]:
        def tombstone(session: ClientSession) -> Optional[StoredMedia]:
            document = self._collection.find_one(
                {"_id": str(media_id)}, session=session
            )
            if document is None:
                return None
            if document["state"] == "active":
                document.update(state="deleted", deletionToken=str(uuid.uuid4()))
                self._collection.replace_one(
                    {"_id": str(media_id)}, document, session=session
                )
            require_unbound(self._database, media_id, session)
            stored = load_stored(document)
            block_legacy_photos(self._database, session, stored.media)
            return stored

        return self._transaction(tombstone)

    def finish_delete(self, media: StoredMedia) -> None:
        if media.deletion_token is None:
            return
        expected = {
            "_id": str(media.media.id),
            "state": "deleted",
            "deletionToken": media.deletion_token,
        }

        def finish(session: ClientSession) -> None:
            result = self._collection.delete_one(expected, session=session)
            if result.deleted_count:
                require_unbound(self._database, media.media.id, session)
                self._database[SOURCE_COLLECTION].delete_many(
                    {"mediaId": str(media.media.id)}, session=session
                )

        self._transaction(finish)

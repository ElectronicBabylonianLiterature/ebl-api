"""All persistent effects share one retriable snapshot transaction."""

from dataclasses import dataclass
from typing import Iterable, cast

from pymongo.client_session import ClientSession
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError, PyMongoError

from ebl.changelog import Changelog
from ebl.errors import ConflictError
from ebl.fragmentarium.application.annotation_target import STALE
from ebl.fragmentarium.application.annotations_repository import AnnotationSnapshot
from ebl.fragmentarium.application.cropped_sign_image import (
    CroppedSignImage,
    CroppedSignImageSchema,
)
from ebl.fragmentarium.infrastructure.mongo_annotation_reads import (
    COLLECTION,
    FRAGMENT_FIELDS,
    current,
)
from ebl.media.infrastructure.media_documents import load_stored
from ebl.mongo_transaction import run_in_transaction

CROPS = "cropped_sign_images"


def _fence(
    database: Database, snapshot: AnnotationSnapshot, session: ClientSession
) -> None:
    target = snapshot.target
    touch = {"$inc": {"annotationFence": 1}}
    photo = database["media"].find_one_and_update(
        {
            "_id": str(target.media_id),
            "state": "active",
            "associations.fragmentId": str(target.number),
        },
        touch,
        session=session,
    )
    if not photo or load_stored(photo) != snapshot.stored:
        raise ConflictError("Photo or permissions changed. Reload this photograph.")
    before = database["fragments"].find_one_and_update(
        {"_id": str(target.number)}, touch, projection=FRAGMENT_FIELDS, session=session
    )
    if before != snapshot.fragment:
        raise ConflictError("Fragment or permissions changed. Reload the fragment.")


def _ids(document: dict) -> set[str]:
    return {
        entry["croppedSign"]["imageId"]
        for entry in document["annotations"]
        if entry.get("croppedSign")
    }


def _insert_crops(
    database: Database,
    crops: Iterable[CroppedSignImage],
    key: dict,
    session: ClientSession,
) -> None:
    schema = CroppedSignImageSchema()
    images = []
    size = 0
    for crop in crops:
        images.append({**cast(dict, schema.dump(crop)), **key})
        size += len(crop.image)
        if size >= 8 * 1024 * 1024 or len(images) >= 128:
            database[CROPS].insert_many(images, session=session)
            images = []
            size = 0
    if images:
        database[CROPS].insert_many(images, session=session)


@dataclass(frozen=True)
class AnnotationPublication:
    snapshot: AnnotationSnapshot
    document: dict
    crops: Iterable[CroppedSignImage]
    changelog: Changelog
    profile: dict

    @property
    def historical(self) -> bool:
        old = self.snapshot.previous
        return old is not None and "mediaId" not in old

    def _write(self, database: Database, session: ClientSession) -> None:
        target = self.snapshot.target
        old = self.snapshot.previous
        if old is None:
            database[COLLECTION].insert_one(dict(self.document), session=session)
            return
        predicate: dict = {"_id": old["_id"], "fragmentNumber": str(target.number)}
        if self.historical:
            predicate["mediaId"] = {"$exists": False}
        else:
            predicate.update(
                target.key,
                revision=target.revision,
                annotationRevision=self.snapshot.version,
            )
        result = database[COLLECTION].replace_one(
            predicate, self.document, session=session
        )
        if result.matched_count != 1:
            raise ConflictError(STALE)

    def commit(self, database: Database, session: ClientSession) -> None:
        target, old = self.snapshot.target, self.snapshot.previous
        _fence(database, self.snapshot, session)
        if (
            current(database, target, historical=self.historical, session=session)
            != old
        ):
            raise ConflictError(STALE)
        key = target.crop_key
        active = _ids(self.document)
        retired = _ids(old) - active if old and not self.historical else set()
        _insert_crops(database, self.crops, key, session)
        if active and database[CROPS].count_documents(
            {**key, "_id": {"$in": list(active)}}, session=session
        ) != len(active):
            raise ConflictError("Crops missing. Request regeneration before editing.")
        self._write(database, session)
        identity = {"_id": target.key}
        self.changelog.create(
            "annotations",
            self.profile,
            {**(old or {}), **identity},
            {**self.document, **identity},
            session=session,
        )
        if retired:
            database[CROPS].delete_many(
                {**key, "_id": {"$in": list(retired)}}, session=session
            )

    def publish(self, database: Database) -> None:
        def commit(session: ClientSession) -> None:
            self.commit(database, session)

        try:
            run_in_transaction(database.client, commit)
        except DuplicateKeyError as error:
            raise ConflictError(STALE) from error
        except PyMongoError as error:
            if error.has_error_label("UnknownTransactionCommitResult"):
                raise ConflictError(
                    "Save result unknown. Reload before retrying."
                ) from error
            raise

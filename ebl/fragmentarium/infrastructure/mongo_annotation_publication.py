"""All persistent effects share one retriable snapshot transaction."""

from typing import Iterable, cast

from pymongo.client_session import ClientSession
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError, PyMongoError

from ebl.changelog import Changelog
from ebl.errors import ConflictError, NotFoundError
from ebl.fragmentarium.application.annotation_target import (
    HISTORICAL,
    STALE,
    AnnotationTarget,
)
from ebl.fragmentarium.application.annotations_repository import AnnotationSnapshot
from ebl.fragmentarium.application.cropped_sign_image import (
    CroppedSignImage,
    CroppedSignImageSchema,
)
from ebl.media.infrastructure.media_documents import load_stored
from ebl.mongo_transaction import run_in_transaction
from ebl.transliteration.domain.museum_number import MuseumNumber

COLLECTION = "annotations"
CROPS = "cropped_sign_images"
FRAGMENT_FIELDS = {"authorizedScopes": 1, "text": 1}


def fragment(database: Database, number: MuseumNumber) -> dict:
    document = database["fragments"].find_one({"_id": str(number)}, FRAGMENT_FIELDS)
    if document is None:
        raise NotFoundError(f"Fragment {number} not found.")
    return document


def current(
    database: Database,
    target: AnnotationTarget,
    *,
    historical: bool = False,
    session: ClientSession | None = None,
) -> dict | None:
    records = database[COLLECTION].find(
        {"fragmentNumber": str(target.number)},
        {"mediaId": 1, "revision": 1, "annotationRevision": 1, "frame": 1},
        session=session,
    )
    selected = None
    for record in records:
        if historical:
            if selected is not None or any(
                key in record
                for key in ("mediaId", "revision", "annotationRevision", "frame")
            ):
                raise ConflictError(HISTORICAL)
        else:
            if (
                not record.get("mediaId")
                or not record.get("revision")
                or type(record.get("annotationRevision")) is not int
                or record["annotationRevision"] < 1
                or record.get("frame") != "upright-percent-v1"
            ):
                raise ConflictError(HISTORICAL)
            if record["mediaId"] != str(target.media_id):
                continue
            if selected is not None or record["revision"] != target.revision:
                raise ConflictError(
                    "Original changed. A curator must review the binding."
                )
        selected = record
    if selected is None:
        if historical:
            raise ConflictError(HISTORICAL)
        return None
    result = database[COLLECTION].find_one({"_id": selected["_id"]}, session=session)
    if result is None or any(
        result.get(key) != value for key, value in selected.items()
    ):
        raise ConflictError(STALE)
    return result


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


def publish(
    database: Database,
    snapshot: AnnotationSnapshot,
    document: dict,
    crops: Iterable[CroppedSignImage],
    changelog: Changelog,
    profile: dict,
) -> None:
    target, old = snapshot.target, snapshot.previous
    historical = old is not None and "mediaId" not in old
    key = target.crop_key
    schema = CroppedSignImageSchema()
    active = _ids(document)
    retired = _ids(old) - active if old and not historical else set()

    def commit(session: ClientSession) -> None:
        _fence(database, snapshot, session)
        if current(database, target, historical=historical, session=session) != old:
            raise ConflictError(STALE)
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
        if active and database[CROPS].count_documents(
            {**key, "_id": {"$in": list(active)}}, session=session
        ) != len(active):
            raise ConflictError("Crops missing. Request regeneration before editing.")
        if old is None:
            database[COLLECTION].insert_one(dict(document), session=session)
        else:
            predicate = {"_id": old["_id"], "fragmentNumber": str(target.number)}
            if historical:
                predicate["mediaId"] = {"$exists": False}
            else:
                predicate.update(
                    target.key,
                    revision=target.revision,
                    annotationRevision=snapshot.version,
                )
            result = database[COLLECTION].replace_one(
                predicate, document, session=session
            )
            if result.matched_count != 1:
                raise ConflictError(STALE)
        identity = {"_id": target.key}
        changelog.create(
            "annotations",
            profile,
            {**(old or {}), **identity},
            {**document, **identity},
            session=session,
        )
        if retired:
            database[CROPS].delete_many(
                {**key, "_id": {"$in": list(retired)}}, session=session
            )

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

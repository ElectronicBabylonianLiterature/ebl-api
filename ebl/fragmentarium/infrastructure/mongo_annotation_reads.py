from pymongo.client_session import ClientSession
from pymongo.database import Database

from ebl.errors import ConflictError, NotFoundError
from ebl.fragmentarium.application.annotation_target import (
    HISTORICAL,
    STALE,
    AnnotationTarget,
)
from ebl.transliteration.domain.museum_number import MuseumNumber

COLLECTION = "annotations"
FRAGMENT_FIELDS = {"authorizedScopes": 1, "text": 1}
BINDING = {"mediaId": 1, "revision": 1, "annotationRevision": 1, "frame": 1}


def fragment(database: Database, number: MuseumNumber) -> dict:
    document = database["fragments"].find_one({"_id": str(number)}, FRAGMENT_FIELDS)
    if document is None:
        raise NotFoundError(f"Fragment {number} not found.")
    return document


def _matches(record: dict, target: AnnotationTarget, duplicate: bool) -> bool:
    version = record.get("annotationRevision")
    if type(version) is not int or version < 1:
        raise ConflictError(HISTORICAL)
    if (
        not record.get("mediaId")
        or not record.get("revision")
        or record.get("frame") != "upright-percent-v1"
    ):
        raise ConflictError(HISTORICAL)
    if record["mediaId"] != str(target.media_id):
        return False
    if duplicate or record["revision"] != target.revision:
        raise ConflictError("Original changed. A curator must review the binding.")
    return True


def current(
    database: Database,
    target: AnnotationTarget,
    *,
    historical: bool = False,
    session: ClientSession | None = None,
) -> dict | None:
    records = database[COLLECTION].find(
        {"fragmentNumber": str(target.number)},
        BINDING,
        session=session,
    )
    selected = None
    for record in records:
        if historical:
            if selected is not None or any(key in record for key in BINDING):
                raise ConflictError(HISTORICAL)
        elif not _matches(record, target, selected is not None):
            continue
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

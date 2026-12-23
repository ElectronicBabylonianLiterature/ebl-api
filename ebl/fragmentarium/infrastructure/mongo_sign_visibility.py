from typing import Sequence

from marshmallow import EXCLUDE
from pymongo.database import Database

from ebl.common.domain.scopes import Scope
from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.fragmentarium.application.annotation_validation import revision_of, text_of
from ebl.fragmentarium.application.annotations_repository import SignMatch
from ebl.fragmentarium.domain.date import DateSchema
from ebl.media.application.media_access import can_read
from ebl.media.application.media_runtime import MediaRuntime
from ebl.media.application.media_tiles import revision_for
from ebl.media.infrastructure.media_documents import load_stored
from ebl.users.domain.user import User


def _current_sets(database: Database, numbers: set[str]) -> dict[str, dict[str, dict]]:
    records = database["annotations"].find(
        {"fragmentNumber": {"$in": list(numbers)}},
        {
            "fragmentNumber": 1,
            "mediaId": 1,
            "revision": 1,
            "annotationRevision": 1,
            "textRevision": 1,
            "frame": 1,
        },
    )
    blocked = set()
    current: dict[str, dict[str, dict]] = {}
    for record in records:
        number = record["fragmentNumber"]
        identifier = record.get("mediaId")
        bindings = current.setdefault(number, {})
        if not isinstance(identifier, str) or not identifier or identifier in bindings:
            blocked.add(number)
            continue
        if (
            not record.get("revision")
            or type(record.get("annotationRevision")) is not int
            or record["annotationRevision"] < 1
            or record.get("frame") != "upright-percent-v1"
        ):
            blocked.add(number)
        else:
            bindings[identifier] = record
    return {number: rows for number, rows in current.items() if number not in blocked}


def _authorized_photos(
    database: Database, groups: Sequence[SignMatch], user: User, runtime: MediaRuntime
) -> set[AnnotationTarget]:
    identifiers = {str(group.target.media_id) for group in groups}
    if not identifiers:
        return set()
    records = database["media"].find(
        {"_id": {"$in": list(identifiers)}, "state": "active", "type": "PHOTO"}
    )
    photos = [load_stored(record) for record in records]
    authorized = [item for item in photos if can_read(user, item.media)]
    tiles = (
        runtime.tiles.available([item.media for item in authorized])
        if runtime.tiles
        else {}
    )
    ready = runtime.annotation_ready_ids(authorized, tiles)
    return {
        AnnotationTarget(
            association.fragment_id, item.media.id, revision_for(item.media)
        )
        for item in authorized
        if str(item.media.id) in ready
        for association in item.media.associations
    }


def visible_signs(
    database: Database, groups: Sequence[SignMatch], user: User, runtime: MediaRuntime
) -> dict[AnnotationTarget, dict]:
    if not groups:
        return {}
    numbers = {str(group.target.number) for group in groups}
    bindings = _current_sets(database, numbers)
    fragments = database["fragments"].find(
        {"_id": {"$in": list(bindings)}},
        {"text": 1, "authorizedScopes": 1, "date": 1},
    )
    revisions = {}
    dates = {}
    schema = DateSchema(unknown=EXCLUDE)
    for fragment in fragments:
        scopes = [
            Scope.from_string(scope) for scope in fragment.get("authorizedScopes", [])
        ]
        if user.can_read_fragment(scopes):
            number = fragment["_id"]
            revisions[number] = revision_of(text_of(fragment))
            dates[number] = schema.dump(
                schema.load(fragment["date"]) if fragment.get("date") else None
            )
    candidates = []
    for group in groups:
        target = group.target
        number = str(target.number)
        record = bindings.get(number, {}).get(str(target.media_id))
        if not record or number not in revisions:
            continue
        if (
            record.get("textRevision") == revisions[number]
            and record["revision"] == target.revision
            and record["annotationRevision"] == group.version
        ):
            candidates.append(group)
    ready = _authorized_photos(database, candidates, user, runtime)
    return {
        group.target: dates[str(group.target.number)]
        for group in candidates
        if group.target in ready
    }

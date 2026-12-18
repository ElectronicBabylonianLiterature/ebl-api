from typing import Callable, Sequence

from pymongo.database import Database

from ebl.media.domain import MediaId, MediaImportSource
from ebl.media.infrastructure.media_documents import source_key
from ebl.media.infrastructure.mongo_media_reader import MEDIA_COLLECTION
from ebl.media.infrastructure.mongo_media_sources import SOURCE_COLLECTION
from ebl.transliteration.domain.museum_number import MuseumNumber


def missing_fragments(
    database: Database,
) -> Callable[[Sequence[MuseumNumber]], set[MuseumNumber]]:
    def find(numbers: Sequence[MuseumNumber]) -> set[MuseumNumber]:
        ids = [str(number) for number in numbers]
        present = {
            document["_id"]
            for document in database["fragments"].find(
                {"_id": {"$in": ids}}, {"_id": 1}
            )
        }
        return {number for number in numbers if str(number) not in present}

    return find


def missing_references(database: Database) -> Callable[[Sequence[str]], set[str]]:
    def find(ids: Sequence[str]) -> set[str]:
        present = {
            document["_id"]
            for document in database["bibliography"].find(
                {"_id": {"$in": list(ids)}}, {"_id": 1}
            )
        }
        return set(ids) - present

    return find


def pending_deletion(
    database: Database,
) -> Callable[[MediaId, MediaImportSource], bool]:
    media = database[MEDIA_COLLECTION]

    def pending(media_id: MediaId, source: MediaImportSource) -> bool:
        key = source_key(source)
        if media.find_one(
            {
                "$or": [{"_id": str(media_id)}, {"sourceKey": key}],
                "state": {"$ne": "active"},
            },
            {"_id": 1},
        ):
            return True
        reservation = database[SOURCE_COLLECTION].find_one({"_id": key})
        return (
            reservation is not None
            and media.find_one(
                {"_id": reservation["mediaId"], "state": "active"}, {"_id": 1}
            )
            is None
        )

    return pending

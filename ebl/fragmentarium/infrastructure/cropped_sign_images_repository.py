from typing import Iterator, cast

from marshmallow import EXCLUDE
from pymongo import ReadPreference
from pymongo.database import Database

from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.fragmentarium.application.cropped_sign_image import (
    CroppedSignImage,
    CroppedSignImageSchema,
)
from ebl.fragmentarium.application.cropped_sign_images_repository import (
    CroppedSignImagesRepository,
)
from ebl.fragmentarium.infrastructure.mongo_annotation_publication import CROPS
from ebl.mongo_collection import MongoCollection


class MongoCroppedSignImagesRepository(CroppedSignImagesRepository):
    def __init__(self, database: Database) -> None:
        self._collection = MongoCollection(
            database.with_options(read_preference=ReadPreference.PRIMARY), CROPS
        )

    def _matching(
        self, requests: dict[AnnotationTarget, set[str]], projection: dict | None = None
    ) -> Iterator[tuple[AnnotationTarget, dict]]:
        if not requests:
            return
        by_media = {
            (str(target.number), str(target.media_id), target.revision): target
            for target in requests
        }
        documents = self._collection.find_many(
            {
                "$or": [
                    {**target.crop_key, "_id": {"$in": list(identifiers)}}
                    for target, identifiers in requests.items()
                ]
            },
            projection,
        )
        for document in documents:
            target = by_media[
                document["fragment_number"], document["mediaId"], document["revision"]
            ]
            yield target, document

    def available(
        self, requests: dict[AnnotationTarget, set[str]]
    ) -> set[tuple[AnnotationTarget, str]]:
        projection = {"fragment_number": 1, "mediaId": 1, "revision": 1}
        return {
            (target, row["_id"]) for target, row in self._matching(requests, projection)
        }

    def query_batch(
        self, requests: dict[AnnotationTarget, set[str]]
    ) -> dict[AnnotationTarget, dict[str, CroppedSignImage]]:
        grouped: dict[AnnotationTarget, dict[str, CroppedSignImage]] = {
            target: {} for target in requests
        }
        schema = CroppedSignImageSchema(unknown=EXCLUDE)
        for target, document in self._matching(requests):
            grouped[target][document["_id"]] = cast(
                CroppedSignImage, schema.load(document)
            )
        return grouped

    def query_by_id(self, target: AnnotationTarget, image_id: str) -> CroppedSignImage:
        document = self._collection.find_one({"_id": image_id, **target.crop_key})
        return cast(
            CroppedSignImage, CroppedSignImageSchema(unknown=EXCLUDE).load(document)
        )

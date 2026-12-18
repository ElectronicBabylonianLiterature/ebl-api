from typing import cast

from marshmallow import EXCLUDE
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
        self._collection = MongoCollection(database, CROPS)

    def query_batch(
        self, requests: dict[AnnotationTarget, set[str]]
    ) -> dict[AnnotationTarget, dict[str, CroppedSignImage]]:
        grouped: dict[AnnotationTarget, dict[str, CroppedSignImage]] = {
            target: {} for target in requests
        }
        if not requests:
            return grouped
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
            }
        )
        schema = CroppedSignImageSchema(unknown=EXCLUDE)
        for document in documents:
            target = by_media[
                document["fragment_number"], document["mediaId"], document["revision"]
            ]
            grouped[target][document["_id"]] = cast(
                CroppedSignImage, schema.load(document)
            )
        return grouped

    def query_by_id(self, target: AnnotationTarget, image_id: str) -> CroppedSignImage:
        document = self._collection.find_one({"_id": image_id, **target.crop_key})
        return cast(
            CroppedSignImage, CroppedSignImageSchema(unknown=EXCLUDE).load(document)
        )

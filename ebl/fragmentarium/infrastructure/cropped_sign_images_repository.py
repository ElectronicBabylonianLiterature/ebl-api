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

    def query_by_id(self, target: AnnotationTarget, image_id: str) -> CroppedSignImage:
        return CroppedSignImageSchema().load(
            self._collection.find_one({"_id": image_id, **target.crop_key}),
            unknown=EXCLUDE,
        )

import uuid
from typing import NewType

import attr
from marshmallow import Schema, fields, post_load

from ebl.transliteration.domain.museum_number import MuseumNumber

Base64 = NewType("Base64", str)


@attr.s(auto_attribs=True, frozen=True)
class CroppedSignImage:
    image_id: str
    image: Base64
    fragment_number: MuseumNumber

    @classmethod
    def create(cls, image: Base64, fragment_number: MuseumNumber) -> "CroppedSignImage":
        return cls(str(uuid.uuid4()), image, fragment_number)


class CroppedSignImageSchema(Schema):
    image_id = fields.Str(required=True, data_key="_id")
    image = fields.Str(required=True)
    fragment_number = fields.Str(required=True)

    @post_load
    def make_cropped_sign_image(
        self, data: dict[str, str], **kwargs: object
    ) -> CroppedSignImage:
        return CroppedSignImage(
            image_id=data["image_id"],
            image=Base64(data["image"]),
            fragment_number=MuseumNumber.of(data["fragment_number"]),
        )


@attr.attrs(auto_attribs=True, frozen=True)
class CroppedSign:
    image_id: str
    label: str


class CroppedSignSchema(Schema):
    image_id = fields.String(required=True, data_key="imageId")
    label = fields.String(required=True)

    @post_load
    def make_cropped_sign(self, data: dict[str, str], **kwargs: object) -> CroppedSign:
        return CroppedSign(data["image_id"], data["label"])

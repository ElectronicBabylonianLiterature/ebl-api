import pytest

from ebl.errors import NotFoundError
from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.fragmentarium.application.cropped_sign_image import (
    Base64,
    CroppedSignImage,
    CroppedSignImageSchema,
)
from ebl.fragmentarium.infrastructure.cropped_sign_images_repository import (
    MongoCroppedSignImagesRepository,
)
from ebl.tests.media.factories import DEFAULT_MEDIA_ID, SECOND_PHOTO_MEDIA_ID
from ebl.transliteration.domain.museum_number import MuseumNumber


def test_query_requires_original_and_binding(database):
    repository = MongoCroppedSignImagesRepository(database)
    number = MuseumNumber.of("K.1")
    target = AnnotationTarget.parse(number, DEFAULT_MEDIA_ID, "revision")
    database["cropped_sign_images"].insert_one(
        {"_id": "image", "image": "abc", **target.crop_key}
    )
    assert repository.query_by_id(target, "image").image == "abc"
    assert repository.query_batch({}) == {}
    for other in (
        AnnotationTarget.parse(number, SECOND_PHOTO_MEDIA_ID, "revision"),
        AnnotationTarget.parse(number, DEFAULT_MEDIA_ID, "other"),
    ):
        with pytest.raises(NotFoundError):
            repository.query_by_id(other, "image")
        images = repository.query_batch({other: {"image"}, target: {"image"}})
        assert images[target]["image"].image == "abc"
        assert not images[other]


def test_cropped_sign_image_schema_with_fragment_number():
    fragment_number = MuseumNumber("BM", "12345")
    image = CroppedSignImage("test-id", Base64("test-data"), fragment_number)
    schema = CroppedSignImageSchema()

    dumped = schema.dump(image)
    expected = {"_id": "test-id", "image": "test-data", "fragment_number": "BM.12345"}
    assert dumped == expected

    loaded = schema.load(expected)
    assert isinstance(loaded, CroppedSignImage)
    assert loaded.image_id == "test-id"
    assert loaded.image == "test-data"
    assert loaded.fragment_number == fragment_number

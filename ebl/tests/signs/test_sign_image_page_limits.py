import pytest

from ebl.errors import DataError
from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.fragmentarium.application.annotations_repository import SignMatch
from ebl.fragmentarium.application.sign_image_page import SignImagePage
from ebl.fragmentarium.infrastructure.sign_image_cursor import (
    decode_cursor,
    encode_cursor,
)
from ebl.tests.media.factories import DEFAULT_MEDIA_ID, media_id
from ebl.transliteration.domain.museum_number import MuseumNumber


@pytest.mark.parametrize("field", ["source", "id", "entry"])
def test_cursor_rejects_non_string_in_each_position(field: str) -> None:
    key = {"source": "K.1", "id": DEFAULT_MEDIA_ID, "entry": "one"}
    token = encode_cursor({**key, field: 1})
    with pytest.raises(DataError, match="Invalid sign image cursor"):
        decode_cursor(token)


def test_first_visible_image_must_fit_response_budget() -> None:
    target = AnnotationTarget(MuseumNumber.of("K.1"), media_id(), "revision")
    match = SignMatch(fragment_number=target.number, target=target, version=1)
    page = SignImagePage(offset=None, cursor="start", limit=1, max_bytes=4)
    row = {"image": "YQ=="}
    assert page.response([match], [(0, row)]) == {"items": [row], "nextCursor": None}
    with pytest.raises(DataError, match="Sign image exceeds the response limit"):
        page.response([match], [(0, {"image": "YWJjZA=="})])

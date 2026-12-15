import attr
import pytest

from ebl.media.application.media_dtos import FragmentMediaItemDto
from ebl.media.application.media_schemas import FragmentMediaItemDtoSchema
from ebl.media.domain import MediaReference
from ebl.media.infrastructure.media_documents import (
    load_reference,
    load_stored,
    reference_document,
    stored_document,
)
from ebl.tests.media.factories import copy_media, stored_media
from ebl.transliteration.domain.museum_number import MuseumNumber

WITH_PAGES = MediaReference("arnaud1985textes", pages="23", notes="plate")


def test_reference_without_pages_is_stored_as_plain_id() -> None:
    assert reference_document(MediaReference("arnaud1985textes")) == (
        "arnaud1985textes"
    )


def test_reference_with_pages_and_notes_is_stored_as_object() -> None:
    assert reference_document(WITH_PAGES) == {
        "id": "arnaud1985textes",
        "pages": "23",
        "notes": "plate",
    }
    assert reference_document(MediaReference("x", pages="5")) == {
        "id": "x",
        "pages": "5",
    }


@pytest.mark.parametrize(
    "document, expected",
    [
        ("arnaud1985textes", MediaReference("arnaud1985textes")),
        ({"id": "arnaud1985textes"}, MediaReference("arnaud1985textes")),
        (
            {"id": "arnaud1985textes", "pages": "23", "notes": "plate"},
            WITH_PAGES,
        ),
    ],
)
def test_load_reference_accepts_both_forms(document, expected) -> None:
    assert load_reference(document) == expected


def test_references_round_trip_through_storage() -> None:
    media = attr.evolve(copy_media(), references=(MediaReference("plain"), WITH_PAGES))
    loaded = load_stored(stored_document(stored_media(media))).media
    assert loaded.references == (MediaReference("plain"), WITH_PAGES)


@pytest.mark.parametrize("field", ["pages", "notes"])
def test_blank_pages_and_notes_are_rejected(field) -> None:
    with pytest.raises(ValueError):
        MediaReference("x", **{field: " "})


def test_response_includes_pages_and_notes_only_when_present() -> None:
    media = attr.evolve(copy_media(), references=(MediaReference("plain"), WITH_PAGES))
    fragment = media.associations[0].fragment_id
    dto = FragmentMediaItemDto.of(fragment, media)
    dumped = FragmentMediaItemDtoSchema().dump(dto)
    assert dumped["references"] == [
        {"id": "plain"},
        {"id": "arnaud1985textes", "pages": "23", "notes": "plate"},
    ]
    assert isinstance(fragment, MuseumNumber)

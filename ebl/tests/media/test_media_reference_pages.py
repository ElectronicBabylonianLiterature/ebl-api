import attr
import pytest

from ebl.media.application.media_dtos import FragmentMediaItemDto
from ebl.media.application.media_schemas import FragmentMediaItemDtoSchema
from ebl.media.domain import MediaReference
from ebl.media.infrastructure.media_documents import (
    load_references,
    load_stored,
    references_document,
    stored_document,
)
from ebl.tests.media.factories import copy_media, stored_media

PLAIN = MediaReference("plain")
WITH_PAGES = MediaReference("arnaud1985textes", pages="23", notes="plate")
PAGES_ONLY = MediaReference("x", pages="5")


def test_references_without_details_keep_the_plain_id_list() -> None:
    assert references_document((PLAIN, MediaReference("other"))) == {
        "references": ["plain", "other"]
    }


def test_details_are_stored_in_a_parallel_field() -> None:
    assert references_document((PLAIN, WITH_PAGES, PAGES_ONLY)) == {
        "references": ["plain", "arnaud1985textes", "x"],
        "referenceDetails": [{}, {"pages": "23", "notes": "plate"}, {"pages": "5"}],
    }


@pytest.mark.parametrize(
    "document, expected",
    [
        ({"references": ["plain"]}, (PLAIN,)),
        ({"references": ["plain"], "referenceDetails": None}, (PLAIN,)),
        (
            {
                "references": ["plain", "arnaud1985textes"],
                "referenceDetails": [{}, {"pages": "23", "notes": "plate"}],
            },
            (PLAIN, WITH_PAGES),
        ),
    ],
)
def test_load_references(
    document: dict[str, object], expected: tuple[MediaReference, ...]
) -> None:
    assert load_references(document) == expected


def test_mismatched_details_are_rejected() -> None:
    with pytest.raises(ValueError):
        load_references({"references": ["a", "b"], "referenceDetails": [{}]})


def test_references_round_trip_through_storage() -> None:
    media = attr.evolve(copy_media(), references=(PLAIN, WITH_PAGES))
    document = stored_document(stored_media(media))
    assert document["references"] == ["plain", "arnaud1985textes"]
    assert load_stored(document).media.references == (PLAIN, WITH_PAGES)


@pytest.mark.parametrize("field", ["pages", "notes"])
def test_blank_pages_and_notes_are_rejected(field: str) -> None:
    with pytest.raises(ValueError):
        MediaReference("x", **{field: " "})


def test_response_includes_pages_and_notes_only_when_present() -> None:
    media = attr.evolve(copy_media(), references=(PLAIN, WITH_PAGES))
    fragment = media.associations[0].fragment_id
    dumped = FragmentMediaItemDtoSchema().dump(FragmentMediaItemDto.of(fragment, media))
    assert dumped["references"] == [
        {"id": "plain"},
        {"id": "arnaud1985textes", "pages": "23", "notes": "plate"},
    ]

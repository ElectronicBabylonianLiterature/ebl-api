import attr
import pytest

from ebl.media.application.media_dtos import FragmentMediaItemDto
from ebl.media.application.media_schemas import FragmentMediaItemDtoSchema
from ebl.media.domain import MediaReference
from ebl.media.infrastructure.media_documents import load_stored, stored_document
from ebl.media.infrastructure.media_reference_documents import (
    load_references,
    references_document,
)
from ebl.tests.media.factories import copy_media, stored_media

PLAIN = MediaReference("plain")
WITH_PAGES = MediaReference("arnaud1985textes", pages="23", notes="plate")
PAGES_ONLY = MediaReference("x", pages="5")
NOTES_ONLY = MediaReference("y", notes="obverse only")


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


@pytest.mark.parametrize(
    "document",
    [
        {"references": ["a", "b"], "referenceDetails": [{}]},
        {"references": ["a"], "referenceDetails": []},
        {"references": ["a"], "referenceDetails": "pages 23"},
        {"references": ["a"], "referenceDetails": {"pages": "23"}},
        {"references": ["a"], "referenceDetails": ["pages 23"]},
        {"references": ["a"], "referenceDetails": [{"pages": 23}]},
        {"references": ["a"], "referenceDetails": [{"notes": ["x"]}]},
        {"references": "a"},
        {"references": ["a", 1]},
    ],
)
def test_malformed_reference_documents_are_rejected(
    document: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        load_references(document)


def test_notes_without_pages_are_stored_and_loaded() -> None:
    document = references_document((NOTES_ONLY,))
    assert document == {
        "references": ["y"],
        "referenceDetails": [{"notes": "obverse only"}],
    }
    assert load_references(document) == (NOTES_ONLY,)


def test_mixed_details_keep_their_positions_through_storage() -> None:
    references = (WITH_PAGES, PLAIN, NOTES_ONLY, PAGES_ONLY)
    media = attr.evolve(copy_media(), references=references)
    document = stored_document(stored_media(media))
    assert document["references"] == ["arnaud1985textes", "plain", "y", "x"]
    assert load_stored(document).media.references == references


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
    assert isinstance(dumped, dict)
    assert dumped["references"] == [
        {"id": "plain"},
        {"id": "arnaud1985textes", "pages": "23", "notes": "plate"},
    ]

from typing import Mapping, Sequence, cast

import pytest
from marshmallow import ValidationError

from ebl.sumerian_dictionary.infrastructure.sumerian_word_schemas import (
    SumerianWordDocumentSchema,
    SumerianWordSchema,
)
from ebl.tests.factories.sumerian_dictionary import build_complete_word
from ebl.tests.sumerian_dictionary.test_sumerian_word_schemas import MINIMAL_DOCUMENT

RENDERING_KEYS = {
    "spelling",
    "cuneiform",
    "complete",
    "signLists",
    "unrendered",
    "knownWrongCharacters",
}


def _dumped_renderings(field: str) -> Sequence[Mapping[str, object]]:
    dumped = cast(dict, SumerianWordSchema().dump(build_complete_word()))
    return dumped[field]


@pytest.mark.parametrize(
    "field,expected_keys",
    [
        ("attingerKeyRenderings", {*RENDERING_KEYS, "signs"}),
        ("attingerVariantRenderings", {*RENDERING_KEYS, "signs", "printed"}),
        ("epsd2BaseRenderings", {*RENDERING_KEYS, "signs", "doubtful"}),
        ("epsd2FormRenderings", RENDERING_KEYS),
    ],
)
def test_each_rendering_array_holds_one_shape(field: str, expected_keys: set) -> None:
    renderings = _dumped_renderings(field)

    assert renderings
    assert all(set(rendering) == expected_keys for rendering in renderings)


def test_printed_is_kept_on_attinger_variants() -> None:
    assert _dumped_renderings("attingerVariantRenderings")[0]["printed"] == (
        "˹lu˺-ga-al"
    )


SPLIT_FIELDS = (
    "attingerKeyRenderings",
    "attingerVariantRenderings",
    "epsd2BaseRenderings",
    "epsd2FormRenderings",
)
OLD_RENDERINGS = [
    {
        "spelling": "a",
        "source": "attinger",
        "kind": "key",
        "cuneiform": ["𒀀"],
        "complete": True,
    }
]


def test_a_document_with_only_the_old_renderings_array_is_refused() -> None:
    document = {
        **{
            key: value
            for key, value in MINIMAL_DOCUMENT.items()
            if key not in SPLIT_FIELDS
        },
        "renderings": OLD_RENDERINGS,
    }

    with pytest.raises(ValidationError) as error:
        SumerianWordDocumentSchema().load(document)

    assert set(error.value.messages) == set(SPLIT_FIELDS)


def test_a_stray_old_renderings_array_is_ignored() -> None:
    schema = SumerianWordDocumentSchema()

    word = schema.load({**MINIMAL_DOCUMENT, "renderings": OLD_RENDERINGS})

    assert word == schema.load(MINIMAL_DOCUMENT)
    assert "renderings" not in cast(dict, schema.dump(word))

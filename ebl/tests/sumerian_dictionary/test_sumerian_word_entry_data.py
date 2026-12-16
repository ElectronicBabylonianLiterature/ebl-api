from typing import Dict, List, Mapping, cast

import pytest
from marshmallow import ValidationError

from ebl.sumerian_dictionary.domain.sumerian_word import SumerianWord
from ebl.sumerian_dictionary.infrastructure.sumerian_word_schemas import (
    SumerianWordDocumentSchema,
    SumerianWordSchema,
)
from ebl.tests.factories.sumerian_dictionary import build_complete_word
from ebl.tests.sumerian_dictionary.test_sumerian_word_schemas import MINIMAL_DOCUMENT


def _document() -> Dict[str, object]:
    return cast(
        Dict[str, object], SumerianWordDocumentSchema().dump(build_complete_word())
    )


def _load(document: Mapping[str, object]) -> SumerianWord:
    return cast(SumerianWord, SumerianWordDocumentSchema().load(document))


def _concatenate(division: Mapping) -> str:
    text = division["label"]
    for group in division["groups"]:
        for sense in group["senses"]:
            gloss = f"«{sense['gloss']}»" if sense["quoted"] else sense["gloss"]
            text += sense["qualifier"] + gloss + sense["context"] + sense["separator"]
        for line in group["attestations"]:
            text += "".join(
                line[part]
                for part in ("context", "work", "passage", "comment", "separator")
            )
    return text


def test_entry_fields_are_on_the_wire() -> None:
    dumped = cast(dict, SumerianWordSchema().dump(build_complete_word()))

    assert dumped["attingerVerbClass"] == "I"
    assert dumped["attingerWorks"][1]["references"]["text"] == (
        "B. Alster, Wisdom (2005)."
    )
    assert dumped["attingerNotes"][0]["text"]["marks"] == [
        {"start": 5, "end": 7, "style": "i"}
    ]
    assert dumped["sources"]["attinger"]["headword"]["noteCalls"] == [
        {"offset": 5, "number": 1083}
    ]
    assert dumped["attestation"]["periods"][2] == {
        "name": "Early Dynastic",
        "epsd2": ["Early Dynastic"],
        "ebl": False,
    }
    assert dumped["epsd2Forms"][0]["tags"][1]["codes"] == [
        {"code": "eE", "meaning": "", "label": ""}
    ]
    assert dumped["epsd2BaseRenderings"][0]["signs"][2]["candidates"][0][
        "listNumber"
    ] == {"list": "LAK", "number": "672"}


def test_a_division_concatenates_to_the_printed_definition() -> None:
    division = cast(List[dict], _document()["attingerMeanings"])[0]

    assert _concatenate(division) == (
        "(I) Intrans. Litt. «être au-dessus» (nuage); "
        "Litt. «déborder» (nuage); InDesc. 402 y, "
    )


def test_compound_rendering_parts_join_to_the_spelling() -> None:
    rendering = cast(List[dict], _document()["compounds"])[0]["rendering"]

    assert (
        "".join(part["text"] for part in rendering["parts"]) == (rendering["spelling"])
    )


def test_a_document_without_entry_fields_loads_empty() -> None:
    word = _load(MINIMAL_DOCUMENT)

    assert word.attinger_verb_class == ""
    assert word.attinger_meanings == ()
    assert word.attinger_works == ()


def test_the_flat_signs_array_is_no_longer_read() -> None:
    word = _load({**MINIMAL_DOCUMENT, "signs": [{"reading": "a"}]})

    assert word == _load(MINIMAL_DOCUMENT)


def _invalid_tree(path: str, value: object) -> Dict[str, object]:
    document = _document()
    division = cast(List[dict], document["attingerMeanings"])[0]
    group = division["groups"][0]
    targets = {
        "division": division,
        "sense": group["senses"][0],
        "attestation": group["attestations"][0],
    }
    owner, key = path.split(".", 1)
    field, _, index = key.partition(":")
    target = targets[owner]
    if index:
        target[field][0][index] = value
    else:
        target[field] = value
    return document


@pytest.mark.parametrize(
    "path,value",
    [
        ("division.division", "middle"),
        ("attestation.edition", "oracc"),
        ("sense.noteCalls:part", "passage"),
        ("sense.marks:part", "work"),
        ("attestation.noteCalls:part", "gloss"),
        ("attestation.marks:part", "qualifier"),
    ],
)
def test_tree_values_outside_the_vocabulary_are_rejected(
    path: str, value: object
) -> None:
    with pytest.raises(ValidationError):
        _load(_invalid_tree(path, value))


@pytest.mark.parametrize(
    "field,value",
    [
        ("attestation", {"count": 2, "periods": ["Ur III"]}),
        (
            "attingerNotes",
            [{"id": "n", "number": 1, "field": "body", "text": {"text": ""}}],
        ),
        (
            "attingerForms",
            [
                {
                    "spelling": "a",
                    "nonStandard": True,
                    "noteCalls": [{"part": "gloss", "offset": 0, "number": 1}],
                }
            ],
        ),
        (
            "epsd2BaseRenderings",
            [
                {
                    "spelling": "a",
                    "cuneiform": [],
                    "complete": True,
                    "signs": [
                        {
                            "reading": "a",
                            "kind": "sign",
                            "candidates": [
                                {
                                    "name": "A",
                                    "utf8": "",
                                    "signList": "ebl",
                                    "listNumber": {"list": "ABZ", "number": "1"},
                                }
                            ],
                        }
                    ],
                }
            ],
        ),
    ],
)
def test_entry_values_outside_the_vocabulary_are_rejected(
    field: str, value: object
) -> None:
    with pytest.raises(ValidationError):
        _load({**MINIMAL_DOCUMENT, field: value})

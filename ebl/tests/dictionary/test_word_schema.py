from typing import Any

import pytest

from ebl.dictionary.application.word_schema import WordSchema
from ebl.dictionary.domain.word import WordOrigin


def test_serialization_and_deserialization(word):
    schema = WordSchema()
    data: Any = schema.dump(word)
    loaded: Any = schema.load(data)
    assert data == word
    assert loaded == word


def test_named_entity_tags_round_trip(word):
    word_with_tags = {**word, "namedEntityTags": ["DN", "GN"]}
    schema = WordSchema()
    data: Any = schema.dump(word_with_tags)
    assert data["namedEntityTags"] == ["DN", "GN"]
    loaded: Any = schema.load(data)
    assert loaded["namedEntityTags"] == ["DN", "GN"]


def test_named_entity_tags_default_to_empty_list_on_load(word):
    payload = {key: value for key, value in word.items() if key != "namedEntityTags"}
    schema = WordSchema()
    loaded: Any = schema.load(payload)
    assert loaded["namedEntityTags"] == []


def test_named_entity_tags_default_to_empty_list_on_dump(word):
    document = {key: value for key, value in word.items() if key != "namedEntityTags"}
    schema = WordSchema()
    data: Any = schema.dump(document)
    assert data["namedEntityTags"] == []


def test_origin_array_serialization(word):
    word_with_array_origin = {**word, "origin": ["CDA", "EBL"]}
    schema = WordSchema()
    data: Any = schema.dump(word_with_array_origin)
    assert data["origin"] == ["CDA", "EBL"]
    loaded: Any = schema.load(data)
    assert loaded["origin"] == ["CDA", "EBL"]


def test_single_origin_string_converted_to_array(word):
    word_with_string_origin = {**word, "origin": "CDA"}
    schema = WordSchema()
    data: Any = schema.dump(word_with_string_origin)
    assert data["origin"] == ["CDA"]
    loaded: Any = schema.load(data)
    assert loaded["origin"] == ["CDA"]


def test_origin_enum_list_normalized() -> None:
    schema = WordSchema()
    data = {"origin": [WordOrigin.CDA, WordOrigin.EBL]}

    normalized = schema._normalize_origin_after_load(data)

    assert normalized["origin"] == ["CDA", "EBL"]


def test_origin_enum_value_normalized() -> None:
    schema = WordSchema()
    data = {"origin": WordOrigin.CDA}

    normalized = schema._normalize_origin_after_load(data)

    assert normalized["origin"] == ["CDA"]


FULL_ENTRY = {
    "references": [
        {
            "id": "RN1597",
            "type": "DISCUSSION",
            "pages": "42",
            "notes": "Read *maškannû*.",
            "linesCited": [],
        }
    ],
    "lad": [
        {"id": "LAD009131", "lemma": "nagbu I", "meaning": "underground water, spring"},
        {"id": "LAD009132", "lemma": "nagbu II", "meaning": "totality"},
    ],
    "dal": [
        {
            "id": "P0344",
            "lemma": "pašāru(m)",
            "translation": "to release",
            "pos": "V",
            "references": {
                "AHw": "842",
                "CDA": "270",
                "CAD": "P 236",
                "SAD": None,
                "eSAD": None,
            },
            "bibliography": "",
            "discussion": None,
            "lastEdited": ["01.10.2025"],
            "version": "1",
        }
    ],
    "sadLabel": "SAD 1: B, P (2018) 74f.",
    "isGhostWord": False,
    "nominalPattern": {"pattern": "pirs", "checked": True, "uncertain": True},
    "derived": [
        [{"lemma": ["pišru"], "homonym": "I", "notes": []}],
        [{"lemma": ["tapšertu"], "homonym": "I", "notes": [], "isNew": True}],
    ],
    "createdFrom": {"source": "SAD", "note": "Not in the CDA."},
    "corpusLinks": {
        "dapca": True,
        "archibab": [{"lemma": "pašârum", "meaning": "défaire"}],
        "oracc": [{"id": "x0018842", "citationForm": "pašāru", "guideWord": "release"}],
    },
    "sed": [
        {
            "url": "http://sed-online.ru/words/21161",
            "level": "PS",
            "form": "*pšr",
            "reconstructionUrl": "http://sed-online.ru/reconstructions/1569",
        },
        {"url": "http://sed-online.ru/words/21165"},
    ],
    "attestedIn": {
        "periods": [
            {"name": "OB", "sources": ["CDA", "INDEX"]},
            {"name": "SB", "sources": ["LAD"]},
        ],
        "places": [{"name": "Mari", "sources": ["INDEX"]}],
    },
    "akkadischeGlossareUndIndices": [
        {
            "mainWord": "<i>pišrum</i>",
            "note": "",
            "reference": "Durand, MARI 7, 45",
            "AfO": "AfO 42/43 (1995/1996) 499",
            "agiID": "12345",
            "isInIndex": True,
        }
    ],
}


def test_new_fields_round_trip(word):
    entry = {
        **word,
        **FULL_ENTRY,
        "forms": [
            {
                "lemma": ["pišru"],
                "notes": [],
                "attested": True,
                "origin": ["SAD", "LAD"],
                "isGhostWord": True,
            }
        ],
    }
    schema = WordSchema()
    data: Any = schema.dump(entry)
    assert data == entry
    assert schema.load(data) == entry


def test_new_fields_are_optional(word):
    assert WordSchema().validate(word) == {}


def test_new_origins():
    assert WordOrigin("LAD") == WordOrigin.LAD
    assert WordOrigin("DAL") == WordOrigin.DAL


def test_form_origin_must_be_known(word):
    entry = {
        **word,
        "forms": [{"lemma": ["x"], "notes": [], "attested": True, "origin": ["XYZ"]}],
    }
    assert "forms" in WordSchema().validate(entry)


def test_created_from_source_must_be_an_origin(word):
    errors = WordSchema().validate({**word, "createdFrom": {"source": "NOPE"}})
    assert "createdFrom" in errors


def test_reference_type_must_be_known(word):
    reference = {
        "id": "RN1",
        "type": "NOT_A_TYPE",
        "pages": "1",
        "notes": "",
        "linesCited": [],
    }
    errors = WordSchema().validate({**word, "references": [reference]})
    assert "references" in errors


def test_reference_group(word):
    reference = {
        "id": "RN1",
        "type": "DISCUSSION",
        "pages": "1",
        "notes": "",
        "linesCited": [],
        "group": "Etymology",
    }
    schema = WordSchema()
    data: Any = schema.dump({**word, "references": [reference]})
    loaded: Any = schema.load(data)
    assert loaded["references"] == [reference]
    empty = {**reference, "group": ""}
    assert "references" in schema.validate({**word, "references": [empty]})


@pytest.mark.parametrize(
    "field,value",
    [
        ("sed", [{"url": "javascript:alert(1)"}]),
        ("sed", [{"url": "http://sed-online.ru/reconstructions/1"}]),
        ("sed", [{"url": "http://sed-online.ru/words/1", "level": "XY"}]),
        ("attestedIn", {"periods": [{"name": "Kassite", "sources": ["CDA"]}]}),
        ("attestedIn", {"periods": [{"name": "OB", "sources": []}]}),
        ("attestedIn", {"places": [{"name": "Mari", "sources": ["AHw"]}]}),
    ],
)
def test_invalid_sed_and_attestation(field, value, word):
    assert field in WordSchema().validate({**word, field: value})

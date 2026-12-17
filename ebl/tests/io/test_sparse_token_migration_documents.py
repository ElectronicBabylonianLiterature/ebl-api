from typing import Any, Dict, List, Mapping, cast

import pytest

from ebl.io.sparse_tokens.documents import (
    STORED_SIZE,
    MissingFields,
    TokenFields,
    canonical,
    fragment_token_fields,
    loadable,
    rewrite_document,
)
from ebl.io.sparse_tokens.token_keys import (
    DERIVED_TOKEN_KEYS,
    OMITTABLE_TOKEN_KEYS,
    STORED_TOKEN_DEFAULTS,
    dropped_keys,
    is_token,
    needs_sparse_rewrite,
)
from ebl.tests.fragmentarium.stored_line_shapes import legacy_shape
from ebl.tests.io.sparse_token_migration_fixtures import markup_document
from ebl.transliteration.application.storage_serialization import (
    storage_serialization,
)
from ebl.transliteration.application.text_schema import TextSchema
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark

TOKEN = {"type": "Reading", "value": "ku", "flags": [], "extra": 1}
PART = {"type": "ValueToken", "value": "k"}
BREAK = {"type": "BrokenAway", "value": "["}
SPARSE_READING = {"type": "Reading", "value": "ku", "nameParts": [PART]}


def lossy_token_fields() -> TokenFields:
    def load(document: Mapping[str, Any]) -> object:
        return document["text"]

    def dump(text: object) -> Dict[str, Any]:
        return {"text": "changed"}

    return TokenFields("fragments", ("text",), load, dump, False, True)


def test_omittable_token_keys_are_the_marked_fields() -> None:
    assert {
        "erasure",
        "nameBreaks",
        "enclosureType",
        "flags",
        "modifiers",
        "sign",
        "surrogate",
        "alignment",
        "variant",
        "hasVariantAlignment",
        "hasOmittedAlignment",
        "namedEntities",
        "realia",
        "lemmatizable",
        "alignable",
    } == OMITTABLE_TOKEN_KEYS


@pytest.mark.parametrize(
    "value,expected",
    [(TOKEN, True), ({"type": "TextLine"}, False), ({"type": {}}, False), ([], False)],
)
def test_is_token(value: Any, expected: bool) -> None:
    assert is_token(value) is expected


def test_keys_added_by_the_rewrite_are_not_dropped() -> None:
    line = {"type": "TextLine", "content": [TOKEN]}

    assert dropped_keys([line], [{**line, "prefix": "1. "}]) == frozenset()


def test_a_dropped_list_item_reports_its_keys() -> None:
    assert dropped_keys([{"lineKey": 1}], []) == {"lineKey"}


def test_a_dict_replaced_by_a_value_reports_its_keys() -> None:
    assert dropped_keys({"start": {"number": 1}}, {"start": 1}) == {"number"}


def test_a_legacy_name_split_into_breaks_drops_no_key() -> None:
    legacy = {**SPARSE_READING, "nameParts": [PART, BREAK, PART]}
    split = {**SPARSE_READING, "nameParts": [PART, PART], "nameBreaks": [BREAK]}

    assert dropped_keys([legacy], [split]) == frozenset()


def test_dropped_keys_ignore_keys_omittable_for_the_token_type() -> None:
    rewritten = {"type": "Reading", "value": "ku"}

    assert dropped_keys([TOKEN], [rewritten]) == {"extra"}


def test_dropped_keys_report_line_keys() -> None:
    line = {"type": "TextLine", "content": [], "lineKey": 1}

    assert dropped_keys([line], [{"type": "TextLine", "content": []}]) == {"lineKey"}


def test_a_key_omittable_only_for_another_token_type_is_reported() -> None:
    word = {"type": "Word", "value": "ku", "flags": ["#"]}

    assert dropped_keys([word], [{"type": "Word", "value": "ku"}]) == {"flags"}


def test_a_key_kept_on_a_token_does_not_excuse_its_drop_elsewhere() -> None:
    reading = {"type": "Reading", "value": "ku", "flags": ["#"]}
    original = [reading, {"start": {"number": 1, "flags": ["#"]}}]
    rewritten = [reading, {"start": {"number": 1}}]

    assert dropped_keys(original, rewritten) == {"flags"}


def test_a_line_number_key_dropped_next_to_a_flagged_token_is_reported() -> None:
    text = cast(dict, TextSchema().dump(parse_atf_lark("1-2. ku#")))
    text["lines"][0]["lineNumber"]["start"]["flags"] = ["#"]
    document = {"_id": "X.9", "text": text, STORED_SIZE: 1000}

    rewrite = rewrite_document(fragment_token_fields(), document, full_check=True)

    assert rewrite is not None
    assert rewrite.dropped_keys == {"flags"}


def test_a_nested_key_is_not_excused_by_the_same_key_written_elsewhere() -> None:
    text = cast(dict, TextSchema().dump(parse_atf_lark("1-2. ku")))
    del text["lines"][0]["prefix"]
    text["lines"][0]["lineNumber"]["start"]["prefix"] = "metadata"
    document = {"_id": "X.9", "text": text, STORED_SIZE: 1000}

    rewrite = rewrite_document(fragment_token_fields(), document, full_check=True)

    assert rewrite is not None
    assert rewrite.dropped_keys == {"prefix"}


def test_canonical_sorts_enclosure_types_only() -> None:
    value = {"enclosureType": ["B", "A"], "parts": [{"flags": ["?", "!"]}]}

    assert canonical(value) == {
        "enclosureType": ["A", "B"],
        "parts": [{"flags": ["?", "!"]}],
    }


def test_loadable_drops_the_id_and_the_size() -> None:
    assert loadable({"_id": 1, STORED_SIZE: 2, "text": 3}) == {"text": 3}


def test_a_rewrite_that_does_not_reload_equal_is_not_lossless() -> None:
    rewrite = rewrite_document(lossy_token_fields(), {"_id": 1, "text": [TOKEN]})

    assert rewrite is not None
    assert rewrite.lossless is False
    assert rewrite.fields == {"text": "changed"}


def test_a_document_missing_an_optional_field_is_not_rewritten() -> None:
    assert rewrite_document(lossy_token_fields(), {"_id": 1}) is None


def test_a_document_missing_a_required_field_is_unreadable() -> None:
    token_fields = TokenFields(
        "chapters", ("lines", "manuscripts"), dict, lambda value: {}, True, False
    )

    with pytest.raises(MissingFields, match="missing manuscripts"):
        rewrite_document(token_fields, {"_id": 1, "lines": []})


def test_the_stored_defaults_and_derived_keys_come_from_the_schemas() -> None:
    assert DERIVED_TOKEN_KEYS == {"lemmatizable", "alignable"}
    assert STORED_TOKEN_DEFAULTS["erasure"] == ["NONE"]
    assert STORED_TOKEN_DEFAULTS["sign"] == [None]
    assert set(STORED_TOKEN_DEFAULTS) == OMITTABLE_TOKEN_KEYS - DERIVED_TOKEN_KEYS


@pytest.mark.parametrize(
    "token,expected",
    [
        (SPARSE_READING, False),
        ({**SPARSE_READING, "flags": ["#"]}, False),
        ({**SPARSE_READING, "flags": []}, True),
        ({**SPARSE_READING, "lemmatizable": True}, True),
        ({**SPARSE_READING, "nameParts": [PART, BREAK, PART]}, True),
        ({**SPARSE_READING, "nameParts": [PART, PART], "nameBreaks": []}, False),
        ({**SPARSE_READING, "nameParts": [PART, PART]}, True),
        ({**SPARSE_READING, "nameBreaks": []}, True),
        ({**SPARSE_READING, "nameParts": [PART, PART], "nameBreaks": [BREAK]}, False),
        ({"type": "TextLine", "flags": []}, False),
    ],
)
def test_needs_sparse_rewrite(token: Dict[str, Any], expected: bool) -> None:
    assert needs_sparse_rewrite({"lines": [{"content": [token]}]}) is expected


def test_a_sparse_document_is_not_loaded() -> None:
    loaded: List[Mapping[str, Any]] = []
    token_fields = TokenFields(
        "fragments", ("text",), loaded.append, lambda value: {}, False, True
    )

    assert rewrite_document(token_fields, {"_id": 1, "text": [SPARSE_READING]}) is None
    assert loaded == []


def test_legacy_names_in_notes_and_introduction_are_split() -> None:
    legacy = legacy_shape(markup_document())
    document = {"_id": "X.9", "notes": legacy, "introduction": legacy}

    rewrite = rewrite_document(fragment_token_fields(), document)

    assert rewrite is not None
    assert (rewrite.lossless, rewrite.dropped_keys) == (True, frozenset())
    assert set(rewrite.fields) == {"notes", "introduction"}
    assert not needs_sparse_rewrite(rewrite.fields)


def test_a_fragment_with_only_an_introduction_is_rewritten() -> None:
    document = {"_id": "X.9", "introduction": legacy_shape(markup_document())}

    rewrite = rewrite_document(fragment_token_fields(), document)

    assert rewrite is not None
    assert set(rewrite.fields) == {"introduction"}


def test_only_the_fields_that_change_are_rewritten() -> None:
    with storage_serialization():
        text = TextSchema().dump(parse_atf_lark("1. ku"))
    document = {"_id": "X.9", "text": text, "notes": legacy_shape(markup_document())}

    rewrite = rewrite_document(fragment_token_fields(), document)

    assert rewrite is not None
    assert set(rewrite.fields) == {"notes"}


def test_sparse_markup_is_not_rewritten() -> None:
    with storage_serialization():
        rewritten = fragment_token_fields().dump(
            fragment_token_fields().load({"notes": markup_document()})
        )

    assert rewrite_document(fragment_token_fields(), {"_id": 1, **rewritten}) is None

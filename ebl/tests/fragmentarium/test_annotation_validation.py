import pytest

from ebl.errors import ConflictError, DataError
from ebl.fragmentarium.application.annotation_readings import (
    ReadingLabel,
    expected_reading,
)
from ebl.fragmentarium.application.annotation_validation import (
    parse_annotations,
    validate_annotations,
)
from ebl.tests.fragmentarium.annotation_support import box
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark


@pytest.mark.parametrize(
    "atf,kind,value,path",
    [
        ("1. u*", "HasSign", "u", [0, 0, 0]),
        ("1. ku#", "Damaged", "ku", [0, 0, 0]),
        ("1. {d}ku", "HasSign", "d", [0, 0, 0, 0]),
        ("@obverse", "SurfaceAtLine", "OBVERSE", [0, 0]),
        ("@column 1", "ColumnAtLine", "1", [0, 0]),
        ("$ single ruling", "RulingDollarLine", "SINGLE", [0, 0]),
        ("1. x", "UnclearSign", "x", [0, 0, 0]),
    ],
)
def test_paths_match_editor_token_semantics(atf, kind, value, path):
    text = parse_atf_lark(atf)
    entry = box()
    entry["data"].update(type=kind, value=value, path=path)
    assert "one" in validate_annotations(parse_annotations([entry]), text)
    entry["data"]["value"] = "stale"
    with pytest.raises(ConflictError):
        validate_annotations(parse_annotations([entry]), text)
    entry["data"].update(
        type="Damaged" if kind != "Damaged" else "HasSign", value=value
    )
    with pytest.raises(DataError):
        validate_annotations(parse_annotations([entry]), text)


@pytest.mark.parametrize(
    "kind,value", [("Blank", ""), ("Struct", "struct"), ("Predicted", "")]
)
def test_standalone_controls(kind, value):
    entry = box()
    entry["data"].update(type=kind, value=value, path=[])
    other = box("two")
    other["data"].update(type=kind, value=value, path=[])
    assert validate_annotations(
        parse_annotations([entry, other]), parse_atf_lark("")
    ) == {"one": "", "two": ""}


def test_reading_paths_are_unique_even_with_different_box_ids():
    with pytest.raises(DataError, match="only be linked once"):
        validate_annotations(
            parse_annotations([box(), box("two", x=50)]), parse_atf_lark("1. ku")
        )


@pytest.mark.parametrize(
    "kind", ["Number", "HasSign", "Damaged", "PartiallyBroken", "CompoundGrapheme"]
)
def test_signs_cannot_have_empty_paths(kind):
    entry = box()
    entry["data"].update(type=kind, path=[])
    with pytest.raises(DataError):
        validate_annotations(parse_annotations([entry]), parse_atf_lark("1. ku"))


def test_unclear_toolbar_control_accepts_only_x():
    entry = box()
    entry["data"].update(type="UnclearSign", value="x", path=[])
    text = parse_atf_lark("1. ku")
    assert validate_annotations(parse_annotations([entry]), text) == {"one": ""}
    entry["data"]["value"] = "ku"
    with pytest.raises(DataError):
        validate_annotations(parse_annotations([entry]), text)


@pytest.mark.parametrize("name", ["", " ", "K,U", "KU\nNU", "KU\r", "KU\x00"])
def test_reject_invalid_sign_labels(name):
    entry = box()
    entry["data"]["signName"] = name
    with pytest.raises(DataError):
        validate_annotations(parse_annotations([entry]), parse_atf_lark("1. ku"))


def test_damaged_sign_names_are_checked_against_the_current_reading():
    entry = box()
    entry["data"].update(type="Damaged", signName="NUN")
    readings = set()
    validate_annotations(
        parse_annotations([entry]), parse_atf_lark("1. ku#"), readings.update
    )
    assert readings == {ReadingLabel("NUN", "ku", 1)}


def test_qualified_reading_uses_explicit_sign():
    text = parse_atf_lark("1. ku(NU)")
    entry = box()
    entry["data"]["value"] = text.text_lines[0].content[0].parts[0].clean_value
    with pytest.raises(DataError, match="explicit sign"):
        validate_annotations(parse_annotations([entry]), text)
    entry["data"]["signName"] = "NU"
    assert validate_annotations(parse_annotations([entry]), text) == {"one": "1"}


def test_compound_reading_matches_the_editor_lookup():
    entry = box()
    entry["data"].update(type="CompoundGrapheme", value="|BI.IS|", signName="BI.IS")
    readings = set()
    validate_annotations(
        parse_annotations([entry]), parse_atf_lark("1. |BI.IS|"), readings.update
    )
    assert readings == {ReadingLabel("BI.IS", "|bi.is|", 1)}


@pytest.mark.parametrize("atf,path", [("1. ku", [0, 0]), ("1. [ku]", [0, 0, 1])])
def test_annotations_require_a_visible_terminal_sign(atf, path):
    entry = box()
    entry["data"]["path"] = path
    with pytest.raises(DataError):
        validate_annotations(parse_annotations([entry]), parse_atf_lark(atf))


def test_partially_broken_sign_must_have_a_visible_part():
    token: dict = {
        "type": "Reading",
        "name": "ku",
        "cleanValue": "ku",
        "nameParts": [{"enclosureType": ["BROKEN_AWAY"]}],
        "flags": [],
    }
    line = {"type": "TextLine", "content": [token]}
    data = parse_annotations([box()])[0].data
    with pytest.raises(DataError, match="Completely broken"):
        expected_reading(line, [0], data, set())
    token["nameParts"] = [*token["nameParts"], {"enclosureType": []}]
    assert expected_reading(line, [0], data, set()) == ("PartiallyBroken", "ku")

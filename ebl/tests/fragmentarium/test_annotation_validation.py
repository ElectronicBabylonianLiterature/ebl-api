import pytest

from ebl.errors import ConflictError, DataError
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
    assert validate_annotations(parse_annotations([entry]), parse_atf_lark("")) == {
        "one": ""
    }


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

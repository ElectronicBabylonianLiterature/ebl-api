from unittest.mock import Mock, call, patch

import pytest

from ebl.errors import DataError
from ebl.fragmentarium.application.annotation_limits import limit_resources
from ebl.fragmentarium.application.annotation_pixels import MAX_BOXES, regions
from ebl.fragmentarium.application.annotation_validation import (
    parse_annotations,
    validate_annotations,
)
from ebl.tests.fragmentarium.annotation_support import box
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark


def test_oversized_input_is_rejected_before_parsing_rows() -> None:
    with pytest.raises(DataError, match=f"at most {MAX_BOXES} annotations"):
        parse_annotations([{}] * (MAX_BOXES + 1))


def test_domain_count_limit_applies_to_already_parsed_annotations() -> None:
    entry = parse_annotations([box()])[0]
    text = parse_atf_lark("1. ku")
    with pytest.raises(DataError, match="Too many annotations"):
        validate_annotations([entry] * (MAX_BOXES + 1), text)


def test_crop_count_limit_includes_the_last_allowed_box() -> None:
    geometries = [(0.0, 0.0, 1.0, 1.0)] * MAX_BOXES
    assert regions((100, 100), geometries) == [(0, 0, 1, 1)] * MAX_BOXES
    with pytest.raises(ValueError, match="Too many changed annotation boxes"):
        regions((100, 100), [*geometries, geometries[0]])


def test_numeric_string_is_rejected_before_float_conversion() -> None:
    entry = box()
    entry["geometry"]["x"] = "10"
    with pytest.raises(DataError, match="Coordinates must be numbers"):
        parse_annotations([entry])


def test_boolean_is_not_a_coordinate() -> None:
    entry = box()
    entry["geometry"]["x"] = False
    with pytest.raises(DataError, match="Coordinates must be numbers"):
        parse_annotations([entry])


def test_blank_annotation_cannot_link_to_a_sign() -> None:
    entry = box()
    entry["data"].update(type="Blank", value="", signName="")
    annotations = parse_annotations([entry])
    with pytest.raises(DataError, match="Invalid standalone annotation"):
        validate_annotations(annotations, parse_atf_lark("1. ku"))


def test_struct_annotation_requires_its_canonical_value() -> None:
    entry = box()
    entry["data"].update(type="Struct", value="", path=[], signName="")
    annotations = parse_annotations([entry])
    with pytest.raises(DataError, match="Invalid standalone annotation"):
        validate_annotations(annotations, parse_atf_lark(""))


@pytest.mark.parametrize("field", ["value", "signName"])
def test_annotation_label_limit_applies_to_each_field(field: str) -> None:
    entry = box()
    entry["data"][field] = "A" * 1025
    annotations = parse_annotations([entry])
    with pytest.raises(DataError, match="Annotation label too long"):
        validate_annotations(annotations, parse_atf_lark("1. ku"))


def test_note_does_not_shift_sign_labels_after_object_and_seal() -> None:
    text = parse_atf_lark("@tablet\n@seal 2\n1. ku\n#note: note\n2. ku")
    annotations = parse_annotations([box(line=3)])
    assert validate_annotations(annotations, text) == {"one": "tablet 2"}


def test_worker_limits_respect_existing_hard_ceilings() -> None:
    resource = Mock(RLIM_INFINITY=-1)
    limits = {
        resource.RLIMIT_AS: (0, resource.RLIM_INFINITY),
        resource.RLIMIT_CPU: (1, 5),
        resource.RLIMIT_FSIZE: (1, 8192),
        resource.RLIMIT_CORE: (1, resource.RLIM_INFINITY),
    }
    resource.getrlimit.side_effect = limits.__getitem__
    with patch.dict("sys.modules", {"resource": resource}):
        limit_resources(memory_mib=2, cpu_seconds=10, file_bytes=4096)

    memory = 2 * 1024 * 1024
    resource.setrlimit.assert_has_calls(
        [
            call(resource.RLIMIT_AS, (memory, memory)),
            call(resource.RLIMIT_CPU, (5, 5)),
            call(resource.RLIMIT_FSIZE, (4096, 4096)),
            call(resource.RLIMIT_CORE, (0, 0)),
        ],
        any_order=True,
    )

import pytest

from ebl.transliteration.domain.atf_parsers.lark_parser import parse_text_line


@pytest.mark.parametrize(
    "atf",
    [
        "1. li-ša₂-an#-ni-ma a-bu °:\\° ma-ri li-ša₂-hi-iz",
        "1. a-bu °\\:° ma-ri",
        "1. a-bu °:\\:° ma-ri",
        "1. a-bu °ma :\\° ma-ri",
    ],
)
def test_text_line_atf_divider_in_erasure_round_trip(atf: str) -> None:
    line = parse_text_line(atf)
    assert line.atf == atf
    assert parse_text_line(line.atf) == line

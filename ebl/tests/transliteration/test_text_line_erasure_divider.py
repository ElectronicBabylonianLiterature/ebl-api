from typing import cast

import pytest

from ebl.corpus.application.line_schemas import ManuscriptLineSchema
from ebl.corpus.domain.manuscript_line import ManuscriptLine
from ebl.corpus.web.chapter_manuscript_schemas import ApiManuscriptLineSchema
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


@pytest.mark.parametrize(
    "atf",
    [
        "li-ša₂-an#-ni-ma a-bu °:\\° ma-ri li-ša₂-hi-iz",
        "a-bu °\\:° ma-ri",
        "a-bu °:\\:° ma-ri",
    ],
)
def test_manuscript_line_with_divider_in_erasure_round_trip(
    atf: str, provenance_service
) -> None:
    api_schema = ApiManuscriptLineSchema(
        context={"provenance_service": provenance_service}
    )
    manuscript_line = cast(
        ManuscriptLine,
        api_schema.load(
            {
                "manuscriptId": 1,
                "labels": ["o"],
                "number": "1",
                "atf": atf,
                "omittedWords": [],
            }
        ),
    )

    assert api_schema.dump(manuscript_line)["atf"] == atf

    stored = ManuscriptLineSchema().dump(manuscript_line)
    assert ManuscriptLineSchema().load(stored) == manuscript_line

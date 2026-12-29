from unittest.mock import Mock

import pytest

from ebl.common.query.parameter_parser import parse_transliteration
from ebl.errors import DataError
from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.application.transliteration_query_factory import (
    TransliterationQueryFactory,
)


@pytest.mark.parametrize("text", [" \n\t", "?\n---\n*"])
def test_rejects_empty_query_or_empty_compiled_line(text: str) -> None:
    factory = TransliterationQueryFactory(Mock(spec=SignRepository))
    parse = parse_transliteration(factory)
    with pytest.raises(DataError, match=r"^Empty transliteration query\.$"):
        parse({"transliteration": text})

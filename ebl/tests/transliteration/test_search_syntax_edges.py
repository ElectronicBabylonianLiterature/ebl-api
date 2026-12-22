from unittest.mock import Mock

import pytest

from ebl.errors import DataError, NotFoundError
from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.application.transliteration_query_factory import (
    MAX_QUERY_STEPS,
    TransliterationQueryFactory,
)
from ebl.transliteration.domain.search_syntax import segments
from ebl.transliteration.domain.sign import SignName


def test_unclosed_alternative_preserves_the_literal_for_atf_parsing() -> None:
    assert list(segments("[ma|ti", in_choice=False)) == ["[ma|ti"]


@pytest.mark.parametrize(
    "text,message",
    [
        ("[[ma|ti]|ta]", "Nested sign alternatives"),
        ("[|ma]", "Empty sign alternative"),
        ("[?|]", "Empty sign alternative"),
    ],
)
def test_malformed_choices_fail_before_sign_lookup(text: str, message: str) -> None:
    repository = Mock(spec=SignRepository)
    factory = TransliterationQueryFactory(repository)

    with pytest.raises(DataError, match=message):
        factory.create(text)
    assert not repository.mock_calls


def test_unknown_compound_counts_as_one_step_during_preflight() -> None:
    repository = Mock(spec=SignRepository)
    repository.find.side_effect = NotFoundError
    factory = TransliterationQueryFactory(repository)
    compound = "|GA₂+BAD|"

    with pytest.raises(DataError, match="search steps"):
        factory.create(compound + "?" * MAX_QUERY_STEPS)
    assert not repository.mock_calls

    query = factory.create(compound + "?" * (MAX_QUERY_STEPS - 1))
    repository.find.assert_called_once_with(SignName(compound))
    short_line = compound + " MA" * (MAX_QUERY_STEPS - 2)
    assert query.match(f"{short_line} MA\n{short_line}") == [(0, 0)]

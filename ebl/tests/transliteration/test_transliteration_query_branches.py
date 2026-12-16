import pytest
from ebl.errors import DataError
from ebl.transliteration.domain.tokens import NullSignsCollectingVisitor
from ebl.transliteration.domain.transliteration_query import TransliterationQuery, Step


def _query(string: str) -> TransliterationQuery:
    return TransliterationQuery(string=string, visitor=NullSignsCollectingVisitor())


@pytest.mark.parametrize("text", [" - . ", "", "  \n "])
def test_separators_are_empty_and_never_match(text: str) -> None:
    query = _query(text)
    assert query.lines == ()
    assert query.is_empty()
    assert query.match("ABZ13") == []


def test_separate_wildcards_consume_two_positions() -> None:
    query = _query("? ?")
    assert query.lines == ((Step("any"), Step("any")),)
    assert query.match("A/B\nA B\nC") == [(1, 1)]


def test_empty_alternative_is_invalid() -> None:
    with pytest.raises(DataError):
        _query("[?|]")

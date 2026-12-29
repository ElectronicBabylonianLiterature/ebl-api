import pytest

from ebl.transliteration.domain.tokens import (
    NullSignsCollectingVisitor,
    ValueToken,
)
from ebl.transliteration.domain.transliteration_query import (
    TransliterationQuery,
    TransliterationQueryEmpty,
)
from ebl.transliteration.application.signs_visitor import SignsVisitor

MATCH_DATA = [
    ("DU U", True),
    ("KU", True),
    ("UD", True),
    ("GI₆ DIŠ\nU BA MA", True),
    ("DU BANSUR", False),
    ("ŠU", True),
    ("IGI UD", False),
    ("|U.BA|", True),
    ("|U.BA| BA", False),
    ("BA ? TA", True),
    ("BA ŠU", True),
    ("BA BU", True),
    ("BA TA", False),
    ("BA ? TA", True),
    ("MU ? TA", False),
    ("KI * TA", True),
    ("KI * DU", False),
    ("[UD|TA|NU] MA", True),
    ("[UD|BA] NU", False),
    ("[UD|TA|NU] MA\nKI", True),
    ("[UD|TA|NU] MA\nKI * BA", True),
    ("[UD|TA|NU] MA\nKI * NU", False),
]


@pytest.mark.parametrize("string,is_match", MATCH_DATA)
def test_matches(string, is_match, sign_repository, signs):
    for sign in signs:
        sign_repository.create(sign)
    visitor = SignsVisitor(sign_repository)
    query = TransliterationQuery(string=string, visitor=visitor)
    match = query.match(
        "KU NU IGI\nMI DIŠ MI UD MA\nKI DU ABZ411 BA MA TA\nX MU TA MA UD\nBA ŠU/BU",
    )
    assert bool(match) is is_match


GET_IS_SEQUENCE_EMPTY_DATA = [
    ("", True),
    ("MA TA", False),
    ("\n", True),
    ("\nAŠ", False),
]


@pytest.mark.parametrize("string, expected", GET_IS_SEQUENCE_EMPTY_DATA)
def test_is_sequence_empty(string, expected, sign_repository):
    query = TransliterationQuery(string=string, visitor=SignsVisitor(sign_repository))
    assert expected == query.is_empty()


def test_a_text_query_without_a_transliteration_collects_no_signs(sign_repository):
    query = TransliterationQuery(string="", visitor=SignsVisitor(sign_repository))

    assert query.lines == ()


def test_the_null_visitor_collects_nothing() -> None:
    visitor = NullSignsCollectingVisitor()
    ValueToken.of("ku").accept(visitor)

    assert visitor.result_string == ()

    visitor.reset()

    assert visitor.result_string == ()


def test_an_empty_query_carries_the_null_visitor() -> None:
    query = TransliterationQueryEmpty()

    assert isinstance(query.visitor, NullSignsCollectingVisitor)
    assert query.match("KU") == []
    assert query.is_empty()


def test_queries_are_hashable_regardless_of_their_visitor(sign_repository):
    text_query = TransliterationQuery(
        string="ku", visitor=SignsVisitor(sign_repository)
    )

    assert {text_query, TransliterationQueryEmpty()}


def test_equal_queries_hash_equally(sign_repository):
    query = TransliterationQuery(string="ku", visitor=SignsVisitor(sign_repository))
    same = TransliterationQuery(string="ku", visitor=SignsVisitor(sign_repository))

    assert query == same
    assert hash(query) == hash(same)


def test_queries_over_different_strings_differ(sign_repository):
    query = TransliterationQuery(string="ku", visitor=SignsVisitor(sign_repository))
    other = TransliterationQuery(string="nu", visitor=SignsVisitor(sign_repository))

    assert query != other

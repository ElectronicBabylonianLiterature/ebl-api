from unittest.mock import Mock

import falcon
import pytest
from marshmallow import ValidationError

from ebl.errors import DataError
from ebl.transliteration.application.reading_lexicon import compile_readings
from ebl.transliteration.application.signs_visitor import SignsVisitor
from ebl.transliteration.application.transliteration_query_factory import (
    TransliterationQueryFactory,
    MAX_QUERY_BYTES,
    MAX_QUERY_STEPS,
    MAX_QUERY_LINES,
)
from ebl.transliteration.domain.atf import Joiner
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_line
from ebl.transliteration.domain.sign import Sign, SignName, Value


@pytest.fixture
def compiler(sign_repository):
    for reading in ("ma", "ta", "ti", "ba", "u"):
        sign_repository.create(
            Sign(SignName(reading.upper()), values=(Value(reading, 1),))
        )
    return TransliterationQueryFactory(sign_repository, use_lexicon=True)


@pytest.mark.parametrize(
    "text",
    [
        "[ma |U.BA| ta]",
        "[ma |U.BA|]",
        "[|U.BA| ma]",
        "|GA₂#*+BAD!?|",
        *(f"ma{joiner.value}|GA₂#*+BAD!?|" for joiner in Joiner),
    ],
)
def test_compound_literals_follow_atf(compiler, sign_repository, text):
    visitor = SignsVisitor(sign_repository)
    parse_line(f"1. {text}").accept(visitor)
    query = compiler.create(text)
    assert all(step.op == "sign" for step in query.lines[0])
    assert [step.text for step in query.lines[0]] == list(visitor.result_string)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("[ma|ti]", [0, 1]),
        ("[ma|ti|ta]", [0, 1, 2]),
        ("[ma |ti| ta]", [0, 1, 2]),
        ("[ma | ti | ta]", [0, 1, 2]),
        ("[ma|ti ba]", [0]),
        ("[ma|ti ba|ta]", [0, 2]),
        ("[ma||U.BA|]", [0, 3]),
        ("[|U.BA||ma]", [0, 3]),
        ("[ma |U.BA| ta]", []),
        ("[ma|ti] ?", [0]),
        ("[ma|ti] *", [0]),
    ],
)
def test_compounds_and_choices_remain_distinct(compiler, text, expected):
    query = compiler.create(text)
    assert query.match("MA BA\nTI\nTA\nU BA") == [(i, i) for i in expected]


def test_variant_is_not_a_literal_reading(compiler, sign_repository):
    for word, subscript in (("a", 1), ("e", 2), ("kid", 1), ("mah", 1), ("ur", 1)):
        sign_repository.create(
            Sign(SignName(word.upper()), values=(Value(word, subscript),))
        )
    stream = "A E/KID MAH UR"
    for term in ("e₂", "kid", "[e₂|kid]", "[e₂/kid|kid]"):
        assert compiler.create(f"a {term} mah ur").match(stream) == [(0, 0)]
    assert compiler.create("a e₂/kid mah ur").match(stream) == []


def test_mixed_literal_skips_redundant_batch(compiler, sign_repository, monkeypatch):
    lookup = Mock(wraps=sign_repository.find_many)
    monkeypatch.setattr(sign_repository, "find_many", lookup)
    compiler.create("ma/ti ta")
    lookup.assert_not_called()
    query = compiler.create("ma/ti ta\nba")
    lookup.assert_called_once()
    assert set(query.readings) == {"ba"}


@pytest.mark.parametrize("index", ["1", 1.5, None])
def test_lexicon_does_not_coerce_unmatched_subscripts(database, sign_repository, index):
    database.signs.insert_one(
        {
            "_id": "NA",
            "lists": [],
            "values": [
                {"value": "na", "subIndex": index},
                {"value": "nu", "subIndex": 1},
            ],
        }
    )
    fast = TransliterationQueryFactory(sign_repository, use_lexicon=True)
    reference = TransliterationQueryFactory(sign_repository)
    query = fast.create("na nu")
    assert set(query.readings) == {"nu"}
    assert query.lines == reference.create("na nu").lines


@pytest.mark.parametrize("route", ["/fragments/query", "/corpus/query", "/textsearch"])
def test_duplicate_transliteration_is_rejected(client, route):
    response = client.simulate_get(
        route, query_string="transliteration=ma&transliteration=ti&paginationIndex=0"
    )
    assert response.status == falcon.HTTP_UNPROCESSABLE_ENTITY


@pytest.mark.parametrize("route", ["/fragments/query", "/corpus/query", "/textsearch"])
@pytest.mark.parametrize(
    "query",
    [
        "*" * (MAX_QUERY_STEPS + 1),
        "?\n" * (MAX_QUERY_LINES + 1),
        "a" * (MAX_QUERY_BYTES + 1),
    ],
)
def test_over_budget_transliteration_is_rejected(
    client, route: str, query: str
) -> None:
    response = client.simulate_get(
        route, params={"transliteration": query, "paginationIndex": "0"}
    )
    assert response.status == falcon.HTTP_UNPROCESSABLE_ENTITY


def test_query_budget_boundaries(compiler) -> None:
    assert len(compiler.create("?" * MAX_QUERY_STEPS).lines[0]) == MAX_QUERY_STEPS
    assert len(compiler.create("*\n" * MAX_QUERY_LINES).lines) == MAX_QUERY_LINES
    assert compiler.create("?".ljust(MAX_QUERY_BYTES)).match("A") == [(0, 0)]


@pytest.mark.parametrize(
    "text", ["ma " * (MAX_QUERY_STEPS + 1), "ma" + "?*" * MAX_QUERY_STEPS]
)
def test_unambiguous_excess_steps_rejected_before_lookup(text: str) -> None:
    repository = Mock()
    factory = TransliterationQueryFactory(repository, use_lexicon=True)
    with pytest.raises(DataError, match="search steps"):
        factory.create(text)
    assert not repository.mock_calls


def test_compiled_choices_budget(compiler) -> None:
    with pytest.raises(DataError, match="search steps"):
        compiler.create("[ma|ti] " * 26)


def test_invalid_lexicon_batch_falls_back_to_parser() -> None:
    repository = Mock()
    repository.find_many.side_effect = ValidationError("bad value")
    assert compile_readings(repository, "ma") == {}
    repository.find_many.assert_called_once()


def test_unindexed_value_does_not_override_requested_subscript() -> None:
    repository = Mock()
    repository.find_many.return_value = [
        Sign(SignName("TI"), values=(Value("ma"), Value("ti", 1)))
    ]
    assert set(compile_readings(repository, "ma ti")) == {"ti"}


def test_invalid_subscript_skips_lexicon() -> None:
    repository = Mock()
    assert compile_readings(repository, "ma\u2081") == {}
    repository.find_many.assert_not_called()


def test_empty_and_invalid_input_skip_lookup() -> None:
    repository = Mock()
    factory = TransliterationQueryFactory(repository, use_lexicon=True)
    assert factory.create_empty().is_empty()
    with pytest.raises(DataError, match="single string"):
        factory.create(Mock())
    assert not repository.mock_calls


@pytest.mark.parametrize("use_lexicon", [True, False])
@pytest.mark.parametrize(
    "text",
    [
        "-".join(["ma"] * 500),
        "-".join(["gi₆"] * (MAX_QUERY_STEPS + 1)),
        "ba\n" + "-".join(["ma"] * MAX_QUERY_STEPS),
        "[" + "-".join(["ma"] * MAX_QUERY_STEPS) + "|ti]",
    ],
)
def test_over_budget_joined_signs_do_not_query_the_repository(text, use_lexicon):
    repository = Mock()
    factory = TransliterationQueryFactory(repository, use_lexicon=use_lexicon)
    with pytest.raises(DataError, match="search steps"):
        factory.create(text)
    assert not repository.mock_calls


@pytest.mark.parametrize("use_lexicon", [True, False])
def test_exact_budget_joined_signs_still_compile(use_lexicon):
    repository = Mock()
    repository.search.return_value = Sign(SignName("MA"))
    factory = TransliterationQueryFactory(repository, use_lexicon=use_lexicon)
    query = factory.create("-".join(["ma"] * MAX_QUERY_STEPS))
    assert len(query.lines[0]) == MAX_QUERY_STEPS

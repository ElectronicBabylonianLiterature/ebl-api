from unittest.mock import Mock

import falcon
import pytest

from ebl.transliteration.application.signs_visitor import SignsVisitor
from ebl.transliteration.application.transliteration_query_factory import (
    TransliterationQueryFactory,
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

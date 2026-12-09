from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Optional
from unittest.mock import Mock

import pytest

from ebl.errors import DataError
from ebl.transliteration.domain.sign import Sign, SignName
from ebl.transliteration.application.transliteration_query_factory import (
    TransliterationQueryFactory,
)
from ebl.transliteration.domain.transliteration_query import TransliterationQuery
from ebl.transliteration.application.signs_visitor import SignsVisitor


def test_create_empty():
    assert TransliterationQueryFactory.create_empty().is_empty() is True


def test_create_query(sign_repository, signs):
    for sign in signs:
        sign_repository.create(sign)
    visitor = SignsVisitor(sign_repository)
    factory = TransliterationQueryFactory(sign_repository)
    atf = "šu\ngid₂"

    query = TransliterationQuery(string="ŠU\nBU", visitor=visitor)
    factory_query = factory.create(atf)
    assert factory_query.regexp == query.regexp


def test_create_query_invalid(sign_repository):
    factory = TransliterationQueryFactory(sign_repository)
    with pytest.raises(DataError):
        factory.create("$ (invalid query)")


def test_concurrent_sign_compilations_do_not_share_results() -> None:
    repository = Mock()
    factory = TransliterationQueryFactory(repository)
    readings = ["MUNSUB", "ma"]

    def find_sign(reading: str, sub_index: Optional[int]) -> Sign:
        return Sign(SignName(reading.upper()))

    repository.search.side_effect = find_sign
    expected = [factory.create(reading).regexp for reading in readings]
    overlap = Barrier(2)

    def concurrent_lookup(reading: str, sub_index: Optional[int]) -> Sign:
        overlap.wait(timeout=10)
        return find_sign(reading, sub_index)

    repository.search.side_effect = concurrent_lookup
    with ThreadPoolExecutor(max_workers=2) as pool:
        compiled = list(pool.map(factory.create, readings))

    assert [query.regexp for query in compiled] == expected

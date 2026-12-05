import attr

from ebl.signs.infrastructure.memoizing_sign_repository import (
    MemoizingSignRepository,
)
from ebl.transliteration.domain.sign import SignListRecord, SignName


def test_find_memoization(sign_repository, signs, when):
    sign = signs[0]

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)
    memoizing_sign_repository.create(sign)

    first = memoizing_sign_repository.find(sign.name)
    second = memoizing_sign_repository.find(sign.name)

    assert first is second


def test_find_many(sign_repository, signs):
    sign = signs[0]

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)
    memoizing_sign_repository.create(sign)

    assert memoizing_sign_repository.find_many({}) == [sign]


def test_search_memoization(sign_repository, signs):
    sign = signs[0]
    value = sign.values[0].value
    sub_index = sign.values[0].sub_index

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)
    memoizing_sign_repository.create(sign)

    first = memoizing_sign_repository.search(value, sub_index)
    second = memoizing_sign_repository.search(value, sub_index)

    assert first == sign
    assert first is second


def test_search_by_lists_name_memoization(sign_repository, signs):
    sign = signs[0]
    name = sign.lists[0].name
    number = sign.lists[0].number

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)
    memoizing_sign_repository.create(sign)

    first = memoizing_sign_repository.search_by_lists_name(name, number)
    second = memoizing_sign_repository.search_by_lists_name(name, number)

    assert [sign] == first
    assert first is second


def test_search_by_lists_name_loose_lak_number(sign_repository, signs):
    sign = attr.evolve(signs[0], lists=(SignListRecord("LAK", "093a"),))

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)
    memoizing_sign_repository.create(sign)

    first = memoizing_sign_repository.search_by_lists_name("LAK", "93")
    second = memoizing_sign_repository.search_by_lists_name("LAK", "93")

    assert [sign] == first
    assert first is second
    assert memoizing_sign_repository.search_by_lists_name("LAK", "93A") == [sign]


def test_search_include_homophones(sign_repository, signs):
    sign = signs[0]
    value = sign.values[0].value

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)
    memoizing_sign_repository.create(sign)

    first = memoizing_sign_repository.search_include_homophones(value)
    second = memoizing_sign_repository.search_include_homophones(value)

    assert [sign] == first
    assert first is second


def test_search_composite_signs(sign_repository, signs):
    sign = signs[0]
    value = sign.values[0].value
    sub_index = sign.values[0].sub_index

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)
    memoizing_sign_repository.create(sign)

    first = memoizing_sign_repository.search_composite_signs(value, sub_index)
    second = memoizing_sign_repository.search_composite_signs(value, sub_index)
    assert [sign] == first
    assert first is second


def test_search_by_id(sign_repository, signs):
    sign = signs[0]
    name = sign.name

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)
    memoizing_sign_repository.create(sign)

    first = memoizing_sign_repository.search_by_id(name)
    second = memoizing_sign_repository.search_by_id(name)
    assert [sign] == first
    assert first is second


def test_search_all(sign_repository, signs):
    sign = signs[0]
    value = sign.values[0].value
    sub_index = sign.values[0].sub_index

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)
    memoizing_sign_repository.create(sign)

    first = memoizing_sign_repository.search_all(value, sub_index)
    second = memoizing_sign_repository.search_all(value, sub_index)
    assert [sign] == first
    assert first is second


def test_search_by_lemma(sign_repository, signs):
    sign = signs[0]
    word_id = sign.logograms[0].word_id[0]

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)
    memoizing_sign_repository.create(sign)

    first = memoizing_sign_repository.search_by_lemma(word_id)
    second = memoizing_sign_repository.search_by_lemma(word_id)

    assert [sign] == first
    assert first is second


def test_find_signs_by_order_delegates_without_caching(sign_repository, signs):
    for sign in signs:
        sign_repository.create(sign)

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)

    first = memoizing_sign_repository.find_signs_by_order(
        SignName("P₂"), "neo_assyrian_onset"
    )
    second = memoizing_sign_repository.find_signs_by_order(
        SignName("P₂"), "neo_assyrian_onset"
    )

    assert first == sign_repository.find_signs_by_order(
        SignName("P₂"), "neo_assyrian_onset"
    )
    assert first == second
    assert first is not second


def test_list_all_signs_memoization(sign_repository, signs):
    for sign in signs:
        sign_repository.create(sign)

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)

    first = memoizing_sign_repository.list_all_signs()
    second = memoizing_sign_repository.list_all_signs()

    assert first == sorted(sign.name for sign in signs)
    assert first is second


def test_get_unicode_from_atf_delegates_without_caching(sign_repository, signs):
    for sign in signs:
        sign_repository.create(sign)

    memoizing_sign_repository = MemoizingSignRepository(sign_repository)

    first = memoizing_sign_repository.get_unicode_from_atf("ši")
    second = memoizing_sign_repository.get_unicode_from_atf("ši")

    assert first == sign_repository.get_unicode_from_atf("ši")
    assert first == second
    assert first is not second

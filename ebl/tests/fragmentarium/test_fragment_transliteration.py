import attr
import pytest
from freezegun import freeze_time

from ebl.dictionary.domain.word import WordId
from ebl.fragmentarium.domain.fragment import Fragment, NotLowestJoinError
from ebl.fragmentarium.domain.joins import Join, Joins
from ebl.fragmentarium.domain.line_to_vec_encoding import LineToVecEncoding
from ebl.fragmentarium.domain.transliteration_update import TransliterationUpdate
from ebl.lemmatization.domain.lemmatization import (
    Lemmatization,
    LemmatizationError,
    LemmatizationToken,
)
from ebl.tests.factories.fragment import (
    FragmentFactory,
    LemmatizedFragmentFactory,
    TransliteratedFragmentFactory,
)
from ebl.tests.factories.parallel_line import ParallelCompositionFactory
from ebl.transliteration.domain.atf import Atf
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.transliteration.domain.text import Text
from ebl.users.domain.user import User


@pytest.fixture
def transliterated_fragment() -> Fragment:
    return TransliteratedFragmentFactory.build()


@pytest.fixture
def fragment_with_token_ids(transliterated_fragment: Fragment) -> Fragment:
    return transliterated_fragment.set_token_ids()


def test_signs(transliterated_fragment: Fragment) -> None:
    assert transliterated_fragment.signs == TransliteratedFragmentFactory.signs


def test_set_text() -> None:
    fragment = FragmentFactory.build()
    text = Text((ParallelCompositionFactory.build(),))
    updated_fragment = fragment.set_text(text)

    assert updated_fragment.text == text


@freeze_time("2018-09-07 15:41:24.032")
def test_add_transliteration(user: User) -> None:
    fragment = FragmentFactory.build()
    atf = Atf("1. x x")
    text = parse_atf_lark(atf)
    transliteration = TransliterationUpdate(text)
    record = fragment.record.add_entry("", atf, user)

    updated_fragment = fragment.update_transliteration(transliteration, user)
    expected_fragment = attr.evolve(
        fragment,
        text=text.set_token_ids(),
        record=record,
        line_to_vec=((LineToVecEncoding.START, LineToVecEncoding.TEXT_LINE),),
    )

    assert updated_fragment == expected_fragment


@freeze_time("2018-09-07 15:41:24.032")
def test_update_transliteration(user: User) -> None:
    lemmatized_fragment = LemmatizedFragmentFactory.build()
    lines = lemmatized_fragment.text.atf.split("\n")
    lines[1] = "2'. [...] GI₆ mu u₄-š[u ...]"
    atf = Atf("\n".join(lines))
    text = parse_atf_lark(atf)
    transliteration = TransliterationUpdate(text, "X X\nX")
    updated_fragment = lemmatized_fragment.update_transliteration(transliteration, user)

    expected_fragment = attr.evolve(
        lemmatized_fragment,
        text=lemmatized_fragment.text.merge(text).set_token_ids(),
        signs=transliteration.signs,
        record=lemmatized_fragment.record.add_entry(
            lemmatized_fragment.text.atf, transliteration.text.atf, user
        ),
    )

    assert updated_fragment == expected_fragment


def test_add_lowest_join_transliteration(user: User) -> None:
    fragment = FragmentFactory.build(
        number=MuseumNumber.of("X.2"),
        joins=Joins([[Join(MuseumNumber.of("X.1"), is_in_fragmentarium=True)]]),
    )
    atf = Atf("1. x x")
    text = parse_atf_lark(atf)
    transliteration = TransliterationUpdate(text)

    with pytest.raises(NotLowestJoinError):
        fragment.update_lowest_join_transliteration(transliteration, user)


def test_update_lemmatization(transliterated_fragment: Fragment) -> None:
    tokens = [list(line) for line in transliterated_fragment.text.lemmatization.tokens]
    tokens[1][3] = LemmatizationToken(tokens[1][3].value, (WordId("nu I"),))
    lemmatization = Lemmatization(tokens)
    expected = attr.evolve(
        transliterated_fragment,
        text=transliterated_fragment.text.update_lemmatization(lemmatization),
    )

    assert transliterated_fragment.update_lemmatization(lemmatization) == expected


def test_update_lemmatization_incompatible() -> None:
    fragment = FragmentFactory.build()
    lemmatization = Lemmatization(((LemmatizationToken("mu", ()),),))
    with pytest.raises(LemmatizationError):
        fragment.update_lemmatization(lemmatization)


def test_updating_fragment_sets_token_ids(
    transliterated_fragment: Fragment, user: User
) -> None:
    assert {word.id_ for word in transliterated_fragment.words} == {None}

    updated_fragment = transliterated_fragment.update_transliteration(
        TransliterationUpdate(transliterated_fragment.text), user
    )
    words = updated_fragment.words

    assert [word.id_ for word in words] == [f"Word-{i + 1}" for i in range(len(words))]


def test_deleting_words_keeps_remaining_ids(
    transliterated_fragment: Fragment, user: User
) -> None:
    transliterated_fragment = transliterated_fragment.update_transliteration(
        TransliterationUpdate(transliterated_fragment.text), user
    )

    lines = transliterated_fragment.text.atf.split("\n")
    truncated_text = parse_atf_lark(Atf("\n".join(lines[2:])))
    transliteration = TransliterationUpdate(truncated_text)

    truncated_fragment = transliterated_fragment.update_transliteration(
        transliteration, user
    )
    expected_ids = [f"Word-{i}" for i in range(11, 22)]
    assert [word.id_ for word in truncated_fragment.words] == expected_ids


def test_get_word_by_id(fragment_with_token_ids: Fragment) -> None:
    assert (
        fragment_with_token_ids.get_word_by_id("Word-1")
        == fragment_with_token_ids.words[0]
    )


def test_get_non_existent_word_by_id(fragment_with_token_ids: Fragment) -> None:
    invalid_id = "foobar"
    with pytest.raises(
        ValueError, match=f"Word with id {invalid_id} not found in fragment."
    ):
        fragment_with_token_ids.get_word_by_id(invalid_id)


@pytest.fixture
def short_fragment(transliterated_fragment: Fragment, user: User) -> Fragment:
    atf = "1'. [...-ku]-nu-ši [...]\n3'. [...] GI₆ ana"
    return transliterated_fragment.update_transliteration(
        TransliterationUpdate(parse_atf_lark(Atf(atf))), user
    )


def test_set_token_ids(transliterated_fragment: Fragment) -> None:
    word_ids = [word.id_ for word in transliterated_fragment.set_token_ids().words]
    expected = [f"Word-{i + 1}" for i in range(len(word_ids))]
    assert word_ids == expected


def test_adding_words_sets_ids(short_fragment: Fragment, user: User) -> None:
    lines = short_fragment.text.atf.split("\n")
    lines.insert(1, "2'. kur")
    transliteration = TransliterationUpdate(parse_atf_lark(Atf("\n".join(lines))))
    words = short_fragment.update_transliteration(transliteration, user).words
    expected_ids = [f"Word-{i}" for i in [1, 2, 6, 3, 4, 5]]

    assert [word.id_ for word in words] == expected_ids

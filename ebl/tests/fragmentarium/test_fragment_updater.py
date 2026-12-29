from unittest.mock import ANY, Mock, patch

from ebl.common.domain.scopes import Scope
from freezegun import freeze_time
import pytest

from ebl.atf_importer.application.database_importer import DatabaseImporter
from ebl.errors import NotFoundError
from ebl.fragmentarium.application.fragment_updater import (
    EditionUpdate,
    FragmentUpdater,
)
from ebl.fragmentarium.update_fragments import State, update_fragment
from ebl.fragmentarium.domain.fragment import Genre, NotLowestJoinError
from ebl.fragmentarium.domain.joins import Join, Joins
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.fragmentarium.domain.transliteration_update import TransliterationUpdate
from ebl.tests.factories.fragment import (
    FragmentFactory,
    TransliteratedFragmentFactory,
    DateFactory,
)
from ebl.tests.fragmentarium.fragment_updater_test_helpers import (
    FROZEN_TIME,
    UpdaterContext,
)
from ebl.transliteration.domain.atf import Atf
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark
from ebl.transliteration.domain.text import Text
from ebl.transliteration.domain.transliteration_error import (
    ErrorAnnotation,
    TransliterationError,
)


def test_batch_update_preserves_edition_and_bypasses_join_restriction() -> None:
    fragment = FragmentFactory.build().set_introduction("Intro").set_notes("Notes")
    factory = Mock()
    updater = Mock(spec=FragmentUpdater)
    transliteration = TransliterationUpdate()
    factory.create.return_value = transliteration

    update_fragment(factory, updater, fragment)

    factory.create.assert_called_once_with(fragment.text.atf)
    updater.update_edition.assert_called_once_with(
        fragment.number,
        ANY,
        EditionUpdate(
            introduction="Intro", notes="Notes", transliteration=transliteration
        ),
        ignore_lowest_join=True,
    )


def test_batch_update_aligns_transliteration_errors_with_their_atf_lines() -> None:
    fragment = FragmentFactory.build(
        number=MuseumNumber.of("BM.1234"),
        text=parse_atf_lark("1. x x\n2. x"),
    )
    error = TransliterationError(
        [ErrorAnnotation("Invalid sign", 2), ErrorAnnotation("Invalid reading", 1)]
    )
    state = State()

    state.add_error(error, fragment)

    assert state.invalid_atf == 1
    assert state.errors == [
        "BM.1234\t2. x\t{'description': 'Invalid sign', 'lineNumber': 2}",
        "       \t1. x x\t{'description': 'Invalid reading', 'lineNumber': 1}",
    ]


def test_atf_import_updates_only_transliteration() -> None:
    repository = Mock()
    repository.query_by_museum_number.return_value = FragmentFactory.build(text=Text())
    with patch(
        "ebl.atf_importer.application.database_importer.create_context"
    ) as create:
        importer = DatabaseImporter(None, repository, Mock(), "Importer")
    context = create.return_value
    factory = context.get_transliteration_update_factory.return_value
    transliteration = TransliterationUpdate(parse_atf_lark("1. x"), "X")
    factory.create_from_text.return_value = transliteration

    importer.check_and_import(transliteration.text, "K.1", "test")

    factory.create_from_text.assert_called_once_with(transliteration.text)
    context.get_fragment_updater.return_value.update_edition.assert_called_once_with(
        MuseumNumber.of("K.1"),
        importer.user,
        EditionUpdate(transliteration=transliteration),
    )


@pytest.mark.parametrize(
    "number,ignore_lowest_join",
    [(MuseumNumber.of("X.1"), False), (MuseumNumber.of("X.3"), True)],
)
@freeze_time(FROZEN_TIME)
def test_update_edition(
    number,
    ignore_lowest_join,
    fragment_updater,
    updater_context: UpdaterContext,
):
    transliterated_fragment = TransliteratedFragmentFactory.build(
        number=number,
        joins=Joins([[Join(MuseumNumber.of("X.1"), is_in_fragmentarium=True)]]),
        line_to_vec=None,
    )
    number = transliterated_fragment.number
    atf = Atf("1. x x\n2. x")
    transliteration = TransliterationUpdate(parse_atf_lark(atf), "X X\nX")
    transliterated_fragment = transliterated_fragment.update_transliteration(
        transliteration, updater_context.user
    )
    injected_fragment = updater_context.inject(transliterated_fragment)
    updater_context.expect_query(number, transliterated_fragment)
    updater_context.expect_changelog(
        number, transliterated_fragment, transliterated_fragment
    )
    updater_context.expect_update_fields(["transliteration"], transliterated_fragment)

    result = fragment_updater.update_edition(
        number,
        updater_context.user,
        EditionUpdate(transliteration=transliteration),
        ignore_lowest_join=ignore_lowest_join,
    )

    assert result == (injected_fragment, False)


def test_update_update_transliteration_not_found(
    fragment_updater, user, fragment_repository, when
):
    number = "unknown.number"
    (when(fragment_repository).query_by_museum_number(number).thenRaise(NotFoundError))

    with pytest.raises(NotFoundError):
        fragment_updater.update_edition(
            number,
            user,
            EditionUpdate(
                transliteration=TransliterationUpdate(
                    parse_atf_lark("$ (the transliteration)")
                )
            ),
        )


def test_update_update_transliteration_not_lowest_join(
    fragment_updater, user, fragment_repository, when
):
    number = MuseumNumber.of("X.2")
    transliterated_fragment = TransliteratedFragmentFactory.build(
        number=number,
        joins=Joins([[Join(MuseumNumber.of("X.1"), is_in_fragmentarium=True)]]),
    )

    (
        when(fragment_repository)
        .query_by_museum_number(number)
        .thenReturn(transliterated_fragment)
    )

    with pytest.raises(NotLowestJoinError):
        fragment_updater.update_edition(
            number,
            user,
            EditionUpdate(
                transliteration=TransliterationUpdate(parse_atf_lark("1. x"), "X")
            ),
            ignore_lowest_join=False,
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("genres", (Genre(["ARCHIVAL", "Administrative"], False),)),
        ("date", DateFactory.build()),
        ("dates_in_text", [DateFactory.build()]),
    ],
)
def test_update_metadata_field(
    field,
    value,
    fragment_updater,
    updater_context: UpdaterContext,
):
    fragment = FragmentFactory.build()
    number = fragment.number
    updated_fragment = getattr(fragment, f"set_{field}")(value)
    injected_fragment = updater_context.inject(updated_fragment)
    updater_context.expect_query(number, fragment)
    updater_context.expect_changelog(number, fragment, updated_fragment)
    updater_context.expect_update_field(field, updated_fragment)

    result = getattr(fragment_updater, f"update_{field}")(
        number, value, updater_context.user
    )
    assert result == (injected_fragment, False)


def test_update_scopes(
    fragment_updater, fragment_repository, user, parallel_line_injector, when
):
    fragment = FragmentFactory.build()
    number = fragment.number
    scopes = [Scope.READ_CAIC_FRAGMENTS]
    updated_fragment = fragment.set_scopes(scopes)
    injected_fragment = updated_fragment.set_text(
        parallel_line_injector.inject_transliteration(updated_fragment.text)
    )
    when(fragment_repository).query_by_museum_number(number).thenReturn(fragment)
    when(fragment_repository).update_field(
        "authorized_scopes", updated_fragment
    ).thenReturn()
    result = fragment_updater.update_scopes(number, scopes)

    assert result == (injected_fragment, False)

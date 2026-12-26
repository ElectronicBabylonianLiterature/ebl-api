import pytest

from ebl.corpus.domain.chapter import ChapterId
from ebl.common.query.query_result import CorpusQueryResult
from ebl.errors import NotFoundError
from ebl.transliteration.domain.genre import Genre
from ebl.common.domain.stage import Stage
from ebl.transliteration.domain.text_id import TextId

MISSING_CHAPTER = ChapterId(TextId(Genre.LITERATURE, 9, 99), Stage.OLD_BABYLONIAN, "?")


def _line_dto(genre: Genre, index: int) -> dict:
    return {"textId": {"genre": genre.value}, "index": index}


def test_the_genre_limit_keeps_at_most_ten_lines_per_genre(text_repository) -> None:
    cursor = [_line_dto(Genre.LITERATURE, index) for index in range(25)]

    limited = text_repository._limit_by_genre(cursor)

    assert len(limited) == 10


def test_the_genre_limit_keeps_ten_lines_of_every_genre(text_repository) -> None:
    cursor = [_line_dto(genre, index) for genre in Genre for index in range(12)]

    limited = text_repository._limit_by_genre(cursor)

    assert len(limited) == 10 * len(Genre)
    assert {line["textId"]["genre"] for line in limited} == {
        genre.value for genre in Genre
    }


def test_the_genre_limit_stops_reading_once_the_requested_genre_is_full(
    text_repository,
) -> None:
    consumed = []

    def cursor():
        for index in range(25):
            consumed.append(index)
            yield _line_dto(Genre.LITERATURE, index)

    limited = text_repository._limit_by_genre(cursor(), Genre.LITERATURE)

    assert len(limited) == 10
    assert len(consumed) == 10


def test_the_genre_limit_returns_everything_below_the_cap(text_repository) -> None:
    cursor = [_line_dto(Genre.LITERATURE, index) for index in range(3)]

    assert text_repository._limit_by_genre(cursor) == cursor


def test_a_query_with_only_a_lemma_operator_returns_an_empty_result(
    text_repository,
) -> None:
    assert text_repository.query({"lemmaOperator": "and"}) == (
        CorpusQueryResult.create_empty()
    )


def test_an_entirely_empty_query_returns_an_empty_result(text_repository) -> None:
    assert text_repository.query({}) == CorpusQueryResult.create_empty()


def test_querying_manuscripts_with_joins_on_a_missing_chapter_is_empty(
    text_repository,
) -> None:
    assert (
        text_repository.query_manuscripts_with_joins_by_chapter(MISSING_CHAPTER) == []
    )


def test_querying_manuscripts_on_a_missing_chapter_is_not_found(
    text_repository,
) -> None:
    with pytest.raises(NotFoundError):
        text_repository.query_manuscripts_by_chapter(MISSING_CHAPTER)

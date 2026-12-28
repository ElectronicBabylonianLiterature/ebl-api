from collections import Counter
from typing import Optional
import pytest

from ebl.corpus.application.text_repository import TextRepository
from ebl.tests.corpus.mongo_text_repository_fixtures import (
    QUERY_LEMMA,
    TEXT,
)
from ebl.corpus.domain.manuscript_line import ManuscriptLine
from ebl.corpus.infrastructure.lemma_search_pipeline import (
    LEMMA_SEARCH_LIMIT_PER_GENRE,
    lemma_search_pipeline,
)
from ebl.dictionary.domain.word import WordId
from ebl.tests.factories.corpus import (
    ChapterFactory,
    ManuscriptFactory,
    TextFactory,
)
from ebl.tests.factories.corpus_lines import (
    LineFactory,
    LineVariantFactory,
    ManuscriptLineFactory,
)
from ebl.transliteration.domain.genre import Genre
from ebl.transliteration.domain.line_number import LineNumber
from ebl.transliteration.domain.normalized_akkadian import AkkadianWord
from ebl.transliteration.domain.sign_tokens import Reading
from ebl.transliteration.domain.text_line import TextLine
from ebl.transliteration.domain.tokens import ValueToken
from ebl.transliteration.domain.word_tokens import Word


def _manuscript_line_with_lemma(manuscript_id: int, lemma: str) -> ManuscriptLine:
    return ManuscriptLineFactory.build(
        manuscript_id=manuscript_id,
        line=TextLine.of_iterable(
            LineNumber(1),
            [Word.of([Reading.of_name("bu")], unique_lemma=(WordId(lemma),))],
        ),
    )


def _reconstruction_with_lemma(lemma: str) -> tuple:
    return (AkkadianWord.of((ValueToken.of("qane"),), unique_lemma=(WordId(lemma),)),)


def test_query_by_lemma_keeps_only_manuscripts_in_the_line(
    text_repository: TextRepository,
) -> None:
    manuscripts = tuple(
        ManuscriptFactory.build(id=id_, siglum_disambiguator=disambiguator)
        for id_, disambiguator in ((1, "a"), (2, "b"), (3, "c"))
    )
    chapter = ChapterFactory.build(
        text_id=TEXT.id,
        manuscripts=manuscripts,
        lines=(
            LineFactory.build(
                variants=(
                    LineVariantFactory.build(
                        manuscripts=(
                            _manuscript_line_with_lemma(1, QUERY_LEMMA),
                            ManuscriptLineFactory.build(manuscript_id=2),
                        ),
                        reconstruction=(AkkadianWord.of((ValueToken.of("buāru"),)),),
                    ),
                )
            ),
        ),
    )
    text_repository.create(TEXT)
    text_repository.create_chapter(chapter)

    [result] = text_repository.query_by_lemma(QUERY_LEMMA)

    assert [manuscript.id for manuscript in result.manuscripts] == [1]
    assert result.manuscripts[0].siglum == manuscripts[0].siglum
    assert [
        manuscript_line.manuscript_id
        for variant in result.line.variants
        for manuscript_line in variant.manuscripts
    ] == [1]


@pytest.mark.parametrize("by_genre", [False, True])
def test_query_by_lemma_returns_at_most_ten_lines(
    text_repository: TextRepository, by_genre: bool
) -> None:
    genre: Optional[Genre] = TEXT.genre if by_genre else None
    manuscript = ManuscriptFactory.build(id=1)
    chapter = ChapterFactory.build(
        text_id=TEXT.id,
        manuscripts=(manuscript,),
        lines=tuple(
            LineFactory.build(
                number=LineNumber(number),
                variants=(
                    LineVariantFactory.build(
                        manuscripts=(ManuscriptLineFactory.build(manuscript_id=1),),
                        reconstruction=_reconstruction_with_lemma(QUERY_LEMMA),
                    ),
                ),
            )
            for number in range(1, 16)
        ),
    )
    text_repository.create(TEXT)
    text_repository.create_chapter(chapter)

    result = text_repository.query_by_lemma(QUERY_LEMMA, genre)

    assert [line.line.number for line in result] == [
        LineNumber(number) for number in range(1, 11)
    ]


def test_lemma_search_pipeline_limits_in_the_database_for_a_genre() -> None:
    pipeline = lemma_search_pipeline(QUERY_LEMMA, Genre.LITERATURE)

    assert {"$limit": LEMMA_SEARCH_LIMIT_PER_GENRE} in pipeline
    assert not any("$unionWith" in stage for stage in pipeline)


def test_lemma_search_pipeline_limits_each_genre_in_the_database() -> None:
    pipeline = lemma_search_pipeline(QUERY_LEMMA)
    branches = [pipeline] + [
        stage["$unionWith"]["pipeline"] for stage in pipeline if "$unionWith" in stage
    ]

    assert [branch[0]["$match"]["textId.genre"] for branch in branches] == [
        genre.value for genre in Genre
    ]
    assert all(
        {"$limit": LEMMA_SEARCH_LIMIT_PER_GENRE} in branch for branch in branches
    )


def test_query_by_lemma_returns_ten_lines_per_genre(
    text_repository: TextRepository,
) -> None:
    texts = [TextFactory.build(genre=genre) for genre in Genre]
    for text in texts:
        text_repository.create(text)
        text_repository.create_chapter(
            ChapterFactory.build(
                text_id=text.id,
                manuscripts=(ManuscriptFactory.build(id=1),),
                lines=tuple(
                    LineFactory.build(
                        number=LineNumber(number),
                        variants=(
                            LineVariantFactory.build(
                                manuscripts=(
                                    ManuscriptLineFactory.build(manuscript_id=1),
                                ),
                                reconstruction=_reconstruction_with_lemma(QUERY_LEMMA),
                            ),
                        ),
                    )
                    for number in range(1, 13)
                ),
            )
        )

    result = text_repository.query_by_lemma(QUERY_LEMMA)

    assert Counter(line.text_id.genre for line in result) == dict.fromkeys(
        Genre, LEMMA_SEARCH_LIMIT_PER_GENRE
    )

from typing import Any, List, Optional

import pytest
from pymongo.database import Database

from ebl.common.query.query_result import LemmaQueryType
from ebl.corpus.infrastructure.corpus_search_aggregations import CorpusPatternMatcher
from ebl.corpus.infrastructure.lemma_search_pipeline import lemma_search_pipeline
from ebl.corpus.infrastructure.mongo_text_repository import MongoTextRepository
from ebl.corpus.infrastructure.mongo_text_repository_modify import (
    CHAPTER_COLLATED_LEMMA_INDEX_NAMES,
)
from ebl.corpus.infrastructure.queries import (
    CORPUS_QUERY_COLLATION,
    MANUSCRIPT_LINE_LEMMA_PATH,
    RECONSTRUCTION_LEMMA_PATH,
)
from ebl.tests.corpus.mongo_text_repository_fixtures import (
    CHAPTER_WITH_MANUSCRIPT_LEMMA,
    CHAPTER_WITH_QUERY_LEMMA,
    CHAPTERS_COLLECTION,
    QUERY_LEMMA,
)
from ebl.transliteration.domain.genre import Genre

LEMMA_PATHS = [RECONSTRUCTION_LEMMA_PATH, MANUSCRIPT_LINE_LEMMA_PATH]


def _stages(value: Any, name: str) -> List[dict]:
    if isinstance(value, dict):
        own = [value] if value.get("stage") == name else []
        return own + [stage for item in value.values() for stage in _stages(item, name)]
    if isinstance(value, list):
        return [stage for item in value for stage in _stages(item, name)]
    return []


def _explain(
    database: Database, pipeline: List[dict], collation: Optional[dict] = None
) -> dict:
    command = {"aggregate": CHAPTERS_COLLECTION, "pipeline": pipeline, "cursor": {}}
    if collation is not None:
        command["collation"] = collation
    return database.command("explain", command, verbosity="queryPlanner")


@pytest.fixture
def indexed_chapters(
    database: Database, text_repository: MongoTextRepository
) -> Database:
    text_repository.create_indexes()
    text_repository.create_chapter(CHAPTER_WITH_QUERY_LEMMA)
    text_repository.create_chapter(CHAPTER_WITH_MANUSCRIPT_LEMMA)
    database[CHAPTERS_COLLECTION].insert_many(
        [
            {
                "textId": {"genre": "L", "category": 99, "index": index},
                "stage": "Old Babylonian",
                "name": str(index),
                "lines": [
                    {
                        "variants": [
                            {
                                "reconstruction": [{"uniqueLemma": ["unrelated I"]}],
                                "manuscripts": [
                                    {
                                        "line": {
                                            "content": [
                                                {"uniqueLemma": ["unrelated I"]}
                                            ]
                                        }
                                    }
                                ],
                            }
                        ]
                    }
                ],
            }
            for index in range(300)
        ]
    )
    return database


def test_create_indexes_creates_chapter_lemma_indexes(
    database: Database, text_repository: MongoTextRepository
) -> None:
    text_repository.create_indexes()
    text_repository.create_indexes()
    indexes = database[CHAPTERS_COLLECTION].index_information().values()

    for path in LEMMA_PATHS:
        assert any(
            index["key"] == [(path, 1)] and "collation" not in index
            for index in indexes
        )
        collated = database[CHAPTERS_COLLECTION].index_information()[
            CHAPTER_COLLATED_LEMMA_INDEX_NAMES[path]
        ]
        assert collated["key"] == [(path, 1)]
        for option, value in CORPUS_QUERY_COLLATION.document.items():
            assert collated["collation"][option] == value


@pytest.mark.parametrize("genre", [None, Genre.LITERATURE])
def test_lemma_search_uses_the_lemma_indexes(
    indexed_chapters: Database, genre: Optional[Genre]
) -> None:
    plan = _explain(indexed_chapters, lemma_search_pipeline(QUERY_LEMMA, genre))

    assert not _stages(plan, "COLLSCAN")
    assert {stage["indexName"] for stage in _stages(plan, "IXSCAN")} >= {
        f"{path}_1" for path in LEMMA_PATHS
    }


@pytest.mark.parametrize(
    "operator",
    [
        LemmaQueryType.AND,
        LemmaQueryType.OR,
        LemmaQueryType.LINE,
        LemmaQueryType.PHRASE,
    ],
)
def test_corpus_lemma_query_uses_the_collated_lemma_indexes(
    indexed_chapters: Database, operator: LemmaQueryType
) -> None:
    pipeline = CorpusPatternMatcher(
        {"lemmas": [QUERY_LEMMA, "unrelated I"], "lemmaOperator": operator}
    ).build_pipeline()

    plan = _explain(indexed_chapters, pipeline, CORPUS_QUERY_COLLATION.document)

    assert not _stages(plan, "COLLSCAN")
    assert {stage["indexName"] for stage in _stages(plan, "IXSCAN")} == set(
        CHAPTER_COLLATED_LEMMA_INDEX_NAMES.values()
    )

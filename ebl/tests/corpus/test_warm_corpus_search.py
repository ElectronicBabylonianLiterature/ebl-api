from unittest.mock import patch

import falcon
import pytest
from falcon import testing
from pymongo.database import Database

from ebl.corpus.infrastructure.corpus_position_index import (
    _COLLATION,
    build_corpus_index,
)
from ebl.corpus.infrastructure.corpus_search_aggregations import CorpusPatternMatcher
from ebl.corpus.infrastructure.mongo_text_repository import MongoTextRepository
from ebl.tests.corpus.corpus_query_route_fixtures import (
    CHAPTER_WITH_SIGNS,
    query_response_of,
)
from ebl.transliteration.infrastructure.collections import CHAPTERS_COLLECTION


@pytest.fixture
def database(
    transactional_database: Database, monkeypatch: pytest.MonkeyPatch
) -> Database:
    monkeypatch.setenv("EBL_SEARCH_SNAPSHOTS", "1")
    monkeypatch.setattr("ebl.common.query.search_snapshot.MAJORITY_WAIT_SECONDS", 5)
    return transactional_database


@pytest.mark.usefixtures("registered_sign_repository")
def test_warm_corpus_page_matches_consecutive_manuscript_lines(
    client: testing.TestClient, text_repository: MongoTextRepository
) -> None:
    text_repository.create_chapter(CHAPTER_WITH_SIGNS)
    snapshot = text_repository._positions
    try:
        snapshot._warm()
        assert snapshot.current() is not None
        with patch.object(
            CorpusPatternMatcher, "build_pipeline", side_effect=AssertionError
        ) as fallback:
            response = client.simulate_get(
                "/corpus/query", params={"transliteration": "ma šu\nba", "limit": "1"}
            )
            fallback.assert_not_called()
        assert isinstance(response, testing.Result)
        assert response.status == falcon.HTTP_OK
        assert response.json == {
            **query_response_of(CHAPTER_WITH_SIGNS, [2, 3], [1, 0]),
            "totalChapters": 1,
            "isMatchCountTotalExact": True,
            "hasNextPage": False,
        }
    finally:
        snapshot._discard()


def test_corpus_patch_keeps_only_exact_ids_under_numeric_collation(
    database: Database,
) -> None:
    chapters = database[CHAPTERS_COLLECTION]
    chapters.insert_many(
        [
            {
                "_id": key,
                "name": key,
                "textId": {"genre": "L", "category": 1, "index": 1},
                "stage": "Old Babylonian",
            }
            for key in ("tablet2", "tablet02")
        ]
    )
    assert chapters.count_documents({"_id": "tablet2"}, collation=_COLLATION) == 2
    index = build_corpus_index(chapters, keys=["tablet2"])
    assert index.keys == ["tablet2"]

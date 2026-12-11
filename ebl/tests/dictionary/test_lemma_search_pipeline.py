from typing import Any, cast

from pymongo.database import Database

from ebl.dictionary.infrastructure import lemma_search_pipeline as lemma_search_module
from ebl.dictionary.infrastructure.word_repository import MongoWordRepository


def test_create_substring_expression_structure() -> None:
    expression = lemma_search_module._create_substring_expression("ab", "$lemma")

    assert expression["$eq"][1] == "ab"
    assert expression["$eq"][0]["$substrCP"][2] == 2


def test_create_lemma_search_pipeline_structure() -> None:
    pipeline = lemma_search_module.create_lemma_search_pipeline("ab")

    assert pipeline[0]["$match"]["$or"][0]["$expr"] == (
        lemma_search_module._create_substring_expression("ab", "$lemma")
    )
    assert pipeline[1]["$addFields"]["lemmaLength"]["$sum"]["$map"]["input"] == "$lemma"
    assert pipeline[-1]["$project"] == {"lemmaLength": 0, "legacyOnly": 0}


def test_query_by_lemma_prefix_uses_collation(database: Database) -> None:
    class DummyCollection:
        def __init__(self) -> None:
            self.pipeline: Any = None
            self.collation: Any = None

        def aggregate(self, pipeline: Any, collation: Any = None) -> list[dict]:
            self.pipeline = pipeline
            self.collation = collation
            return [{"_id": "word"}]

    repository = MongoWordRepository(database)
    dummy_collection = DummyCollection()
    repository_any = cast(Any, repository)
    repository_any._collection = dummy_collection

    result = repository.query_by_lemma_prefix("ab")

    assert result == [{"_id": "word"}]
    expected_pipeline = lemma_search_module.create_lemma_search_pipeline("ab")
    assert dummy_collection.pipeline == expected_pipeline
    assert dummy_collection.collation == {
        "locale": "en",
        "strength": 1,
        "normalization": True,
    }

from typing import cast
from unittest.mock import Mock

import falcon
import pytest
from falcon import testing
from pymongo.database import Database

from ebl.dictionary.application.dictionary_service import Dictionary
from ebl.dictionary.application.word_repository import WordRepository


def test_batch_preserves_exact_ids_and_omits_missing(
    guest_client: testing.TestClient, word_repository: WordRepository
) -> None:
    word_id = word_repository.create({"_id": "A, B I"})
    response = guest_client.simulate_post(
        "/words/batch", json={"ids": [word_id, word_id, "missing I"]}
    )
    assert response.status == falcon.HTTP_OK
    matches = cast(testing.Result, response).json
    assert matches == [{"_id": word_id}]


@pytest.mark.parametrize("ids", [["x"] * 201, [""], [123], ["x" * 1025]])
def test_batch_rejects_invalid_ids(
    client: testing.TestClient, ids: list[str | int]
) -> None:
    assert (
        client.simulate_post("/words/batch", json={"ids": ids}).status
        == falcon.HTTP_BAD_REQUEST
    )


def test_find_many_reads_ids_past_first_chunk(
    dictionary: Dictionary,
    database: Database,
    word_repository: WordRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = [f"name {index}" for index in range(201)]
    database.words.insert_many([{"_id": word_id} for word_id in ids])
    query_by_ids = Mock(wraps=word_repository.query_by_ids)
    monkeypatch.setattr(word_repository, "query_by_ids", query_by_ids)
    found = dictionary.find_many([*ids, ids[0], "missing"])
    assert len(found) == len(ids)
    assert {word["_id"] for word in found} == set(ids)
    assert [call.args[0] for call in query_by_ids.call_args_list] == [
        ids[:200],
        [ids[200], "missing"],
    ]

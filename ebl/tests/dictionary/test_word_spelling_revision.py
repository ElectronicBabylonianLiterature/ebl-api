from typing import cast
from urllib.parse import quote

import falcon
import pytest
from falcon import testing
from pymongo.database import Database

from ebl.dictionary.application.dictionary_service import Dictionary
from ebl.dictionary.application.word_repository import WordRepository
from ebl.errors import ConflictError
from ebl.users.domain.user import User


@pytest.fixture
def database(dictionary_transaction_database: Database) -> Database:
    return dictionary_transaction_database


@pytest.mark.parametrize(
    "change",
    [
        {"lemma": ["Corrected"]},
        {"legacyLemma": "Older"},
        {"guideWord": "New guide"},
        {"homonym": "II"},
        {"forms": [{"lemma": ["Variant"], "attested": True, "notes": []}]},
    ],
)
def test_ordinary_spelling_edit_invalidates_open_forms(
    dictionary: Dictionary, user: User, database: Database, change: dict
) -> None:
    word_id = dictionary.create_proper_noun("Name", ["PN"])
    initial = dictionary.find(word_id)
    saved = dictionary.update({**initial, **change}, user)
    assert saved["spellingRevision"] == 1
    assert dictionary.find(word_id) == saved
    with pytest.raises(ConflictError):
        dictionary.update({**initial, "meaning": "stale edit"}, user)
    assert dictionary.find(word_id) == saved
    assert database.changelog.count_documents({"resource_id": word_id}) == 1


def test_return_word_supports_consecutive_saves(
    client: testing.TestClient, word_repository: WordRepository
) -> None:
    word_id = word_repository.create_proper_noun("Name", ["PN"])
    original = word_repository.query_by_id(word_id)
    url = f"/words/{quote(word_id)}"
    first = client.simulate_post(
        url, params={"returnWord": "true"}, json={**original, "lemma": ["Sîn"]}
    )
    assert first.status == falcon.HTTP_OK
    saved = cast(dict, cast(testing.Result, first).json)
    assert saved == word_repository.query_by_id(word_id)
    assert saved["spellingRevision"] == 1

    stale = client.simulate_post(url, json={**original, "lemma": ["Stale"]})
    assert stale.status == falcon.HTTP_CONFLICT
    assert word_repository.query_by_id(word_id) == saved

    second = client.simulate_post(
        url, params={"returnWord": "true"}, json={**saved, "lemma": ["Sîn-nāṣir"]}
    )
    assert second.status == falcon.HTTP_OK
    second_word = cast(dict, cast(testing.Result, second).json)
    assert second_word["spellingRevision"] == 2

    metadata = client.simulate_post(url, json={**second_word, "meaning": "Updated"})
    assert metadata.status == falcon.HTTP_NO_CONTENT
    assert word_repository.query_by_id(word_id)["spellingRevision"] == 2


def test_invalid_return_word_parameter_does_not_save(
    client: testing.TestClient, word_repository: WordRepository
) -> None:
    word_id = word_repository.create_proper_noun("Name", ["PN"])
    original = word_repository.query_by_id(word_id)
    result = client.simulate_post(
        f"/words/{quote(word_id)}",
        params={"returnWord": "invalid"},
        json={**original, "lemma": ["Other"]},
    )
    assert result.status == falcon.HTTP_BAD_REQUEST
    assert word_repository.query_by_id(word_id) == original

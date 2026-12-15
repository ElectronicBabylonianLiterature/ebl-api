from typing import Any, Callable
from unittest.mock import Mock

import pytest
from pymongo import MongoClient
from pymongo.client_session import ClientSession
from pymongo.collection import Collection
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError
from pymongo.results import UpdateResult

from ebl.dictionary.application.dictionary_service import Dictionary
from ebl.dictionary.application.word_repository import WordRepository
from ebl.dictionary.domain.word import WordId
from ebl.dictionary.infrastructure import mongo_word_writer
from ebl.errors import ConflictError, DataError, DuplicateError
from ebl.users.domain.user import User


@pytest.fixture
def database(dictionary_transaction_database: Database) -> Database:
    return dictionary_transaction_database


def test_rejects_blank_names(dictionary: Dictionary, user: User) -> None:
    with pytest.raises(DataError, match="must not be blank"):
        dictionary.create_proper_noun(" ", ["PN"])

    word_id = dictionary.create_proper_noun("Name", ["PN"])
    with pytest.raises(DataError, match="must not be blank"):
        dictionary.correct_proper_noun(word_id, "Name", " ", user)
    assert dictionary.find(word_id)["lemma"] == ["Name"]


def test_standalone_keeps_existing_writes_and_refuses_correction(
    dictionary: Dictionary, user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mongo_word_writer, "supports_transactions", lambda _: False)
    word_id = dictionary.create_proper_noun("Name", ["PN"])
    original = dictionary.find(word_id)
    dictionary.update({**original, "meaning": "Saved on standalone"}, user)
    with pytest.raises(DataError, match="requires transactional storage"):
        dictionary.correct_proper_noun(word_id, "Name", "Corrected", user)
    assert dictionary.find(word_id) == {**original, "meaning": "Saved on standalone"}


def test_locked_edit_checks_the_snapshot_again(
    dictionary: Dictionary,
    word_repository: WordRepository,
    user: User,
    database: Database,
) -> None:
    word_id = dictionary.create_proper_noun("Name", ["PN"])
    original = dictionary.find(word_id)
    dictionary.update({**original, "meaning": "Edited"}, user)

    with pytest.raises(ConflictError, match="Reload"):
        word_repository.save_word(
            original,
            {**original, "lemma": ["Corrected"]},
            user.profile,
            correction=True,
        )
    assert dictionary.find(word_id) == {**original, "meaning": "Edited"}
    assert database.changelog.count_documents({"resource_id": word_id}) == 1


def test_first_write_uses_a_lock_created_by_another_writer(
    dictionary: Dictionary, database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    locks = database.dictionaryWriteLocks
    update_one = type(locks).update_one

    def create_first(collection: Collection, *args: Any, **kwargs: Any) -> UpdateResult:
        if collection.name == locks.name and kwargs.get("upsert"):
            collection.insert_one({"_id": "spelling", "revision": 0})
            raise DuplicateKeyError("Another writer inserted the lock")
        return update_one(collection, *args, **kwargs)

    monkeypatch.setattr(type(locks), "update_one", create_first)
    word_id = dictionary.create_proper_noun("Name", ["PN"])
    assert dictionary.find(word_id)["lemma"] == ["Name"]
    assert locks.find_one({"_id": "spelling", "revision": 1}) is not None


def test_repeated_writes_only_initialize_once(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    probe = Mock(return_value=True)
    monkeypatch.setattr(mongo_word_writer, "supports_transactions", probe)
    writer = mongo_word_writer.MongoWordWriter(database, "words")
    update = Mock(wraps=writer._locks.update_one)
    monkeypatch.setattr(writer._locks, "update_one", update)
    for name in ("First", "Second"):
        writer.create_proper_noun({"_id": name, "lemma": [name], "homonym": "I"})
    probe.assert_called_once_with(database.client)
    assert [call.kwargs.get("upsert", False) for call in update.call_args_list] == [
        True,
        False,
        False,
    ]
    assert database.dictionaryWriteLocks.find_one({"revision": 2}) is not None


def test_write_stops_when_its_lock_disappears(
    dictionary: Dictionary, database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_in_transaction = mongo_word_writer.run_in_transaction

    def run_after_lock_removal(
        client: MongoClient, operation: Callable[[ClientSession], WordId]
    ) -> WordId:
        database.dictionaryWriteLocks.delete_one({"_id": "spelling"})
        return run_in_transaction(client, operation)

    monkeypatch.setattr(mongo_word_writer, "run_in_transaction", run_after_lock_removal)
    with pytest.raises(ConflictError, match="lock unavailable"):
        dictionary.create_proper_noun("Name", ["PN"])
    assert database.words.count_documents({}) == 0
    monkeypatch.setattr(mongo_word_writer, "run_in_transaction", run_in_transaction)
    word_id = dictionary.create_proper_noun("Name", ["PN"])
    assert dictionary.find(word_id)["lemma"] == ["Name"]


def test_ordinary_edit_cannot_introduce_duplicate_spelling(
    dictionary: Dictionary, user: User, database: Database
) -> None:
    word_id = dictionary.create_proper_noun("Name", ["PN"])
    dictionary.create_proper_noun("Taken", ["PN"])
    original = dictionary.find(word_id)

    with pytest.raises(DuplicateError):
        dictionary.update({**original, "lemma": ["Taken"]}, user)

    assert dictionary.find(word_id) == original
    assert database.changelog.count_documents({"resource_id": word_id}) == 0


def test_ordinary_edit_checks_corrected_multiword_spelling(
    dictionary: Dictionary, user: User, database: Database
) -> None:
    corrected_id = dictionary.create_proper_noun("Before correction", ["PN"])
    dictionary.correct_proper_noun(corrected_id, "Before correction", "A B C", user)
    edited_id = dictionary.create_proper_noun("Before edit", ["PN"])
    original = dictionary.find(edited_id)

    with pytest.raises(DuplicateError):
        dictionary.update({**original, "lemma": ["A B", "C"]}, user)

    assert dictionary.find(edited_id) == original
    assert database.changelog.count_documents({"resource_id": edited_id}) == 0

    distinct = ["A B", "D"]
    dictionary.update({**original, "lemma": distinct}, user)
    assert dictionary.find(edited_id)["lemma"] == distinct

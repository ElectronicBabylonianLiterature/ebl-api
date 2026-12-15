from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import cast
from urllib.parse import quote

import attr
import falcon
import pytest
from falcon import testing
from falcon_auth import NoneAuthBackend
from pymongo.database import Database

import ebl.app
from ebl.changelog import Changelog
from ebl.context import Context
from ebl.dictionary.application.dictionary_service import Dictionary
from ebl.dictionary.application.word_repository import WordRepository
from ebl.errors import DuplicateError
from ebl.mongo_collection import MongoCollection, Session
from ebl.users.domain.user import User
from ebl.users.infrastructure.auth0 import Auth0User


@pytest.fixture
def database(dictionary_transaction_database: Database) -> Database:
    return dictionary_transaction_database


@pytest.fixture
def editor_client(context: Context) -> testing.TestClient:
    user = Auth0User(
        {"scope": "write:words"},
        lambda: {"name": "Editor", "https://ebabylon.org/eblName": "Editor"},
    )
    api = ebl.app.create_app(
        attr.evolve(context, auth_backend=NoneAuthBackend(lambda: user))
    )
    return testing.TestClient(api)


def test_correction_keeps_identity_and_metadata(
    editor_client: testing.TestClient,
    word_repository: WordRepository,
    database: Database,
) -> None:
    word_id = word_repository.create_proper_noun("Sin-naṣir", ["PN"])
    response = editor_client.simulate_post(
        "/words/correct-proper-noun",
        json={"id": word_id, "expectedLemma": "Sin-naṣir", "lemma": "Si\u0302n-nāṣir"},
    )
    assert response.status == falcon.HTTP_OK
    corrected = cast(testing.Result, response).json
    assert isinstance(corrected, dict)
    assert corrected["_id"] == word_id
    assert corrected["lemma"] == ["Sîn-nāṣir"]
    assert corrected["legacyLemma"] == "Sin-naṣir"
    assert corrected["namedEntityTags"] == ["PN"]
    assert word_repository.query_by_id(word_id)["guideWord"] == "Sîn-nāṣir"
    duplicate = editor_client.simulate_post("/words/batch", json={"ids": [word_id]})
    assert cast(testing.Result, duplicate).json == [corrected]
    stale = editor_client.simulate_post(
        "/words/correct-proper-noun",
        json={"id": word_id, "expectedLemma": "Sin-naṣir", "lemma": "Other"},
    )
    assert stale.status == falcon.HTTP_CONFLICT
    assert word_repository.query_by_id(word_id) == corrected
    no_op = editor_client.simulate_post(
        "/words/correct-proper-noun",
        json={
            "id": word_id,
            "expectedLemma": "Sîn-nāṣir",
            "lemma": "Sîn-nāṣir",
        },
    )
    assert cast(testing.Result, no_op).json == corrected
    assert database.changelog.count_documents({"resource_id": word_id}) == 1


def test_correction_requires_permission(
    guest_client: testing.TestClient, word_repository: WordRepository
) -> None:
    word_id = word_repository.create_proper_noun("Name", ["PN"])
    response = guest_client.simulate_post(
        "/words/correct-proper-noun",
        json={"id": word_id, "expectedLemma": "Name", "lemma": "Corrected"},
    )
    assert response.status == falcon.HTTP_FORBIDDEN
    assert word_repository.query_by_id(word_id)["lemma"] == ["Name"]


def test_correction_rejects_duplicate(
    editor_client: testing.TestClient, word_repository: WordRepository
) -> None:
    word_id = word_repository.create_proper_noun("Name", ["PN"])
    word_repository.create_proper_noun("Corrected", ["PN"])
    response = editor_client.simulate_post(
        "/words/correct-proper-noun",
        json={"id": word_id, "expectedLemma": "Name", "lemma": "Corrected"},
    )
    assert response.status == falcon.HTTP_CONFLICT
    assert word_repository.query_by_id(word_id)["lemma"] == ["Name"]


def test_correction_rejects_non_personal_name(
    editor_client: testing.TestClient, word_repository: WordRepository
) -> None:
    word_id = word_repository.create_proper_noun("Marduk", ["DN"])
    response = editor_client.simulate_post(
        "/words/correct-proper-noun",
        json={"id": word_id, "expectedLemma": "Marduk", "lemma": "Other"},
    )
    assert response.status == falcon.HTTP_UNPROCESSABLE_ENTITY
    assert word_repository.query_by_id(word_id)["lemma"] == ["Marduk"]


@pytest.mark.parametrize(
    "spelling_case",
    [
        (["renamed"], "Old", "Old"),
        (["A", "B"], "Legacy", "A B"),
        (["A B", "C"], "Legacy", "A B C"),
        (["A", "B C"], "Legacy", "A B C"),
        (["A", "", "B C"], "Legacy", "A  B C"),
        (["$A B", "C"], "Legacy", "$A B C"),
        (["e\u0301\u0323m"], "Legacy", "ẹ́m"),
    ],
)
def test_correction_checks_legacy_and_full_spelling(
    dictionary: Dictionary,
    word_repository: WordRepository,
    user: User,
    spelling_case: tuple[list[str], str, str],
) -> None:
    lemma, legacy_lemma, requested = spelling_case
    word_id = word_repository.create_proper_noun("Name", ["PN"])
    word_repository.create(
        {"_id": "Other I", "lemma": lemma, "legacyLemma": legacy_lemma, "homonym": "I"}
    )
    with pytest.raises(DuplicateError):
        dictionary.correct_proper_noun(word_id, "Name", requested, user)
    assert dictionary.find(word_id)["lemma"] == ["Name"]


def test_concurrent_corrections_allow_only_one_spelling(
    dictionary: Dictionary,
    word_repository: WordRepository,
    user: User,
    database: Database,
) -> None:
    entries = [
        (word_repository.create_proper_noun(name, ["PN"]), name)
        for name in ("First", "Second")
    ]
    ready = Barrier(len(entries), timeout=10)

    def correct(entry: tuple[str, str]) -> bool:
        word_id, name = entry
        ready.wait()
        try:
            dictionary.correct_proper_noun(word_id, name, "Shared", user)
        except DuplicateError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(correct, entries))

    assert results.count(True) == 1
    for index, (word_id, name) in enumerate(entries):
        saved = results[index]
        assert dictionary.find(word_id)["lemma"] == ["Shared" if saved else name]
        assert database.changelog.count_documents({"resource_id": word_id}) == int(
            saved
        )


def test_save_rejects_an_old_dictionary_form_and_accepts_a_reloaded_form(
    editor_client: testing.TestClient,
    word_repository: WordRepository,
    database: Database,
) -> None:
    word_id = word_repository.create_proper_noun("Name", ["PN"])
    original = word_repository.query_by_id(word_id)
    response = editor_client.simulate_post(
        "/words/correct-proper-noun",
        json={"id": word_id, "expectedLemma": "Name", "lemma": "Corrected"},
    )
    assert response.status == falcon.HTTP_OK
    corrected = cast(testing.Result, response).json
    assert isinstance(corrected, dict)
    url = f"/words/{quote(word_id)}"
    stale = editor_client.simulate_post(url, json={**original, "meaning": "stale"})
    assert stale.status == falcon.HTTP_CONFLICT
    assert word_repository.query_by_id(word_id) == corrected
    assert database.changelog.count_documents({"resource_id": word_id}) == 1

    fresh = editor_client.simulate_post(
        url, json={**corrected, "meaning": "updated", "lemma": ["Edited"]}
    )
    assert fresh.status == falcon.HTTP_NO_CONTENT
    stored = word_repository.query_by_id(word_id)
    assert stored["meaning"] == "updated"
    assert stored["lemma"] == ["Edited"]
    assert stored["spellingRevision"] == corrected["spellingRevision"] + 1
    second_save = editor_client.simulate_post(
        url, json={**stored, "meaning": "updated again"}
    )
    assert second_save.status == falcon.HTTP_NO_CONTENT


@pytest.mark.parametrize("failure", ["profile", "changelog", "word"])
def test_failed_correction_leaves_spelling_and_audit_unchanged(
    dictionary: Dictionary,
    word_repository: WordRepository,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    word_id = word_repository.create_proper_noun("Name", ["PN"])
    original = dictionary.find(word_id)
    insert = Changelog.insert

    def fail() -> None:
        raise RuntimeError(failure)

    def fail_after_audit(self: Changelog, entry: dict, session: Session = None) -> None:
        insert(self, entry, session)
        assert session is not None and session.in_transaction
        fail()

    def fail_word_write(*args: object, **kwargs: object) -> None:
        fail()

    user = Auth0User(
        {"scope": "write:words"},
        fail if failure == "profile" else lambda: {"name": "Editor"},
    )
    if failure == "changelog":
        monkeypatch.setattr(Changelog, "insert", fail_after_audit)
    if failure == "word":
        monkeypatch.setattr(MongoCollection, "update_one_by_id", fail_word_write)

    with pytest.raises(RuntimeError, match=failure):
        dictionary.correct_proper_noun(word_id, "Name", "Corrected", user)
    assert dictionary.find(word_id) == original
    assert database.changelog.count_documents({"resource_id": word_id}) == 0

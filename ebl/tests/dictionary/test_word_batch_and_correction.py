import attr
import falcon
import pytest
from falcon import testing
from falcon_auth import NoneAuthBackend

import ebl.app
from ebl.users.infrastructure.auth0 import Auth0User


@pytest.fixture
def editor_client(context):
    user = Auth0User(
        {"scope": "write:words"},
        lambda: {"name": "Editor", "https://ebabylon.org/eblName": "Editor"},
    )
    api = ebl.app.create_app(
        attr.evolve(context, auth_backend=NoneAuthBackend(lambda: user))
    )
    return testing.TestClient(api)


def test_batch_preserves_exact_ids_and_omits_missing(client, word_repository):
    word_id = word_repository.create_proper_noun("A, B", ["PN"])
    response = client.simulate_post(
        "/words/batch", json={"ids": [word_id, word_id, "missing I"]}
    )
    assert response.status == falcon.HTTP_OK
    assert [word["_id"] for word in response.json] == [word_id]


@pytest.mark.parametrize("ids", [["x"] * 201, [""], [123]])
def test_batch_rejects_invalid_ids(client, ids):
    assert (
        client.simulate_post("/words/batch", json={"ids": ids}).status
        == falcon.HTTP_BAD_REQUEST
    )


def test_correction_keeps_identity_and_metadata(editor_client, word_repository):
    word_id = word_repository.create_proper_noun("Sin-naṣir", ["PN"])
    response = editor_client.simulate_post(
        "/words/correct-proper-noun",
        json={"id": word_id, "expectedLemma": "Sin-naṣir", "lemma": "Si\u0302n-nāṣir"},
    )
    assert response.status == falcon.HTTP_OK
    assert response.json["_id"] == word_id
    assert response.json["lemma"] == ["Sîn-nāṣir"]
    assert response.json["legacyLemma"] == "Sin-naṣir"
    assert response.json["namedEntityTags"] == ["PN"]
    assert word_repository.query_by_id(word_id)["guideWord"] == "Sîn-nāṣir"
    duplicate = editor_client.simulate_post(
        "/words/batch", json={"ids": [word_id]}
    )
    assert duplicate.json[0]["lemma"] == ["Sîn-nāṣir"]
    stale = editor_client.simulate_post(
        "/words/correct-proper-noun",
        json={"id": word_id, "expectedLemma": "Sin-naṣir", "lemma": "Other"},
    )
    assert stale.status == falcon.HTTP_CONFLICT


def test_correction_requires_permission(client, word_repository):
    word_id = word_repository.create_proper_noun("Name", ["PN"])
    response = client.simulate_post(
        "/words/correct-proper-noun",
        json={"id": word_id, "expectedLemma": "Name", "lemma": "Corrected"},
    )
    assert response.status == falcon.HTTP_FORBIDDEN


def test_correction_rejects_duplicate(editor_client, word_repository):
    word_id = word_repository.create_proper_noun("Name", ["PN"])
    word_repository.create_proper_noun("Corrected", ["PN"])
    response = editor_client.simulate_post(
        "/words/correct-proper-noun",
        json={"id": word_id, "expectedLemma": "Name", "lemma": "Corrected"},
    )
    assert response.status == falcon.HTTP_CONFLICT
    assert word_repository.query_by_id(word_id)["lemma"] == ["Name"]


def test_correction_rejects_non_personal_name(editor_client, word_repository):
    word_id = word_repository.create_proper_noun("Marduk", ["DN"])
    response = editor_client.simulate_post(
        "/words/correct-proper-noun",
        json={"id": word_id, "expectedLemma": "Marduk", "lemma": "Other"},
    )
    assert response.status == falcon.HTTP_UNPROCESSABLE_ENTITY
    assert word_repository.query_by_id(word_id)["lemma"] == ["Marduk"]

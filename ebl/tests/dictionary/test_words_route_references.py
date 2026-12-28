import json

import falcon
import pytest

from ebl.tests.factories.bibliography import BibliographyEntryFactory


@pytest.fixture
def saved_word(dictionary, word):
    word = {**word}
    dictionary.create(word)
    return word


def _word_reference(id_: str) -> dict:
    return {
        "id": id_,
        "type": "DISCUSSION",
        "pages": "42",
        "notes": "",
        "linesCited": [],
    }


def test_update_word_references(client, saved_word, bibliography_repository):
    entry = BibliographyEntryFactory.build()
    bibliography_repository.create(entry)
    updated_word = {**saved_word, "references": [_word_reference(entry["id"])]}

    post_result = client.simulate_post(
        f"/words/{saved_word['_id']}", body=json.dumps(updated_word)
    )
    get_result = client.simulate_get(f"/words/{saved_word['_id']}")

    assert post_result.status == falcon.HTTP_NO_CONTENT
    assert get_result.json["references"] == [
        {**_word_reference(entry["id"]), "document": entry}
    ]


def test_update_word_unknown_reference(client, saved_word):
    updated_word = {**saved_word, "references": [_word_reference("NOT-THERE")]}

    post_result = client.simulate_post(
        f"/words/{saved_word['_id']}", body=json.dumps(updated_word)
    )

    assert post_result.status == falcon.HTTP_UNPROCESSABLE_ENTITY


def test_update_word_unknown_reference_type(
    client, saved_word, bibliography_repository
):
    entry = BibliographyEntryFactory.build()
    bibliography_repository.create(entry)
    reference = {**_word_reference(entry["id"]), "type": "NOT_A_TYPE"}

    post_result = client.simulate_post(
        f"/words/{saved_word['_id']}",
        body=json.dumps({**saved_word, "references": [reference]}),
    )

    assert post_result.status == falcon.HTTP_BAD_REQUEST

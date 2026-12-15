from ebl.dictionary.application.dictionary_service import Dictionary

COLLECTION = "words"


def _reference(id_: str) -> dict:
    return {
        "id": id_,
        "type": "DISCUSSION",
        "pages": "1",
        "notes": "",
        "linesCited": [],
    }


def test_update_without_bibliography_strips_documents(
    word_repository, word, user, database
) -> None:
    dictionary = Dictionary(word_repository)
    word_id = dictionary.create(word)
    reference = {**_reference("ANY-ID"), "document": {"id": "ANY-ID"}}

    dictionary.update({**word, "references": [reference]}, user)

    stored = database[COLLECTION].find_one({"_id": word_id})
    assert stored["references"] == [_reference("ANY-ID")]


def test_update_with_no_references(dictionary, word, user, database) -> None:
    word_id = dictionary.create(word)

    dictionary.update({**word, "references": []}, user)

    assert database[COLLECTION].find_one({"_id": word_id})["references"] == []

import pytest

from ebl.dictionary.application.dictionary_service import Dictionary
from ebl.tests.factories.bibliography import BibliographyEntryFactory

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


def test_update_stores_reference_groups(word_repository, word, user, database) -> None:
    dictionary = Dictionary(word_repository)
    word_id = dictionary.create(word)
    reference = {**_reference("ANY-ID"), "group": "Etymology"}

    dictionary.update({**word, "references": [reference]}, user)

    stored = database[COLLECTION].find_one({"_id": word_id})
    assert stored["references"] == [reference]


def test_update_with_no_references(dictionary, word, user, database) -> None:
    word_id = dictionary.create(word)

    dictionary.update({**word, "references": []}, user)

    assert database[COLLECTION].find_one({"_id": word_id})["references"] == []


def _store_entry(bibliography_repository) -> dict:
    entry = BibliographyEntryFactory.build()
    bibliography_repository.create(entry)
    return entry


def _count_lookups(bibliography_repository, monkeypatch) -> list[int]:
    calls: list[int] = []
    query_by_ids = bibliography_repository.query_by_ids

    def counted(ids: list[str]) -> list[dict]:
        calls.append(len(ids))
        return query_by_ids(ids)

    monkeypatch.setattr(bibliography_repository, "query_by_ids", counted)
    return calls


def test_find_many_hydrates_with_one_lookup(
    dictionary, word, bibliography_repository, monkeypatch
) -> None:
    entry = _store_entry(bibliography_repository)
    ids = [
        dictionary.create(
            {**word, "_id": f"word {n}", "references": [_reference(entry["id"])]}
        )
        for n in range(3)
    ]
    calls = _count_lookups(bibliography_repository, monkeypatch)

    words = dictionary.find_many(ids)

    assert [word["references"][0]["document"] for word in words] == [entry] * 3
    assert calls == [1]


def test_unchanged_correction_is_hydrated(
    dictionary, word, user, bibliography_repository
) -> None:
    entry = _store_entry(bibliography_repository)
    word_id = dictionary.create(
        {
            **word,
            "lemma": ["Name"],
            "pos": ["PN"],
            "references": [_reference(entry["id"])],
        }
    )

    corrected = dictionary.correct_proper_noun(word_id, "Name", "Name", user)

    assert corrected["references"] == [{**_reference(entry["id"]), "document": entry}]


def test_update_reads_bibliography_before_saving(
    dictionary, word, user, bibliography_repository, monkeypatch
) -> None:
    entry = _store_entry(bibliography_repository)
    word_id = dictionary.create({**word, "references": [_reference(entry["id"])]})

    def failing(ids: list[str]) -> list[dict]:
        raise RuntimeError("bibliography unavailable")

    monkeypatch.setattr(bibliography_repository, "query_by_ids", failing)

    with pytest.raises(RuntimeError):
        dictionary.update({**word, "meaning": "changed"}, user)

    monkeypatch.undo()
    assert dictionary.find(word_id)["meaning"] == word["meaning"]


def test_update_without_references_returns_stored_documents(
    dictionary, word, user, bibliography_repository
) -> None:
    entry = _store_entry(bibliography_repository)
    dictionary.create({**word, "references": [_reference(entry["id"])]})
    update = {key: value for key, value in word.items() if key != "references"}

    updated = dictionary.update({**update, "meaning": "changed"}, user)

    assert updated["references"] == [{**_reference(entry["id"]), "document": entry}]

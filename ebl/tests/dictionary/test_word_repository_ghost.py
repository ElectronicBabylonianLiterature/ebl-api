from ebl.dictionary.infrastructure.word_repository import MongoWordRepository


def _ghost_test_words(word: dict) -> list:
    real = {**word, "_id": "abcd I", "lemma": ["abcd"], "forms": []}
    ghost = {**word, "_id": "abce I", "lemma": ["abce"], "isGhostWord": True}
    ghost_form = {
        **word,
        "_id": "xyz I",
        "lemma": ["xyz"],
        "forms": [
            {"lemma": ["abcf"], "notes": [], "attested": True, "isGhostWord": True}
        ],
    }
    return [real, ghost, ghost_form]


def test_lemma_prefix_leaves_out_ghost_words_and_forms(database, word) -> None:
    repository = MongoWordRepository(database)
    for entry in _ghost_test_words(word):
        repository.create(entry)

    result = repository.query_by_lemma_prefix("abc")

    assert [entry["_id"] for entry in result] == ["abcd I"]


def test_list_all_words_leaves_out_ghost_words(database, word) -> None:
    repository = MongoWordRepository(database)
    for entry in _ghost_test_words(word):
        repository.create(entry)

    assert sorted(repository.list_all_words()) == ["abcd I", "xyz I"]

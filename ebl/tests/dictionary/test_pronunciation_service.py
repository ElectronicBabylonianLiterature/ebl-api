import pytest

from ebl.dictionary.application.dictionary_service import Dictionary
from ebl.dictionary.application.pronunciation_service import PronunciationService
from ebl.dictionary.domain.pronunciation import (
    PRONUNCIATION_ENGINE,
    pronunciation_key,
)
from ebl.errors import NotFoundError
from ebl.tests.dictionary.pronunciation_helpers import LEMMA, store_audio

IPA = "ra.ˈbuː"
OTHER_IPA = "ˈʃar.ru"


@pytest.fixture
def saved_word(word_repository, word):
    word_repository.create({**word})
    return word


@pytest.fixture
def service(word_repository, pronunciation_repository):
    return PronunciationService(word_repository, pronunciation_repository)


@pytest.fixture
def dictionary_with_audio(word_repository, pronunciation_repository):
    return Dictionary(word_repository, pronunciation_repository)


def stored_files(database):
    return list(database["pronunciations.files"].find({}, {"_id": False}))


def read(file) -> bytes:
    try:
        return file.read()
    finally:
        file.close()


def test_find_stored_audio(service, saved_word, pronunciation_repository):
    expected = store_audio(pronunciation_repository, saved_word["_id"], IPA)

    audio = service.find(saved_word["_id"])

    assert audio.content_type == "audio/mpeg"
    assert audio.length == len(expected)
    assert read(audio) == expected


def test_stored_metadata(saved_word, pronunciation_repository, database):
    store_audio(pronunciation_repository, saved_word["_id"], IPA)

    [file] = stored_files(database)
    assert file["metadata"] == {
        "wordId": saved_word["_id"],
        "lemma": list(LEMMA),
        "key": pronunciation_key(PRONUNCIATION_ENGINE, IPA),
        "ipa": IPA,
        "engine": PRONUNCIATION_ENGINE,
    }
    assert file["contentType"] == "audio/mpeg"
    assert file["filename"] == f"{saved_word['_id']}.mp3"


def test_no_audio(service, saved_word):
    with pytest.raises(NotFoundError):
        service.find(saved_word["_id"])


def test_audio_of_another_engine_is_a_fallback(
    service, saved_word, pronunciation_repository
):
    expected = store_audio(pronunciation_repository, saved_word["_id"], IPA, "old")

    assert read(service.find(saved_word["_id"])) == expected


def test_configured_engine_is_preferred(service, saved_word, pronunciation_repository):
    expected = store_audio(pronunciation_repository, saved_word["_id"], IPA)
    store_audio(pronunciation_repository, saved_word["_id"], OTHER_IPA, "newer other")

    assert read(service.find(saved_word["_id"])) == expected


def test_audio_of_another_lemma_is_not_served(
    service, saved_word, pronunciation_repository
):
    store_audio(pronunciation_repository, saved_word["_id"], IPA, lemma=["old"])

    with pytest.raises(NotFoundError):
        service.find(saved_word["_id"])


def test_engine_can_be_chosen(saved_word, word_repository, pronunciation_repository):
    expected = store_audio(pronunciation_repository, saved_word["_id"], IPA, "other")
    service = PronunciationService(word_repository, pronunciation_repository, "other")

    assert read(service.find(saved_word["_id"])) == expected


def test_words_are_stored_separately(
    service, saved_word, word_repository, word, pronunciation_repository
):
    other_word_id = "other word I"
    word_repository.create({**word, "_id": other_word_id})
    expected = store_audio(pronunciation_repository, saved_word["_id"], IPA)
    other = store_audio(pronunciation_repository, other_word_id, OTHER_IPA)

    assert read(service.find(saved_word["_id"])) == expected
    assert read(service.find(other_word_id)) == other


def test_replace_deletes_older_audio_of_the_engine(
    service, saved_word, pronunciation_repository, database
):
    store_audio(pronunciation_repository, saved_word["_id"], IPA)
    expected = store_audio(pronunciation_repository, saved_word["_id"], OTHER_IPA)

    assert read(service.find(saved_word["_id"])) == expected
    [file] = stored_files(database)
    assert file["metadata"]["ipa"] == OTHER_IPA


def test_replace_keeps_other_engines_and_lemmas(
    saved_word, pronunciation_repository, database
):
    store_audio(pronunciation_repository, saved_word["_id"], IPA, "old engine")
    store_audio(pronunciation_repository, saved_word["_id"], IPA, lemma=["new"])
    store_audio(pronunciation_repository, saved_word["_id"], OTHER_IPA)

    assert len(stored_files(database)) == 3


def test_late_upload_of_old_lemma_keeps_current_audio(
    service, saved_word, pronunciation_repository
):
    expected = store_audio(pronunciation_repository, saved_word["_id"], IPA)
    store_audio(pronunciation_repository, saved_word["_id"], OTHER_IPA, lemma=["old"])

    assert read(service.find(saved_word["_id"])) == expected


def test_lemma_change_deletes_audio(
    service, saved_word, pronunciation_repository, dictionary_with_audio, user
):
    store_audio(pronunciation_repository, saved_word["_id"], IPA)

    dictionary_with_audio.update({**saved_word, "lemma": ["šarru"]}, user)

    assert (
        pronunciation_repository.find(saved_word["_id"], LEMMA, PRONUNCIATION_ENGINE)
        is None
    )
    with pytest.raises(NotFoundError):
        service.find(saved_word["_id"])


def test_other_update_keeps_audio(
    service, saved_word, pronunciation_repository, dictionary_with_audio, user
):
    expected = store_audio(pronunciation_repository, saved_word["_id"], IPA)

    dictionary_with_audio.update({**saved_word, "meaning": "new meaning"}, user)

    assert read(service.find(saved_word["_id"])) == expected


def test_unknown_word(service, pronunciation_repository):
    store_audio(pronunciation_repository, "unknown word I", IPA)

    with pytest.raises(NotFoundError):
        service.find("unknown word I")


def test_lemma_change_keeps_audio_of_the_new_lemma(
    service, saved_word, pronunciation_repository, dictionary_with_audio, user
):
    store_audio(pronunciation_repository, saved_word["_id"], IPA)
    expected = store_audio(
        pronunciation_repository, saved_word["_id"], OTHER_IPA, lemma=["šarru"]
    )

    dictionary_with_audio.update({**saved_word, "lemma": ["šarru"]}, user)

    assert read(service.find(saved_word["_id"])) == expected


def test_delete_other_lemmas_only_deletes_the_word(
    saved_word, word_repository, word, pronunciation_repository, database
):
    other_word_id = "other word I"
    word_repository.create({**word, "_id": other_word_id})
    store_audio(pronunciation_repository, saved_word["_id"], IPA)
    store_audio(pronunciation_repository, other_word_id, IPA)

    pronunciation_repository.delete_other_lemmas(saved_word["_id"], ["new"])

    assert [file["metadata"]["wordId"] for file in stored_files(database)] == [
        other_word_id
    ]
    assert database["pronunciations.chunks"].count_documents({}) == 1


def test_create_indexes(pronunciation_repository, database):
    pronunciation_repository.create_indexes()

    keys = [
        list(index["key"].keys())
        for index in database["pronunciations.files"].list_indexes()
    ]
    assert ["metadata.wordId", "metadata.engine"] in keys

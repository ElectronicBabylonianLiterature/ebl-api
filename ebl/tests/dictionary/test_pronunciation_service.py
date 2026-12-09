import pytest

from ebl.dictionary.application.dictionary_service import Dictionary
from ebl.dictionary.application.pronunciation_renderer import (
    PronunciationRendererUnavailableError,
)
from ebl.dictionary.application.pronunciation_service import PronunciationService
from ebl.dictionary.domain.pronunciation import pronunciation_key
from ebl.errors import DataError, NotFoundError
from ebl.tests.fixtures.context_fixtures import FakePronunciationRenderer

IPA = "ra.ˈbuːː"
NORMALISED_IPA = "ra.ˈbuː"
AUDIO = f"fake:{NORMALISED_IPA}".encode()
OTHER_IPA = "ˈʃar.ru"
OTHER_AUDIO = f"fake:{OTHER_IPA}".encode()


@pytest.fixture
def saved_word(word_repository, word):
    word_repository.create({**word})
    return word


@pytest.fixture
def service(word_repository, pronunciation_repository, pronunciation_renderer):
    return PronunciationService(
        word_repository, pronunciation_repository, pronunciation_renderer
    )


def stored_files(database):
    return list(database["pronunciations.files"].find({}, {"_id": False}))


def read(file) -> bytes:
    try:
        return file.read()
    finally:
        file.close()


def test_cache_miss_renders_and_stores(
    service, saved_word, pronunciation_renderer, database
):
    audio = service.find(saved_word["_id"], IPA)

    assert audio.content_type == "audio/mpeg"
    assert audio.length == len(AUDIO)
    assert read(audio) == AUDIO
    assert pronunciation_renderer.rendered == [NORMALISED_IPA]
    [file] = stored_files(database)
    assert file["metadata"] == {
        "wordId": saved_word["_id"],
        "key": pronunciation_key("fake", NORMALISED_IPA),
        "ipa": IPA,
        "engine": "fake",
    }
    assert file["contentType"] == "audio/mpeg"


def test_cache_hit_does_not_render(
    service, saved_word, pronunciation_renderer, database
):
    service.find(saved_word["_id"], IPA)
    audio = service.find(saved_word["_id"], IPA)

    assert read(audio) == AUDIO
    assert audio.content_type == "audio/mpeg"
    assert audio.length == len(AUDIO)
    assert pronunciation_renderer.rendered == [NORMALISED_IPA]
    assert len(stored_files(database)) == 1


def test_different_ipa_does_not_render(
    service, saved_word, pronunciation_renderer, database
):
    service.find(saved_word["_id"], IPA)

    for ipa in [OTHER_IPA, "ˈa", OTHER_IPA]:
        assert read(service.find(saved_word["_id"], ipa)) == AUDIO

    assert pronunciation_renderer.rendered == [NORMALISED_IPA]
    [file] = stored_files(database)
    assert file["metadata"]["ipa"] == IPA


def test_cache_hit_when_renderer_is_unavailable(
    service, saved_word, pronunciation_renderer
):
    service.find(saved_word["_id"], IPA)
    pronunciation_renderer.available = False

    assert read(service.find(saved_word["_id"], IPA)) == AUDIO


def test_words_are_cached_separately(
    service, saved_word, word_repository, word, pronunciation_renderer, database
):
    other_word_id = "other word I"
    word_repository.create({**word, "_id": other_word_id})

    service.find(saved_word["_id"], IPA)
    audio = service.find(other_word_id, OTHER_IPA)

    assert read(audio) == OTHER_AUDIO
    assert pronunciation_renderer.rendered == [NORMALISED_IPA, OTHER_IPA]
    assert sorted(
        (file["metadata"]["wordId"], file["metadata"]["ipa"])
        for file in stored_files(database)
    ) == [(other_word_id, OTHER_IPA), (saved_word["_id"], IPA)]


def test_engine_change_renders_again_and_replaces_older(
    saved_word, word_repository, pronunciation_repository, database
):
    old_renderer = FakePronunciationRenderer("old")
    new_renderer = FakePronunciationRenderer("new")
    PronunciationService(word_repository, pronunciation_repository, old_renderer).find(
        saved_word["_id"], IPA
    )

    audio = PronunciationService(
        word_repository, pronunciation_repository, new_renderer
    ).find(saved_word["_id"], OTHER_IPA)

    assert read(audio) == f"new:{OTHER_IPA}".encode()
    assert new_renderer.rendered == [OTHER_IPA]
    [file] = stored_files(database)
    assert file["metadata"]["engine"] == "new"
    assert file["metadata"]["ipa"] == OTHER_IPA


def test_lemma_change_renders_again(
    service,
    saved_word,
    word_repository,
    pronunciation_repository,
    changelog,
    user,
    pronunciation_renderer,
    database,
):
    dictionary = Dictionary(word_repository, changelog, pronunciation_repository)
    service.find(saved_word["_id"], IPA)

    dictionary.update({**saved_word, "lemma": ["šarru"]}, user)

    assert stored_files(database) == []
    assert read(service.find(saved_word["_id"], OTHER_IPA)) == OTHER_AUDIO
    assert pronunciation_renderer.rendered == [NORMALISED_IPA, OTHER_IPA]


def test_other_update_keeps_pronunciation(
    service,
    saved_word,
    word_repository,
    pronunciation_repository,
    changelog,
    user,
    pronunciation_renderer,
    database,
):
    dictionary = Dictionary(word_repository, changelog, pronunciation_repository)
    service.find(saved_word["_id"], IPA)

    dictionary.update({**saved_word, "meaning": "new meaning"}, user)

    assert read(service.find(saved_word["_id"], OTHER_IPA)) == AUDIO
    assert pronunciation_renderer.rendered == [NORMALISED_IPA]
    assert len(stored_files(database)) == 1


def test_unknown_word(service, pronunciation_renderer, database):
    with pytest.raises(NotFoundError):
        service.find("unknown word I", IPA)

    assert pronunciation_renderer.rendered == []
    assert stored_files(database) == []


@pytest.mark.parametrize("ipa", [None, "", "pa]]"])
def test_invalid_ipa(service, saved_word, pronunciation_renderer, ipa):
    with pytest.raises(DataError):
        service.find(saved_word["_id"], ipa)

    assert pronunciation_renderer.rendered == []


def test_invalid_ipa_on_cache_hit(service, saved_word):
    service.find(saved_word["_id"], IPA)

    with pytest.raises(DataError):
        service.find(saved_word["_id"], "PA")


def test_renderer_unavailable(service, saved_word, pronunciation_renderer, database):
    pronunciation_renderer.available = False

    with pytest.raises(PronunciationRendererUnavailableError):
        service.find(saved_word["_id"], IPA)

    assert stored_files(database) == []


def test_delete_only_deletes_the_word(
    service, saved_word, word_repository, word, pronunciation_repository, database
):
    other_word_id = "other word I"
    word_repository.create({**word, "_id": other_word_id})
    service.find(saved_word["_id"], IPA)
    service.find(other_word_id, IPA)

    pronunciation_repository.delete(saved_word["_id"])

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

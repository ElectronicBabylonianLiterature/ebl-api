import json
from urllib.parse import quote

import falcon
import pytest

from ebl.dictionary.domain.pronunciation import (
    PRONUNCIATION_ENGINE,
    pronunciation_key,
)
from ebl.tests.dictionary.pronunciation_helpers import store_audio

IPA = "pa.ˈʃaː.ru"


@pytest.fixture
def saved_word(word_repository, word):
    word_repository.create({**word})
    return word


@pytest.fixture
def audio(saved_word, pronunciation_repository):
    return store_audio(pronunciation_repository, saved_word["_id"], IPA)


def url(word_id: str) -> str:
    return f"/words/{quote(word_id)}/pronunciation"


@pytest.mark.parametrize("params", [{}, {"ipa": IPA}, {"ipa": "anything"}])
def test_get_pronunciation(client, saved_word, audio, params):
    result = client.simulate_get(url(saved_word["_id"]), params=params)

    assert result.status == falcon.HTTP_OK
    assert result.content == audio
    assert result.headers["Content-Type"] == "audio/mpeg"
    assert result.headers["Content-Length"] == str(len(audio))
    assert result.headers["Cache-Control"] == "public, no-cache"
    assert result.headers["ETag"] == f'"{pronunciation_key(PRONUNCIATION_ENGINE, IPA)}"'


def test_unchanged_pronunciation_is_not_sent_again(client, saved_word, audio):
    etag = client.simulate_get(url(saved_word["_id"])).headers["ETag"]

    result = client.simulate_get(
        url(saved_word["_id"]), headers={"If-None-Match": etag}
    )

    assert result.status == falcon.HTTP_NOT_MODIFIED
    assert result.content == b""
    assert result.headers["ETag"] == etag


def test_get_pronunciation_as_guest(guest_client, saved_word, audio):
    result = guest_client.simulate_get(url(saved_word["_id"]))

    assert result.status == falcon.HTTP_OK
    assert result.content == audio


def test_pronunciation_not_rendered(client, saved_word):
    result = client.simulate_get(url(saved_word["_id"]))

    assert result.status == falcon.HTTP_NOT_FOUND


def test_pronunciation_is_gone_after_lemma_change(client, saved_word, audio):
    post_result = client.simulate_post(
        f"/words/{quote(saved_word['_id'])}",
        body=json.dumps({**saved_word, "lemma": ["šarru"]}),
    )
    result = client.simulate_get(url(saved_word["_id"]))

    assert post_result.status == falcon.HTTP_NO_CONTENT
    assert result.status == falcon.HTTP_NOT_FOUND


def test_pronunciation_word_not_found(client):
    result = client.simulate_get(url("not found I"))

    assert result.status == falcon.HTTP_NOT_FOUND

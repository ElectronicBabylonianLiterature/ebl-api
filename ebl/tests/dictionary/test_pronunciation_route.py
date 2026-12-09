import json
from urllib.parse import quote

import falcon
import pytest

IPA = "pa.ˈʃaː.ru"
AUDIO = f"fake:{IPA}".encode()
OTHER_IPA = "ˈʃar.ru"
OTHER_AUDIO = f"fake:{OTHER_IPA}".encode()


@pytest.fixture
def saved_word(word_repository, word):
    word_repository.create({**word})
    return word


def url(word_id: str) -> str:
    return f"/words/{quote(word_id)}/pronunciation"


@pytest.mark.parametrize("requests", [1, 2])
def test_get_pronunciation(client, saved_word, requests):
    *_, result = [
        client.simulate_get(url(saved_word["_id"]), params={"ipa": IPA})
        for _ in range(requests)
    ]

    assert result.status == falcon.HTTP_OK
    assert result.content == AUDIO
    assert result.headers["Content-Type"] == "audio/mpeg"
    assert result.headers["Content-Length"] == str(len(AUDIO))
    assert result.headers["Cache-Control"] == "public, max-age=31536000, immutable"


def test_get_pronunciation_as_guest(guest_client, saved_word):
    result = guest_client.simulate_get(url(saved_word["_id"]), params={"ipa": IPA})

    assert result.status == falcon.HTTP_OK
    assert result.content == AUDIO


def test_pronunciation_with_different_ipa_is_served_from_cache(
    client, saved_word, pronunciation_renderer
):
    client.simulate_get(url(saved_word["_id"]), params={"ipa": IPA})
    result = client.simulate_get(url(saved_word["_id"]), params={"ipa": OTHER_IPA})

    assert result.status == falcon.HTTP_OK
    assert result.content == AUDIO
    assert pronunciation_renderer.rendered == [IPA]


def test_pronunciation_is_rendered_again_after_lemma_change(
    client, saved_word, pronunciation_renderer
):
    client.simulate_get(url(saved_word["_id"]), params={"ipa": IPA})
    post_result = client.simulate_post(
        f"/words/{quote(saved_word['_id'])}",
        body=json.dumps({**saved_word, "lemma": ["šarru"]}),
    )
    result = client.simulate_get(url(saved_word["_id"]), params={"ipa": OTHER_IPA})

    assert post_result.status == falcon.HTTP_NO_CONTENT
    assert result.status == falcon.HTTP_OK
    assert result.content == OTHER_AUDIO
    assert pronunciation_renderer.rendered == [IPA, OTHER_IPA]


def test_pronunciation_word_not_found(client):
    result = client.simulate_get(url("not found I"), params={"ipa": IPA})

    assert result.status == falcon.HTTP_NOT_FOUND


@pytest.mark.parametrize(
    "params",
    [{}, {"ipa": ""}, {"ipa": "a" * 201}, {"ipa": "pa]]"}, {"ipa": "-pa"}],
)
def test_pronunciation_invalid_ipa(client, saved_word, params):
    result = client.simulate_get(url(saved_word["_id"]), params=params)

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY


def test_pronunciation_renderer_unavailable(client, saved_word, pronunciation_renderer):
    pronunciation_renderer.available = False

    result = client.simulate_get(url(saved_word["_id"]), params={"ipa": IPA})

    assert result.status == falcon.HTTP_SERVICE_UNAVAILABLE

import os
from xml.etree import ElementTree

import pytest
import requests

from ebl.dictionary.application.pronunciation_renderer import (
    PronunciationRendererUnavailableError,
)
from ebl.dictionary.domain.pronunciation import normalise_ipa
from ebl.dictionary.infrastructure import azure_pronunciation_renderer
from ebl.dictionary.infrastructure.azure_pronunciation_renderer import (
    AzurePronunciationRenderer,
    create_ssml,
    ipa_to_text,
)

IPA = "pa.ˈʃaː.ru"
SYNTHESIS = "{http://www.w3.org/2001/10/synthesis}"


class FakeResponse:
    def __init__(self, status_code: int, content: bytes):
        self.status_code = status_code
        self.content = content


@pytest.fixture
def posts(monkeypatch):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse(200, b"mp3")

    monkeypatch.setattr(azure_pronunciation_renderer.requests, "post", post)
    return calls


def test_engine():
    assert (
        AzurePronunciationRenderer("key").engine
        == "azure de-DE-FlorianMultilingualNeural -15% 16k32k"
    )


def test_create_ssml():
    assert create_ssml(IPA, "paʃaːru") == (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis"'
        ' xml:lang="de-DE"><voice name="de-DE-FlorianMultilingualNeural">'
        '<prosody rate="-15%"><phoneme alphabet="ipa" ph="pa.ˈʃaː.ru">paʃaːru'
        "</phoneme></prosody></voice></speak>"
    )


def test_create_ssml_escapes():
    ssml = create_ssml("a\"'<>&b", "<x>&'\"")
    phoneme = ElementTree.fromstring(ssml).find(
        f"{SYNTHESIS}voice/{SYNTHESIS}prosody/{SYNTHESIS}phoneme"
    )

    assert phoneme is not None
    assert phoneme.get("ph") == "a\"'<>&b"
    assert phoneme.text == "<x>&'\""


def test_ipa_to_text():
    assert ipa_to_text("ˈip.rus a.ˈwiː.lum") == "iprus awiːlum"


def test_render(posts):
    assert AzurePronunciationRenderer("secret", "westeurope").render(IPA) == b"mp3"

    [(url, kwargs)] = posts
    assert url == "https://westeurope.tts.speech.microsoft.com/cognitiveservices/v1"
    assert kwargs["headers"] == {
        "Ocp-Apim-Subscription-Key": "secret",
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": "audio-16khz-32kbitrate-mono-mp3",
        "User-Agent": "ebl-api",
    }
    assert kwargs["data"] == create_ssml(IPA, "paʃaːru").encode("utf-8")
    assert kwargs["timeout"] == 20


def test_default_region(posts):
    AzurePronunciationRenderer("secret").render(IPA)

    assert posts[0][0] == (
        "https://germanywestcentral.tts.speech.microsoft.com/cognitiveservices/v1"
    )


@pytest.mark.parametrize("key", [None, ""])
def test_unavailable_without_key(posts, key):
    with pytest.raises(PronunciationRendererUnavailableError):
        AzurePronunciationRenderer(key).render(IPA)

    assert posts == []


@pytest.mark.parametrize("region", ["", "evil.example.com/x", "West Europe"])
def test_invalid_region(region):
    with pytest.raises(ValueError):
        AzurePronunciationRenderer("secret", region)


@pytest.mark.parametrize(
    "response", [FakeResponse(401, b"secret details"), FakeResponse(200, b"")]
)
def test_unavailable_on_error_response(monkeypatch, response):
    monkeypatch.setattr(
        azure_pronunciation_renderer.requests, "post", lambda *_, **__: response
    )

    with pytest.raises(PronunciationRendererUnavailableError) as error:
        AzurePronunciationRenderer("secret").render(IPA)

    assert "secret" not in str(error.value)


@pytest.mark.parametrize("exception", [requests.Timeout(), requests.ConnectionError()])
def test_unavailable_on_request_error(monkeypatch, exception):
    def post(*_args, **_kwargs):
        raise exception

    monkeypatch.setattr(azure_pronunciation_renderer.requests, "post", post)

    with pytest.raises(PronunciationRendererUnavailableError):
        AzurePronunciationRenderer("secret").render(IPA)


@pytest.mark.skipif(
    not os.environ.get("AZURE_SPEECH_KEY"), reason="AZURE_SPEECH_KEY is not set."
)
def test_render_with_azure():
    renderer = AzurePronunciationRenderer(
        os.environ["AZURE_SPEECH_KEY"],
        os.environ.get("AZURE_SPEECH_REGION") or "germanywestcentral",
    )

    audio = renderer.render(normalise_ipa(IPA))

    # MPEG audio frame sync
    assert audio[0] == 0xFF
    assert audio[1] & 0xE0 == 0xE0

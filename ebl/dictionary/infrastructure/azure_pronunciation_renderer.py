import logging
import re
from typing import Optional
from xml.sax.saxutils import escape

import requests

from ebl.dictionary.application.pronunciation_renderer import (
    PronunciationRenderer,
    PronunciationRendererUnavailableError,
)

DEFAULT_REGION = "germanywestcentral"
VOICE = "de-DE-FlorianMultilingualNeural"
RATE = "-15%"
OUTPUT_FORMAT = "audio-16khz-32kbitrate-mono-mp3"
ENGINE = f"azure {VOICE} {RATE} 16k32k"
TIMEOUT_SECONDS = 20.0

_REGION = re.compile(r"^[a-z0-9]+$")
_ATTRIBUTE_ENTITIES = {'"': "&quot;", "'": "&apos;"}


def create_ssml(ipa: str, text: str) -> str:
    return (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis"'
        ' xml:lang="de-DE">'
        f'<voice name="{VOICE}">'
        f'<prosody rate="{RATE}">'
        f'<phoneme alphabet="ipa" ph="{escape(ipa, _ATTRIBUTE_ENTITIES)}">'
        f"{escape(text)}"
        "</phoneme></prosody></voice></speak>"
    )


def ipa_to_text(ipa: str) -> str:
    # Only spoken if Azure cannot use the phonemes.
    return ipa.replace(".", "").replace("ˈ", "")


class AzurePronunciationRenderer(PronunciationRenderer):
    """Renders IPA with the Azure Speech text to speech REST API."""

    def __init__(
        self,
        key: Optional[str],
        region: str = DEFAULT_REGION,
        timeout: float = TIMEOUT_SECONDS,
    ):
        if not _REGION.match(region):
            raise ValueError(f"Invalid Azure Speech region {region!r}.")
        self._key = key
        self._url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
        self._timeout = timeout

    @property
    def engine(self) -> str:
        return ENGINE

    def render(self, ipa: str) -> bytes:
        if not self._key:
            raise PronunciationRendererUnavailableError(
                "Azure Speech is not configured."
            )
        try:
            response = requests.post(
                self._url,
                data=create_ssml(ipa, ipa_to_text(ipa)).encode("utf-8"),
                headers={
                    "Ocp-Apim-Subscription-Key": self._key,
                    "Content-Type": "application/ssml+xml",
                    "X-Microsoft-OutputFormat": OUTPUT_FORMAT,
                    "User-Agent": "ebl-api",
                },
                timeout=self._timeout,
            )
        except requests.RequestException as error:
            logging.error("Azure Speech request failed: %s", type(error).__name__)
            raise PronunciationRendererUnavailableError(
                "Azure Speech request failed."
            ) from error
        if response.status_code != 200:
            logging.error("Azure Speech responded with %s.", response.status_code)
            raise PronunciationRendererUnavailableError(
                f"Azure Speech responded with {response.status_code}."
            )
        if not response.content:
            logging.error("Azure Speech returned no audio.")
            raise PronunciationRendererUnavailableError(
                "Azure Speech returned no audio."
            )
        return response.content

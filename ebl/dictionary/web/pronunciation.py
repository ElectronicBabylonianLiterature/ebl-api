import falcon

from ebl.dictionary.application.pronunciation_renderer import (
    PronunciationRendererUnavailableError,
)
from ebl.dictionary.application.pronunciation_service import PronunciationService

# The URL contains the IPA, so it changes whenever the pronunciation does.
CACHE_CONTROL = "public, max-age=31536000, immutable"


class WordPronunciationResource:
    def __init__(self, pronunciations: PronunciationService):
        self._pronunciations = pronunciations

    def on_get(self, req: falcon.Request, resp: falcon.Response, object_id: str):
        try:
            audio = self._pronunciations.find(object_id, req.get_param("ipa"))
        except PronunciationRendererUnavailableError as error:
            raise falcon.HTTPServiceUnavailable(
                description=f"Pronunciation audio is not available: {error}"
            ) from error

        resp.content_type = audio.content_type
        resp.content_length = audio.length
        resp.cache_control = [CACHE_CONTROL]
        resp.stream = audio

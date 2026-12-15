import falcon

from ebl.dictionary.application.pronunciation_service import PronunciationService

CACHE_CONTROL = "public, max-age=604800"


class WordPronunciationResource:
    def __init__(self, pronunciations: PronunciationService):
        self._pronunciations = pronunciations

    def on_get(self, _req: falcon.Request, resp: falcon.Response, object_id: str):
        audio = self._pronunciations.find(object_id)
        resp.content_type = audio.content_type
        resp.content_length = audio.length
        resp.cache_control = [CACHE_CONTROL]
        resp.stream = audio

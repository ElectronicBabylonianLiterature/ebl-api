import falcon

from ebl.dictionary.application.pronunciation_service import PronunciationService

CACHE_CONTROL = "public, no-cache"


class WordPronunciationResource:
    def __init__(self, pronunciations: PronunciationService):
        self._pronunciations = pronunciations

    def on_get(
        self, req: falcon.Request, resp: falcon.Response, object_id: str
    ) -> None:
        audio = self._pronunciations.find(object_id)
        etag = audio.metadata["key"]
        resp.etag = etag
        resp.cache_control = [CACHE_CONTROL]
        if etag in (req.if_none_match or []):
            audio.close()
            resp.status = falcon.HTTP_NOT_MODIFIED
            return
        resp.content_type = audio.content_type
        resp.content_length = audio.length
        resp.stream = audio

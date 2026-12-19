from ebl.dictionary.application.pronunciation_repository import (
    PronunciationRepository,
)
from ebl.dictionary.application.word_repository import WordRepository
from ebl.dictionary.domain.pronunciation import PRONUNCIATION_ENGINE
from ebl.dictionary.domain.word import WordId
from ebl.errors import NotFoundError
from ebl.files.application.file_repository import File


class PronunciationService:
    def __init__(
        self,
        words: WordRepository,
        repository: PronunciationRepository,
        engine: str = PRONUNCIATION_ENGINE,
    ):
        self._words = words
        self._repository = repository
        self._engine = engine

    def find(self, word_id: str) -> File:
        word = self._words.query_by_id(WordId(word_id))
        audio = self._repository.find(word_id, word["lemma"], self._engine)
        if audio is None:
            raise NotFoundError(f"Word {word_id} has no pronunciation audio.")
        return audio

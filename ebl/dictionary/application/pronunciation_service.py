import io
from typing import Any, Mapping, Optional

from ebl.dictionary.application.pronunciation_renderer import PronunciationRenderer
from ebl.dictionary.application.pronunciation_repository import (
    PronunciationMetadata,
    PronunciationRepository,
)
from ebl.dictionary.application.word_repository import WordRepository
from ebl.dictionary.domain.pronunciation import (
    PRONUNCIATION_CONTENT_TYPE,
    normalise_ipa,
    pronunciation_key,
    validate_ipa,
)
from ebl.dictionary.domain.word import WordId
from ebl.files.application.file_repository import File


class AudioFile(File):
    def __init__(self, audio: bytes):
        self._audio = audio
        self._stream = io.BytesIO(audio)

    @property
    def metadata(self) -> Mapping[str, Any]:
        return {}

    @property
    def length(self) -> int:
        return len(self._audio)

    @property
    def content_type(self) -> Optional[str]:
        return PRONUNCIATION_CONTENT_TYPE

    def read(self, size=-1) -> bytes:
        return self._stream.read(size)

    def close(self) -> None:
        self._stream.close()


class PronunciationService:
    def __init__(
        self,
        words: WordRepository,
        repository: PronunciationRepository,
        renderer: PronunciationRenderer,
    ):
        self._words = words
        self._repository = repository
        self._renderer = renderer

    def find(self, word_id: str, ipa: Optional[str]) -> File:
        """Return the stored audio of the word, rendering it if there is none.

        Audio rendered by the current engine is served whatever IPA the
        request has, so that requests cannot cause unlimited (paid) renders.
        It is deleted when the word's lemma changes (see Dictionary.update).
        """
        valid_ipa = validate_ipa(ipa)
        self._words.query_by_id(WordId(word_id))

        engine = self._renderer.engine
        cached = self._repository.find(word_id, engine)
        if cached is not None:
            return cached

        normalised_ipa = normalise_ipa(valid_ipa)
        audio = self._renderer.render(normalised_ipa)
        self._repository.replace(
            PronunciationMetadata(
                word_id,
                pronunciation_key(engine, normalised_ipa),
                valid_ipa,
                engine,
            ),
            audio,
        )
        return AudioFile(audio)

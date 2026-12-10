from ebl.dictionary.application.pronunciation_repository import (
    PronunciationMetadata,
)
from ebl.dictionary.domain.pronunciation import (
    PRONUNCIATION_ENGINE,
    pronunciation_key,
)


def store_audio(
    repository,
    word_id: str,
    ipa: str,
    engine: str = PRONUNCIATION_ENGINE,
) -> bytes:
    audio = f"{engine}:{ipa}".encode()
    repository.replace(
        PronunciationMetadata(word_id, pronunciation_key(engine, ipa), ipa, engine),
        audio,
    )
    return audio

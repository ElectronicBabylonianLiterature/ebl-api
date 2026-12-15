from typing import Sequence

from ebl.dictionary.application.pronunciation_repository import (
    PronunciationMetadata,
)
from ebl.dictionary.domain.pronunciation import (
    PRONUNCIATION_ENGINE,
    pronunciation_key,
)

LEMMA = ("part1", "Parṭ2")


def store_audio(
    repository,
    word_id: str,
    ipa: str,
    engine: str = PRONUNCIATION_ENGINE,
    lemma: Sequence[str] = LEMMA,
) -> bytes:
    audio = f"{engine}:{ipa}:{' '.join(lemma)}".encode()
    repository.replace(
        PronunciationMetadata(
            word_id, tuple(lemma), pronunciation_key(engine, ipa), ipa, engine
        ),
        audio,
    )
    return audio

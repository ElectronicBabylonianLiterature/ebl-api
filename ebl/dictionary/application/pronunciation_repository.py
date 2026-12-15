from abc import ABC, abstractmethod
from typing import Optional, Sequence

import attr

from ebl.files.application.file_repository import File


@attr.s(auto_attribs=True, frozen=True)
class PronunciationMetadata:
    word_id: str
    lemma: Sequence[str]
    key: str
    ipa: str
    engine: str


class PronunciationRepository(ABC):
    @abstractmethod
    def create_indexes(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def find(self, word_id: str, lemma: Sequence[str], engine: str) -> Optional[File]:
        raise NotImplementedError

    @abstractmethod
    def replace(self, metadata: PronunciationMetadata, audio: bytes) -> None:
        raise NotImplementedError

    @abstractmethod
    def delete_other_lemmas(self, word_id: str, lemma: Sequence[str]) -> None:
        raise NotImplementedError

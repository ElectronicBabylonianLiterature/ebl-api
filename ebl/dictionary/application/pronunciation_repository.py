from abc import ABC, abstractmethod
from typing import Optional

import attr

from ebl.files.application.file_repository import File


@attr.s(auto_attribs=True, frozen=True)
class PronunciationMetadata:
    word_id: str
    key: str
    ipa: str
    engine: str


class PronunciationRepository(ABC):
    @abstractmethod
    def create_indexes(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def find(self, word_id: str, engine: str) -> Optional[File]:
        """Find the audio of the word rendered with the engine."""
        raise NotImplementedError

    @abstractmethod
    def replace(self, metadata: PronunciationMetadata, audio: bytes) -> None:
        """Store the audio and delete all other audio of the same word."""
        raise NotImplementedError

    @abstractmethod
    def delete(self, word_id: str) -> None:
        """Delete all audio of the word."""
        raise NotImplementedError

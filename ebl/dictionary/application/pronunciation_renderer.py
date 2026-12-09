from abc import ABC, abstractmethod


class PronunciationRendererUnavailableError(Exception):
    pass


class PronunciationRenderer(ABC):
    @property
    @abstractmethod
    def engine(self) -> str:
        """Identifies the engine and its settings; stored with the audio."""
        raise NotImplementedError

    @abstractmethod
    def render(self, ipa: str) -> bytes:
        """Render normalised IPA to MP3 bytes.

        Raises PronunciationRendererUnavailableError if rendering is not
        possible.
        """
        raise NotImplementedError

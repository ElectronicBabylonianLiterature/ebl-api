from abc import ABC, abstractmethod
from dataclasses import dataclass
from functools import cached_property
from typing import Optional, Sequence

import attr

from ebl.changelog import Changelog
from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.fragmentarium.application.annotation_validation import revision_of, text_of
from ebl.fragmentarium.application.cropped_sign_image import CroppedSignImage
from ebl.fragmentarium.domain.annotation import Annotations
from ebl.media.application.media_stored import StoredMedia
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.transliteration.domain.text import Text


@attr.s(auto_attribs=True, frozen=True, kw_only=True)
class SignMatch(Annotations):
    target: AnnotationTarget
    version: int


@dataclass(frozen=True)
class AnnotationSnapshot:
    target: AnnotationTarget
    stored: StoredMedia
    fragment: dict
    previous: dict | None

    @cached_property
    def text(self) -> Text:
        return text_of(self.fragment)

    @cached_property
    def text_revision(self) -> str:
        return revision_of(self.text)

    @property
    def version(self) -> int:
        return self.previous.get("annotationRevision", 0) if self.previous else 0


class AnnotationsRepository(ABC):
    @abstractmethod
    def create_indexes(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def find_by_sign(
        self,
        sign: str,
        centroids_only: bool = False,
        include_unclustered: bool = False,
        cluster_id: Optional[str] = None,
        script_filter: Optional[str] = None,
    ) -> Sequence[SignMatch]:
        raise NotImplementedError

    @abstractmethod
    def fragment(self, number: MuseumNumber) -> dict:
        raise NotImplementedError

    @abstractmethod
    def current(
        self, target: AnnotationTarget, *, historical: bool = False
    ) -> dict | None:
        raise NotImplementedError

    @abstractmethod
    def export_targets(self) -> Sequence[AnnotationTarget]:
        raise NotImplementedError

    @abstractmethod
    def publish(
        self,
        snapshot: AnnotationSnapshot,
        document: dict,
        crops: Sequence[CroppedSignImage],
        changelog: Changelog,
        profile: dict,
    ) -> None:
        raise NotImplementedError

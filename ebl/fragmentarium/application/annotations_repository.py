from abc import ABC, abstractmethod
from dataclasses import dataclass
from functools import cached_property
from typing import Iterable, Sequence

import attr

from ebl.changelog import Changelog
from ebl.fragmentarium.application.annotation_target import (
    AnnotationTarget,
    ExportSelection,
)
from ebl.fragmentarium.application.annotation_readings import ReadingLabel
from ebl.fragmentarium.application.annotation_validation import (
    revision_of,
    text_of,
)
from ebl.fragmentarium.application.cropped_sign_image import CroppedSignImage
from ebl.fragmentarium.domain.annotation import Annotations
from ebl.media.application.media_runtime import MediaRuntime
from ebl.media.application.media_stored import StoredMedia
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.transliteration.domain.text import Text
from ebl.users.domain.user import User


@attr.s(auto_attribs=True, frozen=True, kw_only=True)
class SignMatch(Annotations):
    target: AnnotationTarget
    version: int
    cursor: str | None = None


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

    def envelope(self) -> dict:
        return {
            **(self.previous or {"annotations": []}),
            **self.target.key,
            "revision": self.target.revision,
            "frame": "upright-percent-v1",
            "annotationRevision": self.version,
            "textRevision": self.text_revision,
        }


@dataclass(frozen=True)
class SignFilters:
    centroids_only: bool = False
    include_unclustered: bool = False
    cluster_id: str | None = None
    script_filter: str | None = None

    @property
    def overview(self) -> bool:
        return self.centroids_only and self.include_unclustered

    def candidates(self) -> "SignFilters":
        if self.overview:
            return SignFilters(
                cluster_id=self.cluster_id, script_filter=self.script_filter
            )
        return self


ALL_SIGNS = SignFilters()


class AnnotationsRepository(ABC):
    @abstractmethod
    def verify_readings(self, readings: set[ReadingLabel]) -> None:
        raise NotImplementedError

    @abstractmethod
    def visible_signs(
        self, groups: Sequence[SignMatch], user: User, runtime: MediaRuntime
    ) -> dict[AnnotationTarget, dict]:
        raise NotImplementedError

    @abstractmethod
    def create_indexes(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def find_by_sign(
        self,
        sign: str,
        filters: SignFilters = ALL_SIGNS,
        *,
        cursor: str | None = None,
        selected_clusters: set[str] | None = None,
    ) -> Iterable[SignMatch]:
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
    def export_targets(
        self, selection: ExportSelection | None = None
    ) -> Sequence[AnnotationTarget]:
        raise NotImplementedError

    @abstractmethod
    def publish(
        self,
        snapshot: AnnotationSnapshot,
        document: dict,
        crops: Iterable[CroppedSignImage],
        changelog: Changelog,
        profile: dict,
    ) -> None:
        raise NotImplementedError

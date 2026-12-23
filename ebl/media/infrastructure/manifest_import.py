from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

import attr

from ebl.media.application.media_repository import MediaRepository
from ebl.media.application.media_store import MediaRepresentationStore
from ebl.media.domain import (
    Media,
    MediaAssociation,
    MediaId,
    MediaImportSource,
    MediaRepresentation,
    MediaRepresentations,
)
from ebl.media.infrastructure.manifest_images import inspect_original, read_bounded
from ebl.media.infrastructure.manifest_parsing import (
    Manifest,
    ManifestError,
    ManifestItem,
    media_id_for,
)
from ebl.media.infrastructure.manifest_outcomes import (
    BLOCKING,
    ItemOutcome,
    ManifestBlocked,
    existing_outcome,
)
from ebl.media.infrastructure.manifest_writer import ManifestWriter
from ebl.media.infrastructure.media_binary_validation import DEFAULT_MAX_FILE_SIZE
from ebl.transliteration.domain.museum_number import MuseumNumber

Pending = dict[str, tuple[Media, Path]]


@attr.s(auto_attribs=True, frozen=True)
class ManifestChecks:
    missing_fragments: Callable[[Sequence[MuseumNumber]], set[MuseumNumber]]
    missing_references: Callable[[Sequence[str]], set[str]]
    pending_deletion: Callable[[MediaId, MediaImportSource], bool]
    max_file_size: int = DEFAULT_MAX_FILE_SIZE


class ManifestImport:
    def __init__(
        self,
        repository: MediaRepository,
        store: MediaRepresentationStore,
        images: Path,
        checks: ManifestChecks,
    ) -> None:
        self.repository = repository
        self.writer = ManifestWriter(repository, store)
        self.images = images.resolve()
        self.missing_fragments = checks.missing_fragments
        self.missing_references = checks.missing_references
        self.pending_deletion = checks.pending_deletion
        self.max_file_size = checks.max_file_size
        self._next_sort_order: dict[MuseumNumber, int] = {}

    def run(
        self,
        manifest: Manifest,
        *,
        dry_run: bool = True,
        on_outcome: Optional[Callable[[ItemOutcome], None]] = None,
    ) -> list[ItemOutcome]:
        planned, pending = self._prepare(manifest)
        if dry_run:
            return planned
        if any(outcome.outcome in BLOCKING for outcome in planned):
            raise ManifestBlocked(planned)
        outcomes = []
        for planned_outcome in planned:
            outcome = (
                self._create(*pending[planned_outcome.file_id])
                if planned_outcome.file_id in pending
                else planned_outcome
            )
            outcomes.append(outcome)
            if on_outcome is not None:
                on_outcome(outcome)
        return outcomes

    def _prepare(self, manifest: Manifest) -> tuple[list[ItemOutcome], Pending]:
        existing = {
            item.file_id: self._existing(manifest.system, item)
            for item in manifest.items
        }
        new = [item for item in manifest.items if existing[item.file_id] is None]
        missing_fragments = self.missing_fragments(
            sorted({f for item in new for f in item.fragments}, key=str)
        )
        missing_references = self.missing_references(
            sorted({r.bibliography_id for item in new for r in item.references})
        )
        planned: list[ItemOutcome] = []
        pending: Pending = {}
        for item in manifest.items:
            media_id = media_id_for(manifest.system, item.file_id)
            source = MediaImportSource(manifest.system, item.file_id)
            found = existing[item.file_id]
            if found is not None:
                planned.append(existing_outcome(found, media_id, source, item))
                continue
            reasons = [
                f"fragment {fragment} not found"
                for fragment in item.fragments
                if fragment in missing_fragments
            ] + [
                f"bibliography {reference} not found"
                for reference in (r.bibliography_id for r in item.references)
                if reference in missing_references
            ]
            if self.pending_deletion(media_id, source):
                reasons.append(f"media {media_id} is pending deletion")
            image = self._inspect(item, reasons)
            if image is None or reasons:
                outcome = ItemOutcome(
                    item.file_id, "blocked", str(media_id), "; ".join(reasons)
                )
            else:
                path, original = image
                pending[item.file_id] = (
                    self._media(manifest.system, item, original),
                    path,
                )
                outcome = ItemOutcome(item.file_id, "would-create", str(media_id))
            planned.append(outcome)
        return planned, pending

    def _existing(self, system: str, item: ManifestItem) -> Optional[Media]:
        source = MediaImportSource(system, item.file_id)
        return self.repository.find_by_import_source(
            source
        ) or self.repository.find_by_id(media_id_for(system, item.file_id))

    def _inspect(
        self, item: ManifestItem, reasons: list[str]
    ) -> Optional[tuple[Path, MediaRepresentation]]:
        try:
            path = self._image_path(item.file)
            content = read_bounded(path, self.max_file_size)
            return path, inspect_original(
                content, self.max_file_size, media_type=item.media_type
            )
        except (ManifestError, OSError) as error:
            reasons.append(str(error))
            return None

    def _image_path(self, file: str) -> Path:
        path = (self.images / file).resolve()
        if not path.is_relative_to(self.images):
            raise ManifestError(f"file {file} is outside the images directory")
        if not path.is_file():
            raise ManifestError(f"file {file} not found")
        return path

    def _sort_orders(
        self, fragments: Iterable[MuseumNumber]
    ) -> dict[MuseumNumber, int]:
        orders = {}
        for fragment in fragments:
            if fragment not in self._next_sort_order:
                existing = [
                    association.sort_order
                    for media in self.repository.find_by_fragment(fragment)
                    for association in media.associations
                    if association.fragment_id == fragment
                ]
                self._next_sort_order[fragment] = max(existing, default=-1) + 1
            orders[fragment] = self._next_sort_order[fragment]
            self._next_sort_order[fragment] += 1
        return orders

    def _media(
        self, system: str, item: ManifestItem, original: MediaRepresentation
    ) -> Media:
        orders = self._sort_orders(item.fragments)
        return Media(
            id=media_id_for(system, item.file_id),
            type=item.media_type,
            original_filename=Path(item.file).name,
            representations=MediaRepresentations(original),
            associations=tuple(
                MediaAssociation(fragment, orders[fragment], False)
                for fragment in item.fragments
            ),
            references=tuple(item.references),
            caption=item.caption,
            attribution=item.attribution,
            import_source=MediaImportSource(system, item.file_id),
            authorized_scopes=tuple(item.authorized_scopes),
        )

    def _create(self, media: Media, path: Path) -> ItemOutcome:
        return self.writer.create(media, read_bounded(path, self.max_file_size))

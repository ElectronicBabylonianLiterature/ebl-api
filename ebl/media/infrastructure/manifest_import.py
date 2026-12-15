"""Import images listed in a manifest as media (e.g. hand copies cut from plates).

Each item gets a deterministic media id derived from the manifest's source
system and the item's file id and is recorded with that import source, so a
rerun skips what is already present. All items are validated before anything
is written: an apply with any blocked item writes nothing.
"""

import io
from collections import Counter
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence, Union

import attr

from ebl.media.application.media_repository import MediaRepository
from ebl.media.application.media_store import MediaRepresentationStore
from ebl.media.application.media_storage_identity import StoredRepresentationHandle
from ebl.media.application.media_stored import OriginalRepresentationWriteRequest
from ebl.media.domain import (
    Media,
    MediaAssociation,
    MediaImportSource,
    MediaReference,
    MediaRepresentation,
    MediaRepresentations,
)
from ebl.media.infrastructure.backfill_previews import PreviewWriter
from ebl.media.infrastructure.manifest_images import MAX_PIXELS, inspect_original
from ebl.media.infrastructure.manifest_parsing import (
    Manifest,
    ManifestError,
    ManifestItem,
    media_id_for,
)
from ebl.transliteration.domain.museum_number import MuseumNumber


@attr.s(auto_attribs=True, frozen=True)
class ItemOutcome:
    file_id: str
    outcome: str
    media_id: str
    reason: str = ""

    def document(self) -> dict[str, str]:
        document = {
            "fileId": self.file_id,
            "outcome": self.outcome,
            "mediaId": self.media_id,
        }
        if self.reason:
            document["reason"] = self.reason
        return document


class ManifestBlocked(ManifestError):
    def __init__(self, outcomes: Sequence[ItemOutcome]) -> None:
        blocked = sum(outcome.outcome == "blocked" for outcome in outcomes)
        super().__init__(f"{blocked} item(s) blocked; nothing was written.")
        self.outcomes = list(outcomes)


Prepared = Union[ItemOutcome, tuple[Media, Path]]


class ManifestImport:
    def __init__(
        self,
        repository: MediaRepository,
        store: MediaRepresentationStore,
        images: Path,
        *,
        missing_fragments: Callable[[Sequence[MuseumNumber]], set[MuseumNumber]],
        missing_references: Callable[[Sequence[str]], set[str]],
    ) -> None:
        self.repository = repository
        self.store = store
        self.images = images.resolve()
        self.missing_fragments = missing_fragments
        self.missing_references = missing_references
        self._next_sort_order: dict[MuseumNumber, int] = {}

    def run(
        self,
        manifest: Manifest,
        *,
        dry_run: bool = True,
        on_outcome: Optional[Callable[[ItemOutcome], None]] = None,
    ) -> list[ItemOutcome]:
        prepared = self._prepare(manifest)
        planned = [
            entry
            if isinstance(entry, ItemOutcome)
            else ItemOutcome(_file_id(entry[0]), "would-create", str(entry[0].id))
            for entry in prepared
        ]
        if dry_run:
            return planned
        if any(outcome.outcome == "blocked" for outcome in planned):
            raise ManifestBlocked(planned)
        outcomes = []
        for entry in prepared:
            outcome = entry if isinstance(entry, ItemOutcome) else self._create(*entry)
            outcomes.append(outcome)
            if on_outcome is not None:
                on_outcome(outcome)
        return outcomes

    def _prepare(self, manifest: Manifest) -> list[Prepared]:
        present = {
            item.file_id
            for item in manifest.items
            if self._is_present(manifest.system, item)
        }
        pending = [item for item in manifest.items if item.file_id not in present]
        missing_fragments = self.missing_fragments(
            sorted({f for item in pending for f in item.fragments}, key=str)
        )
        missing_references = self.missing_references(
            sorted({r for item in pending for r in item.references})
        )
        prepared: list[Prepared] = []
        for item in manifest.items:
            media_id = str(media_id_for(manifest.system, item.file_id))
            if item.file_id in present:
                prepared.append(ItemOutcome(item.file_id, "already-present", media_id))
                continue
            reasons = [
                f"fragment {fragment} not found"
                for fragment in item.fragments
                if fragment in missing_fragments
            ] + [
                f"bibliography {reference} not found"
                for reference in item.references
                if reference in missing_references
            ]
            image = self._inspect(item.file, reasons)
            if image is None or reasons:
                prepared.append(
                    ItemOutcome(item.file_id, "blocked", media_id, "; ".join(reasons))
                )
            else:
                path, original = image
                prepared.append((self._media(manifest.system, item, original), path))
        return prepared

    def _is_present(self, system: str, item: ManifestItem) -> bool:
        source = MediaImportSource(system, item.file_id)
        return (
            self.repository.find_by_import_source(source) is not None
            or self.repository.find_by_id(media_id_for(system, item.file_id))
            is not None
        )

    def _inspect(
        self, file: str, reasons: list[str]
    ) -> Optional[tuple[Path, MediaRepresentation]]:
        try:
            path = self._image_path(file)
            return path, inspect_original(path.read_bytes())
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
            references=tuple(MediaReference(ref) for ref in item.references),
            caption=item.caption,
            attribution=item.attribution,
            import_source=MediaImportSource(system, item.file_id),
            authorized_scopes=tuple(item.authorized_scopes),
        )

    def _create(self, media: Media, path: Path) -> ItemOutcome:
        content = path.read_bytes()
        handles: list[StoredRepresentationHandle] = []
        try:
            handles.append(
                self.store.write_original(
                    OriginalRepresentationWriteRequest(
                        media.id, io.BytesIO(content), media.representations.original
                    )
                )
            )
            previews = PreviewWriter(self.store, handles.append)
            stored = previews.create(media, handles[0], io.BytesIO(content), MAX_PIXELS)
            self.repository.create(stored)
        except BaseException as error:
            # A lost commit acknowledgement can surface as an error although the
            # record exists; its representations must then be kept.
            committed = self.repository.find_by_id(media.id) is not None
            if not committed:
                for handle in handles:
                    self.store.delete_representation(handle)
            if not committed or not isinstance(error, Exception):
                raise
        return ItemOutcome(_file_id(media), "created", str(media.id))


def _file_id(media: Media) -> str:
    return media.import_source.file_id if media.import_source else ""


def summary(outcomes: Sequence[ItemOutcome]) -> dict[str, int]:
    return dict(Counter(outcome.outcome for outcome in outcomes))

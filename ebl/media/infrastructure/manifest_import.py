"""Import images listed in a manifest as media (e.g. hand copies cut from plates).

A manifest names one image file per item, the fragments the image belongs to,
its type, caption, attribution, bibliography and the scopes required to read it.
Each item gets a deterministic media id derived from the manifest's source
system and the item's file id, and is recorded with that import source, so a
second run skips what is already present instead of duplicating it.
"""

import io
import uuid
import warnings
from collections import defaultdict
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional, Sequence

import attr
from PIL import Image

from ebl.common.domain.scopes import Scope
from ebl.media.application.media_errors import MediaAlreadyExistsError
from ebl.media.application.media_repository import MediaRepository
from ebl.media.application.media_store import MediaRepresentationStore
from ebl.media.application.media_stored import OriginalRepresentationWriteRequest
from ebl.media.domain import (
    Media,
    MediaAssociation,
    MediaChecksum,
    MediaId,
    MediaImportSource,
    MediaReference,
    MediaRepresentation,
    MediaRepresentations,
    MediaType,
)
from ebl.media.infrastructure.backfill_images import checksum
from ebl.media.infrastructure.backfill_previews import PreviewWriter
from ebl.transliteration.domain.museum_number import MuseumNumber

MAX_PIXELS = 40_000_000
SUPPORTED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}
MEDIA_ID_NAMESPACE = uuid.UUID("6f0b8d1c-6a43-4a8e-9a55-1d3a2f0c9e21")


class ManifestError(ValueError):
    pass


@attr.s(auto_attribs=True, frozen=True)
class ManifestItem:
    file: str
    file_id: str
    media_type: MediaType
    fragments: Sequence[MuseumNumber]
    caption: Optional[str] = None
    attribution: Optional[str] = None
    references: Sequence[str] = ()
    authorized_scopes: Sequence[Scope] = ()


@attr.s(auto_attribs=True, frozen=True)
class Manifest:
    system: str
    items: Sequence[ManifestItem]


def _strings(value: object, name: str) -> list:
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item for item in value
    ):
        raise ManifestError(f"{name} must be a list of non-empty strings.")
    return value


def parse_manifest(document: Mapping) -> Manifest:
    system = document.get("system")
    if not isinstance(system, str) or not system:
        raise ManifestError("The manifest needs a non-empty 'system'.")
    raw_items = document.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise ManifestError("The manifest needs a non-empty 'items' list.")
    items = []
    seen = set()
    for index, raw in enumerate(raw_items):
        where = f"items[{index}]"
        try:
            file_id = raw["fileId"]
            if file_id in seen:
                raise ManifestError(f"{where}: duplicate fileId {file_id!r}.")
            seen.add(file_id)
            fragments = [
                MuseumNumber.of(number)
                for number in _strings(raw["fragments"], f"{where}.fragments")
            ]
            if len(set(fragments)) != len(fragments):
                raise ManifestError(f"{where}: duplicate fragments.")
            items.append(
                ManifestItem(
                    file=raw["file"],
                    file_id=file_id,
                    media_type=MediaType(raw.get("type", "COPY")),
                    fragments=fragments,
                    caption=raw.get("caption") or None,
                    attribution=raw.get("attribution") or None,
                    references=_strings(
                        raw.get("references", []), f"{where}.references"
                    ),
                    authorized_scopes=[
                        Scope.from_string(scope)
                        for scope in _strings(
                            raw.get("authorizedScopes", []),
                            f"{where}.authorizedScopes",
                        )
                    ],
                )
            )
        except KeyError as error:
            raise ManifestError(f"{where}: missing {error.args[0]!r}.") from error
        except ManifestError:
            raise
        except ValueError as error:
            raise ManifestError(f"{where}: {error}") from error
    return Manifest(system, items)


def media_id_for(system: str, file_id: str) -> MediaId:
    return MediaId(str(uuid.uuid5(MEDIA_ID_NAMESPACE, f"{system}\n{file_id}")))


def inspect_original(content: bytes) -> MediaRepresentation:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                mime_type = Image.MIME.get(image.format or "", "")
                if mime_type not in SUPPORTED_MIME_TYPES:
                    raise ManifestError(f"unsupported image type {mime_type!r}")
                if image.width * image.height > MAX_PIXELS:
                    raise ManifestError("image exceeds the pixel limit")
                image.load()
                width, height = image.width, image.height
    except (OSError, SyntaxError, Image.DecompressionBombWarning) as error:
        raise ManifestError(f"unreadable image: {error}") from error
    return MediaRepresentation(
        mime_type,
        width,
        height,
        len(content),
        MediaChecksum(value=checksum(io.BytesIO(content))),
    )


@attr.s(auto_attribs=True, frozen=True)
class ItemOutcome:
    file_id: str
    outcome: str
    media_id: str
    reason: str = ""

    def document(self) -> dict:
        document = {
            "fileId": self.file_id,
            "outcome": self.outcome,
            "mediaId": self.media_id,
        }
        if self.reason:
            document["reason"] = self.reason
        return document


class ManifestImport:
    def __init__(
        self,
        repository: MediaRepository,
        store: MediaRepresentationStore,
        images: Path,
        *,
        missing_fragments: Callable[[Sequence[MuseumNumber]], set],
        missing_references: Callable[[Sequence[str]], set],
    ) -> None:
        self.repository = repository
        self.store = store
        self.images = images
        self.missing_fragments = missing_fragments
        self.missing_references = missing_references
        self._next_sort_order: dict = {}

    def run(self, manifest: Manifest, *, dry_run: bool = True) -> list:
        outcomes = []
        blocked = self._blocked_items(manifest)
        for item in manifest.items:
            media_id = media_id_for(manifest.system, item.file_id)
            if item.file_id in blocked:
                outcomes.append(
                    ItemOutcome(
                        item.file_id, "blocked", str(media_id), blocked[item.file_id]
                    )
                )
                continue
            outcomes.append(self._import(manifest.system, item, media_id, dry_run))
        return outcomes

    def _blocked_items(self, manifest: Manifest) -> dict:
        fragments = sorted(
            {fragment for item in manifest.items for fragment in item.fragments},
            key=str,
        )
        references = sorted(
            {reference for item in manifest.items for reference in item.references}
        )
        missing_fragments = self.missing_fragments(fragments)
        missing_references = self.missing_references(references)
        blocked = {}
        for item in manifest.items:
            reasons = [
                f"fragment {fragment} not found"
                for fragment in item.fragments
                if fragment in missing_fragments
            ] + [
                f"bibliography {reference} not found"
                for reference in item.references
                if reference in missing_references
            ]
            if not (self.images / item.file).is_file():
                reasons.append(f"file {item.file} not found")
            if reasons:
                blocked[item.file_id] = "; ".join(reasons)
        return blocked

    def _sort_orders(self, fragments: Iterable[MuseumNumber]) -> dict:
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

    def _import(
        self, system: str, item: ManifestItem, media_id: MediaId, dry_run: bool
    ) -> ItemOutcome:
        source = MediaImportSource(system, item.file_id)
        if (
            self.repository.find_by_import_source(source) is not None
            or self.repository.find_by_id(media_id) is not None
        ):
            return ItemOutcome(item.file_id, "already-present", str(media_id))
        content = (self.images / item.file).read_bytes()
        try:
            original = inspect_original(content)
        except ManifestError as error:
            return ItemOutcome(item.file_id, "blocked", str(media_id), str(error))
        orders = self._sort_orders(item.fragments)
        media = Media(
            id=media_id,
            type=item.media_type,
            original_filename=Path(item.file).name,
            representations=MediaRepresentations(original),
            associations=tuple(
                MediaAssociation(fragment, orders[fragment], False)
                for fragment in item.fragments
            ),
            references=tuple(
                MediaReference(reference) for reference in item.references
            ),
            caption=item.caption,
            attribution=item.attribution,
            import_source=source,
            authorized_scopes=tuple(item.authorized_scopes),
        )
        if dry_run:
            return ItemOutcome(item.file_id, "would-create", str(media_id))
        return self._create(media, content)

    def _create(self, media: Media, content: bytes) -> ItemOutcome:
        handles = []
        original = self.store.write_original(
            OriginalRepresentationWriteRequest(
                media.id, io.BytesIO(content), media.representations.original
            )
        )
        handles.append(original)
        previews = PreviewWriter(self.store, handles.append)
        try:
            stored = previews.create(media, original, io.BytesIO(content), MAX_PIXELS)
            self.repository.create(stored)
        except MediaAlreadyExistsError:
            self._cleanup(handles)
            return ItemOutcome(
                media.import_source.file_id if media.import_source else "",
                "already-present",
                str(media.id),
            )
        except BaseException:
            self._cleanup(handles)
            raise
        return ItemOutcome(
            media.import_source.file_id if media.import_source else "",
            "created",
            str(media.id),
        )

    def _cleanup(self, handles: list) -> None:
        for handle in handles:
            self.store.delete_representation(handle)


def summary(outcomes: Sequence[ItemOutcome]) -> dict:
    counts: dict = defaultdict(int)
    for outcome in outcomes:
        counts[outcome.outcome] += 1
    return dict(counts)

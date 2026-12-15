"""Parse and validate a media import manifest.

A manifest names one image file per item, the fragments the image belongs to,
its type, caption, attribution, bibliography and the scopes required to read
it. Items must carry read scopes unless unrestricted media are explicitly
allowed, so a forgotten scope cannot publish restricted images.
"""

import uuid
from collections import Counter
from typing import Mapping, Optional, Sequence

import attr

from ebl.common.domain.scopes import Scope
from ebl.media.domain import MediaId, MediaReference, MediaType
from ebl.transliteration.domain.museum_number import MuseumNumber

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
    references: Sequence[MediaReference] = ()
    authorized_scopes: Sequence[Scope] = ()


@attr.s(auto_attribs=True, frozen=True)
class Manifest:
    system: str
    items: Sequence[ManifestItem]


def media_id_for(system: str, file_id: str) -> MediaId:
    return MediaId(str(uuid.uuid5(MEDIA_ID_NAMESPACE, f"{system}\n{file_id}")))


def _text(raw: Mapping, key: str, where: str, required: bool = True) -> Optional[str]:
    value = raw.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{where}.{key} must be a non-empty string.")
    return value


def _strings(raw: Mapping, key: str, where: str, non_empty: bool) -> list[str]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item.strip() for item in value
    ):
        raise ManifestError(f"{where}.{key} must be a list of non-empty strings.")
    if non_empty and not value:
        raise ManifestError(f"{where}.{key} must not be empty.")
    return value


def _reference(raw: object, where: str) -> MediaReference:
    if isinstance(raw, str) and raw.strip():
        return MediaReference(raw)
    if not isinstance(raw, Mapping):
        raise ManifestError(f"{where} must be a bibliography id or an object.")
    try:
        return MediaReference(
            _text(raw, "id", where) or "",
            pages=_text(raw, "pages", where, required=False),
            notes=_text(raw, "notes", where, required=False),
        )
    except ValueError as error:
        if isinstance(error, ManifestError):
            raise
        raise ManifestError(f"{where}: {error}") from error


def _references(raw: Mapping, where: str) -> list[MediaReference]:
    value = raw.get("references", [])
    if not isinstance(value, list):
        raise ManifestError(f"{where}.references must be a list.")
    return [
        _reference(item, f"{where}.references[{index}]")
        for index, item in enumerate(value)
    ]


def _scopes(raw: Mapping, where: str, allow_unrestricted: bool) -> list[Scope]:
    names = _strings(raw, "authorizedScopes", where, not allow_unrestricted)
    try:
        return [Scope.from_string(name) for name in names]
    except ValueError as error:
        raise ManifestError(f"{where}.authorizedScopes: {error}") from error


def _item(raw: object, where: str, allow_unrestricted: bool) -> ManifestItem:
    if not isinstance(raw, Mapping):
        raise ManifestError(f"{where} must be an object.")
    try:
        fragments = [
            MuseumNumber.of(number)
            for number in _strings(raw, "fragments", where, non_empty=True)
        ]
        media_type = MediaType(raw.get("type", "COPY"))
    except ValueError as error:
        if isinstance(error, ManifestError):
            raise
        raise ManifestError(f"{where}: {error}") from error
    if len(set(fragments)) != len(fragments):
        raise ManifestError(f"{where}: duplicate fragments.")
    return ManifestItem(
        file=_text(raw, "file", where) or "",
        file_id=_text(raw, "fileId", where) or "",
        media_type=media_type,
        fragments=fragments,
        caption=_text(raw, "caption", where, required=False),
        attribution=_text(raw, "attribution", where, required=False),
        references=_references(raw, where),
        authorized_scopes=_scopes(raw, where, allow_unrestricted),
    )


def parse_manifest(document: object, *, allow_unrestricted: bool = False) -> Manifest:
    if not isinstance(document, Mapping):
        raise ManifestError("The manifest must be a JSON object.")
    system = _text(document, "system", "manifest") or ""
    raw_items = document.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise ManifestError("The manifest needs a non-empty 'items' list.")
    items = [
        _item(raw, f"items[{index}]", allow_unrestricted)
        for index, raw in enumerate(raw_items)
    ]
    counts = Counter(item.file_id for item in items)
    if duplicates := sorted(file_id for file_id, n in counts.items() if n > 1):
        raise ManifestError(f"Duplicate fileId: {', '.join(duplicates)}.")
    return Manifest(system, items)

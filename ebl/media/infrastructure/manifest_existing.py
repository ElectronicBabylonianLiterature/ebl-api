from typing import Sequence

from ebl.common.domain.scopes import Scope
from ebl.media.domain import Media, MediaId, MediaImportSource
from ebl.media.infrastructure.manifest_parsing import ManifestItem


def _scope_names(scopes: Sequence[Scope]) -> str:
    return ", ".join(sorted(str(scope) for scope in scopes)) or "none"


def differences(
    existing: Media,
    media_id: MediaId,
    source: MediaImportSource,
    item: ManifestItem,
) -> list[str]:
    found: list[str] = []
    if existing.id != media_id:
        found.append(f"media id {existing.id}")
    if existing.import_source != source:
        found.append("import source")
    if existing.type is not item.media_type:
        found.append(f"type {existing.type.value}")
    if set(existing.authorized_scopes) != set(item.authorized_scopes):
        found.append(f"authorized scopes ({_scope_names(existing.authorized_scopes)})")
    if {association.fragment_id for association in existing.associations} != set(
        item.fragments
    ):
        found.append("fragment associations")
    return found


def metadata_differences(existing: Media, item: ManifestItem) -> list[str]:
    """Descriptive fields that a create-only import does not update."""
    found: list[str] = []
    if tuple(existing.references) != tuple(item.references):
        found.append("references (ids, pages or notes)")
    if existing.caption != item.caption:
        found.append("caption")
    if existing.attribution != item.attribution:
        found.append("attribution")
    return found

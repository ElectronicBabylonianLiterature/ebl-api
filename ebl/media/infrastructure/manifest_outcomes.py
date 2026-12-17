from collections import Counter
from typing import Sequence

import attr

from ebl.media.domain import Media, MediaId, MediaImportSource
from ebl.media.infrastructure.manifest_existing import (
    differences,
    metadata_differences,
)
from ebl.media.infrastructure.manifest_parsing import ManifestError, ManifestItem

BLOCKING = frozenset({"blocked", "conflicting"})


@attr.s(auto_attribs=True, frozen=True)
class ItemOutcome:
    file_id: str
    outcome: str
    media_id: str
    reason: str = ""
    handles: tuple[str, ...] = ()

    def document(self) -> dict[str, object]:
        document: dict[str, object] = {
            "fileId": self.file_id,
            "outcome": self.outcome,
            "mediaId": self.media_id,
        }
        if self.reason:
            document["reason"] = self.reason
        if self.handles:
            document["handles"] = list(self.handles)
        return document


class ManifestBlocked(ManifestError):
    def __init__(self, outcomes: Sequence[ItemOutcome]) -> None:
        blocked = sum(outcome.outcome in BLOCKING for outcome in outcomes)
        super().__init__(f"{blocked} item(s) blocked or conflicting; nothing written.")
        self.outcomes = list(outcomes)


class UncertainCommit(Exception):
    def __init__(self, outcome: ItemOutcome) -> None:
        super().__init__(
            f"The commit of {outcome.media_id} could not be confirmed: {outcome.reason}"
        )
        self.outcome = outcome


def existing_outcome(
    found: Media, media_id: MediaId, source: MediaImportSource, item: ManifestItem
) -> ItemOutcome:
    if conflicts := differences(found, media_id, source, item):
        return ItemOutcome(
            item.file_id,
            "conflicting",
            str(found.id),
            "existing media differs in " + "; ".join(conflicts),
        )
    if outdated := metadata_differences(found, item):
        return ItemOutcome(
            item.file_id,
            "outdated",
            str(found.id),
            "existing media differs in "
            + "; ".join(outdated)
            + ". The import is create-only and left it unchanged; correct it in "
            "the media record.",
        )
    return ItemOutcome(item.file_id, "already-present", str(found.id))


def summary(outcomes: Sequence[ItemOutcome]) -> dict[str, int]:
    return dict(Counter(outcome.outcome for outcome in outcomes))

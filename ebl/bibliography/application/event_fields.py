from typing import Any, Mapping

from ebl.errors import DataError

LEGACY_EVENT_FIELD = "event"
EVENT_TITLE_FIELD = "event-title"


def reject_conflicting_event_names(entry: Mapping[str, Any]) -> None:
    if (
        LEGACY_EVENT_FIELD in entry
        and EVENT_TITLE_FIELD in entry
        and entry[LEGACY_EVENT_FIELD] != entry[EVENT_TITLE_FIELD]
    ):
        raise DataError(
            f"Bibliography entry has conflicting {LEGACY_EVENT_FIELD} and "
            f"{EVENT_TITLE_FIELD} values; keep only {EVENT_TITLE_FIELD}."
        )

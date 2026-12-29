from itertools import chain
from unittest.mock import Mock

import pytest
from pymongo.change_stream import CollectionChangeStream

from ebl.common.query.snapshot_changes import SnapshotChanges, SnapshotFields

FIELDS = SnapshotFields(
    indexed=frozenset({"text", "_sortKey"}), editable=frozenset({"text"})
)
INSERT = {"operationType": "insert", "documentKey": {"_id": "K.1"}}


def stream(*events: dict) -> Mock:
    changes = Mock(spec=CollectionChangeStream, alive=True)
    changes.try_next.side_effect = chain(events, (None,))
    return changes


def update(**description: object) -> dict:
    return {
        "operationType": "update",
        "documentKey": {"_id": "K.2"},
        "updateDescription": {"updatedFields": {}, "removedFields": [], **description},
    }


@pytest.mark.parametrize(
    "event",
    [
        update(),
        update(
            updatedFields={"text.lines": []},
            disambiguatedPaths={"text.lines": ["text.lines"]},
        ),
        update(removedFields=["_sortKey"]),
        {"operationType": "replace", "documentKey": {"_id": "K.2"}},
    ],
)
def test_unpatchable_event_discards_previous_insert(event: dict) -> None:
    changes = stream(INSERT, event)
    result = SnapshotChanges.read(changes, FIELDS)
    assert result is None
    assert changes.try_next.call_count == 2


def test_dead_stream_cannot_confirm_an_empty_batch() -> None:
    changes = stream()
    changes.alive = False
    result = SnapshotChanges.read(changes, FIELDS)
    assert result is None
    changes.try_next.assert_called_once_with()


def test_batch_requires_an_idle_read_within_the_event_budget() -> None:
    metadata = update(updatedFields={"description": "edited"})
    changes = stream(INSERT, *([metadata] * 62))
    result = SnapshotChanges.read(changes, FIELDS)
    assert result == SnapshotChanges(keys={"K.1"}, inserted=True)
    assert changes.try_next.call_count == 64

    busy = stream(INSERT, *([metadata] * 63))
    result = SnapshotChanges.read(busy, FIELDS)
    assert result is None
    assert busy.try_next.call_count == 64

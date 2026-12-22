from unittest.mock import ANY, Mock

import pytest
from pymongo import ReadPreference
from pymongo.errors import PyMongoError

from ebl.common.query import search_snapshot
from ebl.common.query.position_index import PositionIndex
from ebl.common.query.search_snapshot import SearchSnapshot
from ebl.common.query.snapshot_changes import SnapshotFields


def primary(election: int) -> dict:
    return {
        "isWritablePrimary": True,
        "setName": "replica",
        "topologyVersion": {"processId": "server"},
        "electionId": election,
        "lastWrite": {"opTime": {"ts": 1}, "majorityOpTime": {"ts": 1}},
    }


class SnapshotCase:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.clock = Mock(return_value=100.0)
        self.thread = Mock()
        monkeypatch.setenv("EBL_SEARCH_SNAPSHOTS", "1")
        monkeypatch.setattr(search_snapshot, "monotonic", self.clock)
        monkeypatch.setattr(search_snapshot, "Thread", self.thread)
        self.source = Mock(read_preference=ReadPreference.PRIMARY)
        self.source.with_options.return_value = self.source
        self.source.database.command.return_value = primary(1)
        self.stream = self.source.watch.return_value
        self.stream.alive = True
        self.stream.try_next.return_value = None
        self.index = PositionIndex()
        self.build = Mock(return_value=self.index)
        self.snapshot = SearchSnapshot(
            self.source,
            self.build,
            fields=SnapshotFields(frozenset({"signs"}), frozenset({"signs"})),
        )

    def expect_rebuild(self) -> None:
        result = self.snapshot.current()
        assert result is None
        assert self.snapshot._index is None
        self.thread.assert_called_once_with(target=self.snapshot._warm, daemon=True)
        self.thread.return_value.start.assert_called_once_with()
        self.thread.reset_mock()

    def warm(self) -> None:
        self.expect_rebuild()
        self.snapshot._warm()
        assert self.snapshot._index is self.index


@pytest.fixture
def case(monkeypatch: pytest.MonkeyPatch) -> SnapshotCase:
    return SnapshotCase(monkeypatch)


def test_secondary_reads_never_open_a_change_stream(case: SnapshotCase) -> None:
    case.source.read_preference = ReadPreference.SECONDARY
    case.snapshot._warm()
    case.source.database.command.assert_not_called()
    case.source.watch.assert_not_called()
    case.build.assert_not_called()


@pytest.mark.parametrize(
    "hello",
    [{"isWritablePrimary": False, "setName": "replica"}, {"isWritablePrimary": True}],
)
def test_warming_requires_a_writable_replica_primary(
    case: SnapshotCase, hello: dict
) -> None:
    case.source.database.command.return_value = hello
    case.snapshot._warm()
    case.source.database.command.assert_called_once_with("hello")
    case.source.watch.assert_not_called()
    case.build.assert_not_called()


def test_election_while_opening_stream_cancels_build(case: SnapshotCase) -> None:
    case.source.database.command.side_effect = [primary(1), primary(2)]
    case.snapshot._warm()
    case.build.assert_not_called()
    case.stream.close.assert_called_once_with()
    assert case.snapshot._changes is None


def test_failed_build_waits_thirty_seconds_then_recovers(case: SnapshotCase) -> None:
    case.build.side_effect = [ValueError("Oversized sign line"), case.index]
    case.expect_rebuild()
    case.snapshot._warm()
    case.stream.close.assert_called_once_with()
    assert case.snapshot._changes is None
    case.clock.return_value = 129.99
    result = case.snapshot.current()
    assert result is None
    case.thread.assert_not_called()

    replacement = Mock(alive=True)
    replacement.try_next.return_value = None
    case.source.watch.return_value = replacement
    case.clock.return_value = 130.0
    case.warm()
    result = case.snapshot.current()
    assert result is case.index
    assert case.build.call_count == 2
    replacement.close.assert_not_called()


def test_election_invalidates_index_before_reading_changes(case: SnapshotCase) -> None:
    case.warm()
    case.stream.try_next.reset_mock()
    case.source.database.command.return_value = primary(2)
    case.expect_rebuild()
    case.stream.try_next.assert_not_called()
    case.stream.close.assert_called_once_with()
    case.source.database.command.reset_mock()
    validated = case.snapshot._validate(case.index)
    assert validated is None
    case.source.database.command.assert_not_called()


def test_unrelated_patch_key_forces_full_rebuild(case: SnapshotCase) -> None:
    case.warm()
    case.stream.try_next.side_effect = [
        {"operationType": "insert", "documentKey": {"_id": "K.1"}},
        None,
    ]
    patch = PositionIndex()
    patch.keys.append("K.2")
    case.build.return_value = patch
    case.expect_rebuild()
    case.build.assert_called_with(case.source, keys=["K.1"])
    case.stream.close.assert_called_once_with()
    assert not case.index.keys


def test_stream_failure_discards_index_and_releases_validator(
    case: SnapshotCase,
) -> None:
    case.warm()
    case.stream.try_next.side_effect = PyMongoError("stream interrupted")
    case.expect_rebuild()
    case.stream.close.assert_called_once_with()
    assert case.snapshot._changes is None
    assert not case.snapshot._checking


def test_timed_out_reader_leaves_active_validation_alone(
    case: SnapshotCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    case.warm()
    wait = Mock(return_value=False)
    monkeypatch.setattr(case.snapshot._ready, "wait_for", wait)

    def read_during_validation() -> None:
        result = case.snapshot.current()
        assert result is None
        assert case.snapshot._checking
        case.thread.assert_not_called()

    case.stream.try_next.side_effect = read_during_validation
    validated = case.snapshot.current()
    assert validated is case.index
    wait.assert_called_once_with(ANY, timeout=0.1)
    case.stream.close.assert_not_called()

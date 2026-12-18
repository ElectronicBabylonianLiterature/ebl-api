from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from unittest.mock import Mock

from ebl.common.query.search_snapshot import SearchSnapshot
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.fragmentarium.infrastructure.fragment_position_index import (
    build_fragment_index,
    fragment_page,
)
from ebl.transliteration.domain.transliteration_query import Step


PATTERN = ((Step("sign", "A"),),)


def wait_for_index(snapshot):
    deadline = monotonic() + 10
    while monotonic() < deadline:
        index = snapshot.current()
        if index is not None:
            return index
        sleep(0.01)
    raise AssertionError("Background search index did not warm")


def test_two_workers_follow_edits_and_visibility_changes(replica):
    source = replica.fragments
    source.insert_many(
        [
            {
                "_id": f"X.{i}",
                "_sortKey": i,
                "signs": signs,
                "text": {"lines": [{"type": "TextLine"}]},
                "authorizedScopes": [],
            }
            for i, signs in enumerate(["A", "B", "A"])
        ]
    )
    workers = [MongoFragmentRepository(replica, Mock())._positions for _ in range(2)]

    def page(index):
        return fragment_page(index, PATTERN, {"limit": 1, "offset": 1})

    try:
        for worker in workers:
            assert worker.current() is None
        originals = [wait_for_index(worker) for worker in workers]
        source.update_one({"_id": "X.1"}, {"$set": {"description": "edit"}})
        for worker, original in zip(workers, originals, strict=True):
            assert worker.current() is original

        for signs, expected in [("A\nA", 4), ("B\nA", 3), ("B\nB", 2)]:
            source.update_one(
                {"_id": "X.1"},
                {
                    "$set": {
                        "signs": signs,
                        "text.lines": [{"type": "TextLine"}, {"type": "TextLine"}],
                    }
                },
            )
            for worker, original in zip(workers, originals, strict=True):
                refreshed = worker.current()
                assert (
                    refreshed is not None and refreshed.documents is original.documents
                )
                assert page(original)["matchCountTotal"] == 2
                result = page(refreshed)
                assert result["matchCountTotal"] == expected
                assert result["items"][0]["_id"] == ("X.2" if expected == 2 else "X.1")
                if expected == 3:
                    assert result["items"][0]["matchingLines"] == [1]

        source.update_one({"_id": "X.0"}, {"$set": {"authorizedScopes": ["private"]}})
        for worker, original in zip(workers, originals, strict=True):
            revoked = worker.current()
            assert revoked is not None and revoked.documents is original.documents
            assert "X.0" not in revoked.order
            result = page(revoked)
            assert result["totalDocuments"] == result["matchCountTotal"] == 1
            assert not result["items"]
        source.update_one({"_id": "X.0"}, {"$unset": {"authorizedScopes": ""}})
        for worker, original in zip(workers, originals, strict=True):
            public = worker.current()
            assert public is not None and public.documents is original.documents
            assert page(public) == page(original)
    finally:
        for worker in workers:
            worker._discard()


def test_readers_share_only_a_check_that_started_after_arrival(monkeypatch):
    monkeypatch.setenv("EBL_SEARCH_SNAPSHOTS", "1")
    snapshot = SearchSnapshot(Mock(), build_fragment_index)
    first, second = Mock(), Mock()
    snapshot._index = first
    validating, queued = Event(), Event()
    wait = snapshot._ready.wait_for
    arrivals = []

    def register(predicate, timeout):
        arrivals.append(timeout)
        if len(arrivals) == 3:
            queued.set()
        return wait(predicate, timeout=5)

    def validate(index):
        assert index is first
        if not validating.is_set():
            validating.set()
            assert queued.wait(5)
            return first
        return second

    check = Mock(side_effect=validate)
    monkeypatch.setattr(snapshot, "_validate", check)
    monkeypatch.setattr(snapshot._ready, "wait_for", register)
    with ThreadPoolExecutor(max_workers=4) as pool:
        leader = pool.submit(snapshot.current)
        assert validating.wait(5)
        readers = [pool.submit(snapshot.current) for _ in range(3)]
        assert leader.result() is first
        assert all(reader.result() is second for reader in readers)
    assert check.call_count == 2


def test_busy_and_failed_builder_fall_back_and_allow_retry(monkeypatch):
    monkeypatch.setenv("EBL_SEARCH_SNAPSHOTS", "1")
    snapshot = SearchSnapshot(Mock(), build_fragment_index)
    thread = Mock()
    monkeypatch.setattr("ebl.common.query.search_snapshot.Thread", thread)
    with snapshot._lock:
        assert snapshot.current() is None
        thread.assert_not_called()
    thread.return_value.start.side_effect = RuntimeError("thread unavailable")
    assert snapshot.current() is None
    assert not snapshot._building
    assert snapshot.current() is None
    thread.assert_called_once()
    snapshot._retry_after = 0
    assert snapshot.current() is None
    assert thread.call_count == 2

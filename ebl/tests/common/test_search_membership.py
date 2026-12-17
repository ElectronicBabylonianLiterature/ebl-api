from unittest.mock import Mock

import pytest
from pymongo.write_concern import WriteConcern

import ebl.app
from ebl.common.query.search_snapshot import SearchSnapshot
from ebl.corpus.infrastructure.corpus_position_index import corpus_page
from ebl.corpus.infrastructure.corpus_search_aggregations import CorpusPatternMatcher
from ebl.corpus.infrastructure.mongo_text_repository import MongoTextRepository
from ebl.fragmentarium.infrastructure.canonical_signs import QUERY_COLLATION
from ebl.fragmentarium.infrastructure.fragment_pattern_matcher import PatternMatcher
from ebl.fragmentarium.infrastructure.fragment_position_index import (
    build_fragment_index,
    fragment_page,
)
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.transliteration.domain.transliteration_query import Step

pytest_plugins = ("ebl.tests.bootstrap_fixtures",)
PATTERN = ((Step("sign", "A"),),)


@pytest.mark.parametrize("enabled", [False, True])
def test_warm_only_in_serving_workers(bootstrap_environment, monkeypatch, enabled):
    monkeypatch.setenv("EBL_SEARCH_SNAPSHOTS", "1" if enabled else "0")
    monkeypatch.setattr(ebl.app.sentry_sdk, "init", Mock())
    thread = Mock()
    monkeypatch.setattr("ebl.common.query.search_snapshot.Thread", thread)
    ebl.app.create_context()
    thread.assert_not_called()
    ebl.app.get_app()
    assert thread.return_value.start.call_count == (2 if enabled else 0)
    if enabled:
        assert {
            call.kwargs["target"].__self__._source.name
            for call in thread.call_args_list
        } == {"fragments", "chapters"}


@pytest.fixture
def replica(database, monkeypatch):
    if not database.command("hello").get("setName"):
        pytest.skip("Change streams require a replica set")
    monkeypatch.setenv("EBL_SEARCH_SNAPSHOTS", "1")
    return database.with_options(write_concern=WriteConcern("majority"))


def fragment(key, rank, period=1, signs="A", private=False):
    return {
        "_id": key,
        "museumNumber": {"number": key},
        "script": {"sortKey": period},
        "_sortKey": rank,
        "authorizedScopes": ["private"] if private else [],
        "text": {"lines": [{"type": "TextLine"} for _ in signs.split("\n")]},
        "signs": signs,
    }


def chapter(key, name, signs="A"):
    return {
        "_id": key,
        "name": name,
        "textId": {"genre": "L", "category": 1, "index": 1},
        "stage": "Old Babylonian",
        "manuscripts": [{"id": 1}],
        "signs": [signs],
        "lines": [
            {
                "variants": [
                    {"manuscripts": [{"manuscriptId": 1, "line": {"type": "TextLine"}}]}
                ]
            }
            for _ in signs.split("\n")
        ],
    }


def check_pages(source, index, *, corpus=False):
    for offset in range(5):
        query = {"limit": 2, "offset": offset, "transliteration": PATTERN}
        matcher = (
            CorpusPatternMatcher(query) if corpus else PatternMatcher(query, Mock())
        )
        expected = next(
            source.aggregate(matcher.build_pipeline(), collation=QUERY_COLLATION)
        )
        page = corpus_page if corpus else fragment_page
        assert page(index, PATTERN, query) == expected


@pytest.mark.parametrize("corpus", [False, True])
def test_membership_tracks_mongo_without_rebuilding(replica, corpus):
    if corpus:
        source = replica.chapters
        repo = MongoTextRepository
        initial = [chapter("x", "Tablet 2"), chapter("y", "Tablet 10")]
        added = [chapter("a", "Tablet 1"), chapter("b", "Tablet 3")]
        replacement = chapter("x", "Tablet 20")
        edited = {"signs": ["A\nA"], "lines": chapter("a", "Tablet 1", "A\nA")["lines"]}
    else:
        source = replica.fragments
        repo = MongoFragmentRepository
        initial = [fragment("X.1", 2), fragment("X.10", 2)]
        added = [
            fragment("X.01", 2),
            fragment("X.2", 99, 0.5),
            fragment("hidden", 0, private=True),
        ]
        replacement = fragment("X.1", None, None)
        edited = {
            "signs": "A\nA",
            "text.lines": fragment("X.01", 2, signs="A\nA")["text"]["lines"],
        }

    source.insert_many(initial)
    workers = [repo(replica, Mock())._positions for _ in range(2)]
    try:
        for worker in workers:
            worker._warm()
        originals = [worker.current() for worker in workers]

        def verify():
            for worker, original in zip(workers, originals, strict=True):
                current = worker.current()
                assert current is not None and current.documents is original.documents
                check_pages(source, current, corpus=corpus)
                assert len(original.order) == 2
                page = corpus_page if corpus else fragment_page
                assert page(original, PATTERN, {"limit": 5})["matchCountTotal"] == 2

        source.insert_many(added)
        verify()
        # Edit a member of the new patch, keeping its sibling.
        source.update_one({"_id": added[0]["_id"]}, {"$set": edited})
        verify()
        source.delete_one({"_id": initial[0]["_id"]})
        source.insert_one(replacement)
        verify()
        source.delete_many({"_id": {"$in": [initial[1]["_id"], added[0]["_id"]]}})
        verify()
        source.delete_many({})
        verify()
        source.insert_many(initial)
        verify()
    finally:
        for worker in workers:
            worker._discard()


def test_mixed_legacy_sort_keys_keep_mongo_order(replica):
    source = replica.fragments
    source.insert_many(
        [fragment("X.9", 1, "14"), fragment("X.1", 2, 15), fragment("X.3", 4, "")]
    )
    snapshot = MongoFragmentRepository(replica, Mock())._positions
    try:
        snapshot._warm()
        source.insert_many([fragment("X.2", 4, "2"), fragment("X.8", 1, "014")])
        index = snapshot.current()
        assert index is not None
        check_pages(source, index)
    finally:
        snapshot._discard()


def test_visibility_and_inserts_during_startup(replica):
    source = replica.fragments
    source.insert_one(fragment("base", 0))

    def build(collection, keys=None):
        index = build_fragment_index(collection, keys)
        if keys is None:
            source.delete_one({"_id": "base"})
            source.insert_many(
                [fragment("public", 1), fragment("private", 2, private=True)]
            )
        return index

    snapshot = SearchSnapshot(
        source,
        build,
        indexed_fields=frozenset({"signs", "text"}),
        editable_fields=frozenset({"signs", "text"}),
    )
    try:
        snapshot._warm()
        index = snapshot.current()
        assert index is not None and set(index.order) == {"public"}
        check_pages(source, index)
    finally:
        snapshot._discard()


def test_oversized_batch_rebuilds_instead_of_publishing_partial_results(
    replica, monkeypatch
):
    snapshot = MongoFragmentRepository(replica, Mock())._positions
    thread = Mock()
    monkeypatch.setattr("ebl.common.query.search_snapshot.Thread", thread)
    replica.fragments.insert_one(fragment("base", 0))
    snapshot._warm()
    assert snapshot.current() is not None
    replica.fragments.insert_many([fragment(str(i), i) for i in range(17)])
    assert snapshot.current() is None
    thread.return_value.start.assert_called_once()
    assert snapshot._index is None

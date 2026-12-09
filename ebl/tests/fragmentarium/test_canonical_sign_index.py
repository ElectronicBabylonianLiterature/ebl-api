import attr
import pytest
from pymongo.errors import WriteError

from ebl.common.domain.scopes import Scope
from ebl.fragmentarium.infrastructure.canonical_signs import (
    CODES,
    FIELD,
    INDEX,
    QUERY_COLLATION,
    REVISION,
    VERSION,
    candidate_stages,
    canonical_fields,
    stored_with_signs,
)
from ebl.io.fragments.canonical_index import backfill, publication, set_guard
from ebl.tests.factories.fragment import TransliteratedFragmentFactory


PATTERN = r"(?<![^|\s])(\S+\/)*ABZ13(?![^\s\/])"


def create_index(collection):
    collection.create_index(CODES, name=INDEX, collation=QUERY_COLLATION)


def test_backfill_rejects_stale_publication_and_repairs_missing_fields(database):
    collection = database.fragments
    collection.insert_many(
        [
            {"_id": "a", "signs": "ABZ13"},
            {"_id": "b", "signs": "ABZ143"},
            {"_id": "c", "signs": ["ABZ13"]},
            {"_id": "d"},
        ]
    )
    old = collection.find_one({"_id": "a"})
    assert list(backfill(collection, limit=1))[-1]["needsBackfill"] == 1
    assert FIELD not in collection.find_one({"_id": "a"})
    collection.update_one({"_id": "a"}, {"$set": stored_with_signs({"signs": "ABZ9"})})
    result = collection.bulk_write([publication(old, canonical_fields("ABZ13"))])
    assert result.matched_count == 0
    assert collection.find_one({"_id": "a"})[FIELD]["codes"] == ["ABZ9"]

    first = list(backfill(collection, apply=True, limit=2, batch_size=1))[-1]
    assert first["current"] == first["published"] == 1
    rest = list(backfill(collection, apply=True, after=first["after"]))[-1]
    assert rest["published"] == rest["malformed"] == 1
    assert list(backfill(collection, apply=True))[-1] == {
        "scanned": 4,
        "current": 3,
        "malformed": 1,
        "after": "d",
    }
    collection.update_one({"_id": "a"}, {"$unset": {CODES: ""}})
    collection.update_one({"_id": "b"}, {"$set": {f"{FIELD}.version": VERSION + 1}})
    repaired = list(backfill(collection, apply=True))[-1]
    assert repaired["published"] == repaired["incompatible"] == 1
    assert collection.find_one({"_id": "a"})[FIELD]["codes"] == ["ABZ9"]


def test_reconciliation_blocks_incomplete_data_and_validates_direct_writes(
    database, monkeypatch
):
    collection = database.fragments
    collection.insert_one({"_id": "a", "signs": "X|ABZ13/ABZ14\nABZ13"})
    create_index(collection)
    set_guard(collection, ready=False)
    monkeypatch.setenv("EBL_CANONICAL_SIGN_READS", "ABZ13")
    assert candidate_stages(collection, [PATTERN]) == []
    with pytest.raises(ValueError, match="Incomplete coverage"):
        set_guard(collection, ready=True)
    list(backfill(collection, apply=True))
    set_guard(collection, ready=True)
    assert candidate_stages(collection, [PATTERN]) == [{"$match": {CODES: "ABZ13"}}]
    assert candidate_stages(collection, [PATTERN + ".*"]) == []
    assert candidate_stages(collection, [PATTERN, PATTERN]) == []
    for update in (
        {"$set": {"signs": "ABZ111"}},
        {"$unset": {FIELD: ""}},
        {"$set": {CODES: []}},
        {"$set": {REVISION: "stale"}},
        {"$set": {f"{FIELD}.version": VERSION + 1}},
    ):
        with pytest.raises(WriteError) as error:
            collection.update_one({"_id": "a"}, update)
        assert error.value.code == 121
    with pytest.raises(WriteError):
        collection.insert_one({"signs": "ABZ13"})
    collection.drop_index(INDEX)
    assert candidate_stages(collection, [PATTERN]) == []


def test_guarded_repository_queries_follow_live_edits_and_restrictions(
    database,
    fragment_repository,
    monkeypatch,
):
    collection = database.fragments
    fragment = TransliteratedFragmentFactory.build(signs="ABZ10", authorized_scopes=())
    fragment_repository.create(fragment)
    create_index(collection)
    set_guard(collection, ready=False)
    set_guard(collection, ready=True)
    query = {"transliteration": [PATTERN], "limit": 1, "offset": 0}

    def parity(expected, scopes=()):
        monkeypatch.delenv("EBL_CANONICAL_SIGN_READS", raising=False)
        authoritative = fragment_repository.query(query, scopes)
        monkeypatch.setenv("EBL_CANONICAL_SIGN_READS", "ABZ13")
        actual = fragment_repository.query(query, scopes)
        assert actual == authoritative
        assert actual.total_documents == expected

    parity(0)
    matched = attr.evolve(fragment, signs="ABZ10/ABZ13")
    fragment_repository.update_fields(("notes", "transliteration"), matched)
    parity(1)
    restricted = attr.evolve(
        matched, authorized_scopes=(Scope.READ_SIPPARLIBRARY_FRAGMENTS,)
    )
    fragment_repository.update_field("authorized_scopes", restricted)
    parity(0)
    parity(1, (Scope.READ_SIPPARLIBRARY_FRAGMENTS,))
    new = TransliteratedFragmentFactory.build(signs="ABZ13", authorized_scopes=())
    fragment_repository.create_many([new])
    parity(1)

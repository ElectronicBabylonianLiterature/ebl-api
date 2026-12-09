from functools import partial
from typing import Sequence

import attr
import pytest
from pymongo import ReadPreference
from pymongo.collection import Collection
from pymongo.database import Database
from pymongo.errors import WriteError
from pymongo.read_preferences import Nearest, SecondaryPreferred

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
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.io.fragments.canonical_index import backfill, publication, set_guard
from ebl.provenance.application.provenance_service import ProvenanceService
from ebl.tests.factories.fragment import TransliteratedFragmentFactory

PATTERN = r"(?<![^|\s])(\S+\/)*ABZ13(?![^\s\/])"


def create_index(collection: Collection) -> None:
    collection.create_index(CODES, name=INDEX, collation=QUERY_COLLATION)


def test_backfill_rejects_stale_publication_and_repairs_missing_fields(
    database: Database,
) -> None:
    collection = database.fragments
    collection.insert_many(
        [
            {"_id": "a", "signs": "ABZ13"},
            {"_id": "b", "signs": "ABZ143"},
            {"_id": "c", "signs": ["ABZ13"]},
            {"_id": "d"},
        ]
    )
    inspected_document = collection.find_one({"_id": "a"})
    assert inspected_document is not None
    assert list(backfill(collection, limit=1))[-1]["needsBackfill"] == 1
    assert FIELD not in next(collection.find({"_id": "a"}))
    collection.update_one({"_id": "a"}, {"$set": stored_with_signs({"signs": "ABZ9"})})
    result = collection.bulk_write(
        [publication(inspected_document, canonical_fields("ABZ13"))]
    )
    assert result.matched_count == 0
    assert next(collection.find({"_id": "a"}))[FIELD]["codes"] == ["ABZ9"]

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
    assert next(collection.find({"_id": "a"}))[FIELD]["codes"] == ["ABZ9"]


def test_reconciliation_blocks_incomplete_data_and_validates_direct_writes(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    update: dict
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
    collection.update_one({"_id": "a"}, {"$set": {"signs": "ABZ14 ABZ13"}})
    with pytest.raises(ValueError, match="Incomplete coverage"):
        set_guard(collection, ready=True)
    assert candidate_stages(collection, [PATTERN]) == []
    list(backfill(collection, apply=True))
    set_guard(collection, ready=True)
    collection.drop_index(INDEX)
    assert candidate_stages(collection, [PATTERN]) == []


def test_guarded_repository_queries_follow_live_edits_and_restrictions(
    database: Database,
    fragment_repository: MongoFragmentRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    collection = database.fragments
    fragment = TransliteratedFragmentFactory.build(signs="ABZ10", authorized_scopes=())
    fragment_repository.create(fragment)
    create_index(collection)
    set_guard(collection, ready=False)
    set_guard(collection, ready=True)
    query = {"transliteration": [PATTERN], "limit": 1, "offset": 0}

    def parity(expected: int, scopes: Sequence[Scope] = ()) -> None:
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


def test_empty_collection_and_duplicate_publication(database: Database) -> None:
    collection = database.create_collection("fragments")
    assert list(backfill(collection)) == [{"scanned": 0, "after": None}]
    create_index(collection)
    set_guard(collection, ready=False)
    set_guard(collection, ready=True)
    legacy = database.legacy
    row = {"_id": "a", "signs": "ABZ13"}
    legacy.insert_one(row)
    write = publication(row, canonical_fields(row["signs"]))
    assert legacy.bulk_write([write]).matched_count == 1
    assert legacy.bulk_write([write]).matched_count == 0


def test_unrelated_validator_is_preserved(database: Database) -> None:
    validator = {"museumNumber": {"$type": "object"}}
    collection = database.create_collection("fragments", validator=validator)
    with pytest.raises(ValueError, match="unrelated"):
        set_guard(collection, ready=False)
    assert collection.options()["validator"] == validator


def test_aborted_transaction_restores_source_and_candidates(
    transactional_database: Database,
    seeded_provenance_service: ProvenanceService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    collection = transactional_database.fragments
    repository = MongoFragmentRepository(
        transactional_database, seeded_provenance_service
    )
    fragment = TransliteratedFragmentFactory.build(signs="ABZ10")
    identifier = repository.create(fragment)
    before = collection.find_one({"_id": identifier})
    assert before is not None
    create_index(collection)
    set_guard(collection, ready=False)
    set_guard(collection, ready=True)
    with transactional_database.client.start_session() as session:
        monkeypatch.setattr(
            repository._fragments,
            "update_one",
            partial(repository._fragments.update_one, session=session),
        )
        session.start_transaction()
        repository.update_field("transliteration", attr.evolve(fragment, signs="ABZ13"))
        updated = collection.find_one({"_id": identifier}, session=session)
        assert updated is not None
        assert updated["signs"] == "ABZ13"
        assert updated[FIELD]["codes"] == ["ABZ13"]
        assert updated[REVISION] != before[REVISION]
        session.abort_transaction()
    assert collection.find_one({"_id": identifier}) == before


@pytest.mark.parametrize(
    "preference", [ReadPreference.SECONDARY_PREFERRED, ReadPreference.NEAREST]
)
def test_nonprimary_readers_fall_back_and_cannot_publish_readiness(
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
    preference: SecondaryPreferred | Nearest,
) -> None:
    collection = database.create_collection("fragments")
    create_index(collection)
    set_guard(collection, ready=False)
    other = collection.with_options(read_preference=preference)
    with pytest.raises(ValueError, match="primary reads"):
        set_guard(other, ready=True)
    with pytest.raises(ValueError, match="primary reads"):
        list(backfill(other, apply=True))
    monkeypatch.setenv("EBL_CANONICAL_SIGN_READS", "ABZ13")
    assert candidate_stages(collection, [PATTERN]) == []
    set_guard(collection, ready=True)
    assert candidate_stages(collection, [PATTERN]) == [{"$match": {CODES: "ABZ13"}}]
    assert candidate_stages(other, [PATTERN]) == []


def test_reconciliation_repairs_boolean_version_before_publication(
    database: Database,
) -> None:
    collection = database.fragments
    collection.insert_one(stored_with_signs({"_id": "a", "signs": "ABZ13"}))
    collection.update_one({"_id": "a"}, {"$set": {f"{FIELD}.version": True}})
    create_index(collection)
    set_guard(collection, ready=False)
    assert list(backfill(collection))[-1]["needsBackfill"] == 1
    with pytest.raises(ValueError, match="Incomplete coverage"):
        set_guard(collection, ready=True)
    assert list(backfill(collection, apply=True))[-1]["published"] == 1
    set_guard(collection, ready=True)
    assert (
        collection.update_one(
            {"_id": "a"}, {"$set": {"notes": "updated"}}
        ).modified_count
        == 1
    )

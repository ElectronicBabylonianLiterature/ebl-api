import pytest
from bson.code import Code
from bson.decimal128 import Decimal128
from pymongo.database import Database

from ebl.fragmentarium.infrastructure.canonical_signs import (
    CODES,
    FIELD,
    INDEX,
    QUERY_COLLATION,
    REVISION,
    VERSION,
    has_write_guard,
    stored_with_signs,
)
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.io.fragments.canonical_index import backfill, set_guard
from ebl.tests.factories.fragment import FragmentFactory


def test_javascript_source_blocks_publication(database: Database) -> None:
    collection = database.fragments
    document = {"_id": "legacy", "signs": Code("ABZ13")}
    collection.insert_one(document)
    with pytest.raises(ValueError, match="BSON string"):
        stored_with_signs(document)
    assert list(backfill(collection, apply=True)) == [
        {"scanned": 1, "malformed": 1, "after": "legacy"}
    ]
    assert collection.find_one() == document
    collection.create_index(CODES, name=INDEX, collation=QUERY_COLLATION)
    set_guard(collection, ready=False)
    with pytest.raises(ValueError, match="Incomplete coverage"):
        set_guard(collection, ready=True)
    assert has_write_guard(collection.options(), ready=False)


@pytest.mark.parametrize(
    "version", [VERSION + 1, float(VERSION + 1), Decimal128(f"{VERSION + 1}.0")]
)
def test_backfill_preserves_newer_numeric_versions(
    database: Database, version: object
) -> None:
    document = {"_id": "future", "signs": "ABZ13", FIELD: {"version": version}}
    database.fragments.insert_one(document)
    assert list(backfill(database.fragments, apply=True)) == [
        {"scanned": 1, "incompatible": 1, "after": "future"}
    ]
    assert database.fragments.find_one() == document


def test_public_export_excludes_canonical_metadata_and_restricted_fragments(
    database: Database, fragment_repository: MongoFragmentRepository
) -> None:
    public = {
        "_id": "public",
        "signs": "ABZ13",
        "text": {"lines": [{"type": "TextLine"}]},
    }
    restricted = {
        **public,
        "_id": "restricted",
        "authorizedScopes": ["read:restricted"],
    }
    database.fragments.insert_many(
        [stored_with_signs(public), stored_with_signs(restricted)]
    )
    exported = fragment_repository.retrieve_transliterated_fragments(0)
    assert list(exported) == [public]
    assert FIELD not in exported[0] and REVISION not in exported[0]
    assert fragment_repository.count_transliterated_fragments(only_authorized=True) == 1


def test_empty_partial_update_preserves_unordered_legacy_fragment(
    database: Database, fragment_repository: MongoFragmentRepository
) -> None:
    fragment = FragmentFactory.build()
    fragment_repository.create(fragment)
    before = database.fragments.find_one()
    fragment_repository.update_fields([], fragment)
    assert database.fragments.find_one() == before
    pager = fragment_repository.query_next_and_previous_fragment(fragment.number)
    assert pager.previous == pager.next == fragment.number


def test_backfill_replaces_version_one_code_sets_with_line_postings(
    database: Database,
) -> None:
    collection = database.fragments
    collection.insert_one(
        {
            "_id": "legacy",
            "signs": "ABZ366/ABZ14 ABZ366\nABZ14",
            FIELD: {"version": 1, "codes": ["ABZ14", "ABZ366"]},
        }
    )
    progress = list(backfill(collection, apply=True))[-1]
    assert progress["published"] == 1
    updated = collection.find_one({"_id": "legacy"})
    assert updated is not None
    assert updated[FIELD]["version"] == VERSION
    assert updated[FIELD]["codes"] == ["ABZ14", "ABZ366"]
    assert updated[FIELD]["lineNumbers"] == [[0, 1], [0]]
    assert list(backfill(collection))[-1]["current"] == 1

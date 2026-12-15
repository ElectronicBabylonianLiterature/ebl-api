import json
import runpy
import sys
from contextlib import nullcontext, redirect_stdout
from io import StringIO
from unittest.mock import Mock

import pymongo
import pytest
from pymongo.collation import Collation
from pymongo.database import Database

from ebl.fragmentarium.infrastructure.canonical_signs import (
    CODES,
    INDEX,
    QUERY_COLLATION,
    canonical_fields,
    has_write_guard,
    write_validator,
)
from ebl.io.fragments import canonical_index
from ebl.io.fragments.canonical_index import (
    ScanOptions,
    backfill,
    publication,
    remove_guard,
    set_guard,
)


def test_empty_collection_and_duplicate_publication(database: Database) -> None:
    collection = database.create_collection("fragments")
    assert list(backfill(collection)) == [{"scanned": 0, "after": None}]
    collection.create_index(CODES, name=INDEX, collation=QUERY_COLLATION)
    set_guard(collection, ready=False)
    set_guard(collection, ready=True)
    legacy = database.legacy
    row = {"_id": "a", "signs": "ABZ13"}
    legacy.insert_one(row)
    write = publication(row, canonical_fields(row["signs"]))
    assert legacy.bulk_write([write]).matched_count == 1
    assert legacy.bulk_write([write]).matched_count == 0


def test_maintenance_cli_reconciles_using_requested_database_and_checkpoint(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    collection = database.create_collection("fragments")
    collection.insert_many([{"_id": "a", "signs": "ABZ13"}, {"_id": "b"}])
    client = Mock(return_value=nullcontext(database.client))
    monkeypatch.setattr(pymongo, "MongoClient", client)
    monkeypatch.setenv("MONGODB_URI", "mongodb://maintenance.invalid")
    monkeypatch.setenv("MONGODB_DB", database.name)

    def run(*arguments: str) -> str:
        monkeypatch.setattr(sys, "argv", ["canonical_index", *arguments])
        output = StringIO()
        with redirect_stdout(output):
            runpy.run_path(canonical_index.__file__, run_name="__main__")
        client.assert_called_with("mongodb://maintenance.invalid")
        return output.getvalue().strip()

    assert json.loads(run("inspect", "--limit", "1"))["needsBackfill"] == 1
    assert json.loads(run("backfill", "--limit", "1"))["after"] == "a"
    assert json.loads(run("backfill", "--after", '"a"'))["published"] == 1
    assert run("create-index") == INDEX
    run("prepare")
    assert has_write_guard(collection.options(), ready=False)
    run("reconcile")
    assert has_write_guard(collection.options(), ready=True)
    run("remove-guard")
    assert not collection.options().get("validator")
    result = collection.update_one({"_id": "a"}, {"$set": {"signs": "ABZ7"}})
    assert result.matched_count == 1
    run("remove-guard")


def test_rollback_removes_only_owned_validators(database: Database) -> None:
    collection = database.create_collection("fragments")
    set_guard(collection, ready=False)
    remove_guard(collection)
    assert not collection.options().get("validator")

    similar = write_validator(True)
    similar["$expr"]["$and"][1]["$literal"] = 1
    for validator in ({"unrelated": {"$exists": True}}, similar):
        database.command("collMod", collection.name, validator=validator)
        with pytest.raises(ValueError, match="unrelated"):
            remove_guard(collection)
        assert collection.options()["validator"] == validator


def test_maintenance_rejects_invalid_batch_size_and_unprepared_collections(
    database: Database,
) -> None:
    collection = database.create_collection("fragments")
    with pytest.raises(ValueError, match="batch size"):
        list(backfill(collection, options=ScanOptions(batch_size=0)))
    with pytest.raises(ValueError, match="Prepare the write guard"):
        set_guard(collection, ready=True)
    set_guard(collection, ready=False)
    with pytest.raises(ValueError, match="compatible canonical index"):
        set_guard(collection, ready=True)
    assert has_write_guard(collection.options(), ready=False)
    collated = database.create_collection("collated", collation=Collation("en"))
    with pytest.raises(ValueError, match="simple default collation"):
        set_guard(collated, ready=False)

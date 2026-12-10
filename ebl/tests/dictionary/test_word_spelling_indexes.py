import runpy
from contextlib import redirect_stdout
from io import StringIO
from typing import Any
from unittest.mock import MagicMock

import pytest

from bson.codec_options import CodecOptions
from pymongo.database import Database

from ebl.dictionary.infrastructure import word_spelling_indexes
from ebl.dictionary.infrastructure.word_repository import MongoWordRepository
from ebl.dictionary.infrastructure.word_spelling_indexes import (
    SPELLING_COLLATION,
    SPELLING_INDEXES,
    create_spelling_indexes,
    spelling_query,
)


def test_spelling_indexes_are_explicit_and_idempotent(database: Database) -> None:
    database.words.insert_one({"_id": "A I", "lemma": ["A"], "homonym": "I"})
    assert not set(SPELLING_INDEXES).intersection(database.words.index_information())
    assert create_spelling_indexes(database) == list(SPELLING_INDEXES)
    indexes = database.words.index_information()
    for name, field in SPELLING_INDEXES.items():
        assert indexes[name]["key"] == [("homonym", 1), (field, 1)]
        assert not indexes[name].get("unique", False)
        for option, value in SPELLING_COLLATION.items():
            assert indexes[name]["collation"][option] == value
    assert create_spelling_indexes(database) == list(SPELLING_INDEXES)


def test_spelling_index_rollout_reuses_compatible_existing_index(
    database: Database,
) -> None:
    name = database.words.create_index(
        [("homonym", 1), ("lemma", 1)],
        name="existing_collated_lemma",
        collation=SPELLING_COLLATION,
    )
    assert create_spelling_indexes(database) == [
        name,
        "word_homonym_legacy_spelling",
    ]
    assert "word_homonym_lemma_spelling" not in database.words.index_information()


def test_spelling_index_rollout_does_not_reuse_incompatible_collation(
    database: Database,
) -> None:
    incompatible_name = database.words.create_index(
        [("homonym", 1), ("lemma", 1)],
        name="numeric_lemma",
        collation={**SPELLING_COLLATION, "numericOrdering": True},
    )
    assert create_spelling_indexes(database) == list(SPELLING_INDEXES)
    assert incompatible_name in database.words.index_information()


def test_spelling_indexes_preserve_lookup_results(database: Database) -> None:
    words = database.words
    words.insert_many(
        [
            {"_id": "current I", "lemma": ["Sîn"], "homonym": "I"},
            {
                "_id": "legacy I",
                "lemma": ["Renamed"],
                "legacyLemma": "Sîn",
                "homonym": "I",
            },
            {"_id": "other II", "lemma": ["Sîn"], "homonym": "II"},
        ]
    )
    query = spelling_query("Sîn", "I")
    expected = {"current I", "legacy I"}
    assert {
        word["_id"] for word in words.find(query, collation=SPELLING_COLLATION)
    } == expected
    create_spelling_indexes(database)
    assert {
        word["_id"] for word in words.find(query, collation=SPELLING_COLLATION)
    } == expected


def test_spelling_lookup_ignores_malformed_lemma_components(database: Database) -> None:
    words = database.words
    words.insert_many(
        [
            {"_id": "valid I", "lemma": ["A B", "C"], "homonym": "I"},
            {"_id": "malformed I", "lemma": ["A B", 42, "C"], "homonym": "I"},
            {"_id": "scalar I", "lemma": "A B", "homonym": "I"},
        ]
    )
    matching = words.find(spelling_query("A B C", "I"), collation=SPELLING_COLLATION)
    assert [word["_id"] for word in matching] == ["valid I"]


def _index_scans(value: Any) -> set[str]:
    if isinstance(value, dict):
        scans = {value["indexName"]} if value.get("stage") == "IXSCAN" else set()
        return scans.union(*(_index_scans(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(_index_scans(item) for item in value))
    return set()


@pytest.mark.parametrize("spelling", ["absent", "absent spelling"])
def test_spelling_query_can_use_both_collated_indexes(
    database: Database, spelling: str
) -> None:
    database.words.insert_many(
        [
            {
                "_id": f"word {i}",
                "lemma": [f"word {i}"],
                "legacyLemma": f"old {i}",
                "homonym": "I",
            }
            for i in range(500)
        ]
    )
    create_spelling_indexes(database)
    codec_options: CodecOptions[dict[str, Any]] = CodecOptions(
        unicode_decode_error_handler="replace"
    )
    plan = database.command(
        "explain",
        {
            "find": "words",
            "filter": spelling_query(spelling, "I"),
            "collation": SPELLING_COLLATION,
            "projection": {"_id": 1},
        },
        verbosity="executionStats",
        codec_options=codec_options,
    )
    assert set(SPELLING_INDEXES).issubset(
        _index_scans(plan["queryPlanner"]["winningPlan"])
    )
    assert plan["executionStats"]["totalDocsExamined"] == 0


def test_autocomplete_keeps_current_matches_before_legacy_only(
    database: Database,
) -> None:
    database.words.insert_many(
        [
            {"_id": "legacy I", "lemma": ["New"], "legacyLemma": "Old", "forms": []},
            {"_id": "current I", "lemma": ["Old-longer"], "forms": []},
            {"_id": "form I", "lemma": ["Word"], "forms": [{"lemma": ["Old"]}]},
            {"_id": "both I", "lemma": ["Old"], "legacyLemma": "Old", "forms": []},
            {"_id": "unrelated I", "lemma": ["Other"], "forms": []},
        ]
    )
    repository = MongoWordRepository(database)
    found = repository.query_by_lemma_prefix("Old")
    assert [word["_id"] for word in found] == [
        "both I",
        "form I",
        "current I",
        "legacy I",
    ]
    assert all("legacyOnly" not in word and "lemmaLength" not in word for word in found)
    assert repository.query_by_lemma_prefix("absent") == []


def test_autocomplete_ignores_unrelated_non_string_legacy_lemma(
    database: Database,
) -> None:
    database.words.insert_many(
        [
            {
                "_id": "Historical I",
                "lemma": ["Historical"],
                "legacyLemma": 42,
                "forms": [],
            },
            {"_id": "Ordinary I", "lemma": ["Ordinary"], "forms": []},
        ]
    )

    found = MongoWordRepository(database).query_by_lemma_prefix("Ordinary")

    assert [word["_id"] for word in found] == ["Ordinary I"]


@pytest.mark.parametrize("apply", [False, True])
def test_spelling_index_cli_respects_apply_flag(
    monkeypatch: pytest.MonkeyPatch,
    apply: bool,
) -> None:
    uri = "mongodb://dictionary-index-cli.invalid"
    database_name = "dictionary-index-cli"
    client_factory = MagicMock()
    client = client_factory.return_value.__enter__.return_value
    database = client.__getitem__.return_value
    words = database.words
    database.__getitem__.return_value = words
    words.index_information.return_value = {}
    words.create_index.side_effect = list(SPELLING_INDEXES)
    monkeypatch.setattr("pymongo.MongoClient", client_factory)
    monkeypatch.setenv("MONGODB_URI", uri)
    monkeypatch.setenv("MONGODB_DB", database_name)
    monkeypatch.setattr(
        "sys.argv", ["word_spelling_indexes"] + (["--apply"] if apply else [])
    )

    with StringIO() as stdout, redirect_stdout(stdout):
        runpy.run_path(word_spelling_indexes.__file__, run_name="__main__")
        output = stdout.getvalue()

    client_factory.assert_called_once_with(uri)
    client.__getitem__.assert_called_once_with(database_name)
    assert "Existing dictionary indexes:" in output
    if apply:
        assert [
            call.kwargs["name"] for call in words.create_index.call_args_list
        ] == list(SPELLING_INDEXES)
        assert "Spelling indexes:" in output
    else:
        words.create_index.assert_not_called()
        assert "Spelling indexes:" not in output

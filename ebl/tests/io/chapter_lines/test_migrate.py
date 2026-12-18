import logging
import runpy
import sys
from typing import List, Optional
from unittest.mock import MagicMock

import pytest
from pymongo.database import Database

from ebl.io.chapter_lines import migrate
from ebl.io.chapter_lines.backfill import PROGRESS_COLLECTION
from ebl.io.chapter_lines.documents import expected_line_documents
from ebl.io.chapter_lines.report import BackfillReport, VerificationReport
from ebl.tests.io.chapter_lines.support import (
    build_chapter_document,
    find_line_documents,
    insert_chapter,
)
from ebl.transliteration.infrastructure.collections import CHAPTER_LINES_COLLECTION


def use_database(monkeypatch: pytest.MonkeyPatch, database: Database) -> None:
    monkeypatch.setattr(migrate, "get_database", lambda: database)


def test_get_database(monkeypatch: pytest.MonkeyPatch) -> None:
    client = MagicMock()
    mongo_client = MagicMock(return_value=client)
    monkeypatch.setattr(migrate, "MongoClient", mongo_client)
    monkeypatch.setenv("MONGODB_URI", "mongodb://127.0.0.1:1")
    monkeypatch.setenv("MONGODB_DB", "ebl-migration")

    assert migrate.get_database() is client.get_database.return_value
    mongo_client.assert_called_once_with("mongodb://127.0.0.1:1")
    client.get_database.assert_called_once_with("ebl-migration")


@pytest.mark.parametrize("argv,apply", [([], False), (["--apply"], True)])
def test_parse_arguments(argv: Optional[List[str]], apply: bool) -> None:
    assert migrate.parse_arguments(argv).apply is apply


def test_main_refuses_standalone_server(
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    use_database(monkeypatch, database)
    if migrate.supports_transactions(database.client):
        monkeypatch.setattr(migrate, "supports_transactions", lambda client: False)
    insert_chapter(database, build_chapter_document("I", 1))

    assert migrate.main(["--apply"]) == migrate.STANDALONE_EXIT
    assert "Refusing to run" in caplog.text
    assert find_line_documents(database) == []


def test_main_dry_run_then_apply(
    transactional_database: Database,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    use_database(monkeypatch, transactional_database)
    chapter = build_chapter_document("I", 2)
    insert_chapter(transactional_database, chapter)
    existing = {**expected_line_documents(chapter)[0], "lineIndex": 7}
    transactional_database[CHAPTER_LINES_COLLECTION].insert_one(dict(existing))

    assert migrate.main([]) == 0
    assert find_line_documents(transactional_database) == [existing]
    assert "an --apply run replaces them" in caplog.text

    assert migrate.main(["--apply"]) == 0
    assert find_line_documents(transactional_database) == expected_line_documents(
        chapter
    )
    assert "progress marker removed" in caplog.text
    collections = transactional_database.list_collection_names()
    assert PROGRESS_COLLECTION not in collections
    assert len(transactional_database[CHAPTER_LINES_COLLECTION].index_information()) > 1


def test_apply_with_unreadable_chapter_keeps_progress(
    transactional_database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_database(monkeypatch, transactional_database)
    insert_chapter(transactional_database, build_chapter_document("I", 1))
    broken = build_chapter_document("II", 1)
    broken["lines"][0] = {"number": "not a line"}
    insert_chapter(transactional_database, broken)

    assert migrate.main(["--apply"]) == 1
    assert transactional_database[PROGRESS_COLLECTION].count_documents({}) == 1


def test_dry_run_fails_on_unreadable_chapter(
    transactional_database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_database(monkeypatch, transactional_database)
    chapter = build_chapter_document("I", 1)
    del chapter["lines"]
    insert_chapter(transactional_database, chapter)

    assert migrate.main([]) == 1


@pytest.mark.parametrize(
    "verification,succeeded",
    [
        (VerificationReport(), True),
        (VerificationReport(mismatched={"a": "b"}), True),
        (VerificationReport(unreadable={"a": "b"}), False),
        (VerificationReport(orphans=["a"]), False),
        (VerificationReport(interrupted="down"), False),
    ],
)
def test_dry_run_result(
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
    verification: VerificationReport,
    succeeded: bool,
) -> None:
    monkeypatch.setattr(migrate, "backfill", lambda *args: BackfillReport())
    monkeypatch.setattr(migrate, "verify", lambda *args: verification)
    assert migrate.migrate(database, False) is succeeded


@pytest.mark.parametrize(
    "backfill_report",
    [BackfillReport(failed={"a": "b"}), BackfillReport(vanished=1)],
)
def test_dry_run_fails_on_incomplete_backfill(
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
    backfill_report: BackfillReport,
) -> None:
    monkeypatch.setattr(migrate, "backfill", lambda *args: backfill_report)
    monkeypatch.setattr(migrate, "verify", lambda *args: VerificationReport())
    assert migrate.migrate(database, False) is False


def test_apply_fails_on_mismatch(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    database[PROGRESS_COLLECTION].insert_one({"_id": 1})
    assert (
        migrate.finish(
            database, True, BackfillReport(), VerificationReport(mismatched={"a": "b"})
        )
        is False
    )
    assert database[PROGRESS_COLLECTION].count_documents({}) == 1


def test_apply_unmarks_mismatched_chapters(database: Database) -> None:
    database[PROGRESS_COLLECTION].insert_many([{"_id": 1}, {"_id": 2}])
    verification = VerificationReport(mismatched={"a": "b"}, mismatched_ids=[1])

    assert migrate.finish(database, True, BackfillReport(), verification) is False
    assert list(database[PROGRESS_COLLECTION].find()) == [{"_id": 2}]


def test_runs_as_script(
    transactional_database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    address = transactional_database.client.address
    assert address is not None
    host, port = address
    monkeypatch.setenv("MONGODB_URI", f"mongodb://{host}:{port}/?directConnection=true")
    monkeypatch.setenv("MONGODB_DB", transactional_database.name)
    monkeypatch.setattr(sys, "argv", ["migrate"])
    insert_chapter(transactional_database, build_chapter_document("I", 1))

    with pytest.raises(SystemExit) as exited:
        runpy.run_path(migrate.__file__, run_name="__main__")

    assert exited.value.code == 0
    assert find_line_documents(transactional_database) == []

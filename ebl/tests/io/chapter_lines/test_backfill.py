from typing import Any, List

import pytest
from pymongo.database import Database
from pymongo.errors import AutoReconnect, OperationFailure

from ebl.io.chapter_lines.backfill import PROGRESS_COLLECTION, Backfill
from ebl.io.chapter_lines.documents import expected_line_documents
from ebl.io.chapter_lines.report import BackfillReport
from ebl.tests.io.chapter_lines.support import (
    build_chapter_document,
    find_line_documents,
    insert_chapter,
)
from ebl.transliteration.infrastructure.collections import (
    CHAPTER_LINES_COLLECTION,
    CHAPTERS_COLLECTION,
)


def run_backfill(database: Database, apply: bool) -> BackfillReport:
    return Backfill(database, BackfillReport()).run(apply)


def test_dry_run_counts_without_writing(transactional_database: Database) -> None:
    first = build_chapter_document("I", 2)
    insert_chapter(transactional_database, first)
    insert_chapter(transactional_database, build_chapter_document("II", 3))
    existing = {**expected_line_documents(first)[0], "lineIndex": 7}
    transactional_database[CHAPTER_LINES_COLLECTION].insert_one(dict(existing))

    report = run_backfill(transactional_database, False)

    assert (report.chapters, report.replaced, report.lines) == (2, 2, 5)
    assert find_line_documents(transactional_database) == [existing]
    assert PROGRESS_COLLECTION not in transactional_database.list_collection_names()


def test_apply_replaces_line_documents(transactional_database: Database) -> None:
    first = build_chapter_document("I", 2)
    second = build_chapter_document("II", 0)
    first_id = insert_chapter(transactional_database, first)
    second_id = insert_chapter(transactional_database, second)
    stale = {**expected_line_documents(first)[0], "lineIndex": 7}
    transactional_database[CHAPTER_LINES_COLLECTION].insert_one(stale)

    report = run_backfill(transactional_database, True)

    assert (report.replaced, report.lines, report.is_complete) == (2, 2, True)
    assert find_line_documents(transactional_database) == expected_line_documents(first)
    assert list(transactional_database[PROGRESS_COLLECTION].find()) == [
        {"_id": id_, "lines": lines}
        for id_, lines in sorted([(first_id, 2), (second_id, 0)])
    ]


def test_apply_resumes_after_progress(transactional_database: Database) -> None:
    done_id = insert_chapter(transactional_database, build_chapter_document("I", 1))
    insert_chapter(transactional_database, build_chapter_document("II", 1))
    transactional_database[PROGRESS_COLLECTION].insert_one({"_id": done_id})

    report = run_backfill(transactional_database, True)

    assert (report.chapters, report.already_done, report.replaced) == (2, 1, 1)
    assert [line["name"] for line in find_line_documents(transactional_database)] == [
        "II"
    ]


def test_apply_leaves_the_chapter_unchanged(
    transactional_database: Database,
) -> None:
    chapter = build_chapter_document("I", 2)
    chapter_id = insert_chapter(transactional_database, chapter)

    run_backfill(transactional_database, True)

    assert transactional_database[CHAPTERS_COLLECTION].find_one(
        {"_id": chapter_id}
    ) == {**chapter, "_id": chapter_id}


def test_edit_during_replace_is_not_overwritten(
    transactional_database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    chapter = build_chapter_document("I", 2)
    chapter_id = insert_chapter(transactional_database, chapter)
    edited = {**chapter, "lines": chapter["lines"][:1]}
    read_documents = Backfill._documents
    edits: List[Any] = []

    def documents_then_edit(self: Backfill, read: Any) -> Any:
        documents = read_documents(self, read)
        if not edits:
            edits.append(
                transactional_database[CHAPTERS_COLLECTION].update_one(
                    {"_id": chapter_id}, {"$set": {"lines": edited["lines"]}}
                )
            )
        return documents

    monkeypatch.setattr(Backfill, "_documents", documents_then_edit)
    report = run_backfill(transactional_database, True)

    assert (report.replaced, report.lines) == (1, 1)
    assert find_line_documents(transactional_database) == expected_line_documents(
        edited
    )


def test_forget(transactional_database: Database) -> None:
    progress = transactional_database[PROGRESS_COLLECTION]
    progress.insert_many([{"_id": 1}, {"_id": 2}])
    backfill = Backfill(transactional_database, BackfillReport())

    backfill.forget([])
    backfill.forget([1])

    assert list(progress.find()) == [{"_id": 2}]


def test_clear_progress(transactional_database: Database) -> None:
    transactional_database[PROGRESS_COLLECTION].insert_one({"_id": 1})
    Backfill(transactional_database, BackfillReport()).clear_progress()
    assert PROGRESS_COLLECTION not in transactional_database.list_collection_names()


@pytest.mark.parametrize("apply", [True, False])
def test_unreadable_chapter_is_left_alone(
    transactional_database: Database, apply: bool
) -> None:
    broken = build_chapter_document("I", 1)
    broken["lines"][0] = {"number": "not a line"}
    broken_id = insert_chapter(transactional_database, broken)
    existing = {
        **expected_line_documents(build_chapter_document("I", 1))[0],
        **{key: broken[key] for key in ("textId", "stage", "name")},
    }
    transactional_database[CHAPTER_LINES_COLLECTION].insert_one(dict(existing))
    insert_chapter(transactional_database, build_chapter_document("II", 1))

    report = run_backfill(transactional_database, apply)

    assert list(report.problems) == [str(broken_id)]
    assert report.problems[str(broken_id)].startswith(
        f"{broken_id} ({broken['textId']['genre']}"
    )
    assert "line 0 cannot be read" in report.problems[str(broken_id)]
    assert report.replaced == 1
    assert [
        line
        for line in find_line_documents(transactional_database)
        if line["name"] == "I"
    ] == [existing]


@pytest.mark.parametrize("method", ["done_ids", "chapter_ids"])
def test_initial_read_failure_interrupts(
    transactional_database: Database, monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    def fail(self: Backfill) -> Any:
        raise AutoReconnect("down")

    monkeypatch.setattr(Backfill, method, fail)
    report = run_backfill(transactional_database, True)

    assert (report.interrupted, report.chapters, report.is_complete) == (
        "AutoReconnect: down",
        0,
        False,
    )


class VanishingBackfill(Backfill):
    def chapter_ids(self) -> List[Any]:
        return [*super().chapter_ids(), "missing"]


@pytest.mark.parametrize("apply", [True, False])
def test_vanished_chapter(transactional_database: Database, apply: bool) -> None:
    insert_chapter(transactional_database, build_chapter_document("I", 1))

    report = VanishingBackfill(transactional_database, BackfillReport()).run(apply)

    assert (report.replaced, report.vanished, report.is_complete) == (1, 1, False)


def test_connection_failure_stops_the_run(
    transactional_database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    insert_chapter(transactional_database, build_chapter_document("I", 1))
    insert_chapter(transactional_database, build_chapter_document("II", 1))
    calls: List[Any] = []

    def fail(self: Backfill, chapter_id: Any) -> int:
        calls.append(chapter_id)
        raise AutoReconnect("down")

    monkeypatch.setattr(Backfill, "_replace", fail)
    report = run_backfill(transactional_database, True)

    assert report.interrupted == "AutoReconnect: down"
    assert len(calls) == 1


def test_write_failure_is_recorded_and_run_goes_on(
    transactional_database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = [
        insert_chapter(transactional_database, build_chapter_document(name, 1))
        for name in ("I", "II")
    ]

    def fail(self: Backfill, chapter_id: Any) -> int:
        raise OperationFailure("refused")

    monkeypatch.setattr(Backfill, "_replace", fail)
    report = run_backfill(transactional_database, True)

    assert report.failed == {str(id_): "OperationFailure: refused" for id_ in ids}
    assert report.interrupted is None

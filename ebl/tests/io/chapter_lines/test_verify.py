import pytest
from pymongo.database import Database
from pymongo.errors import OperationFailure

from ebl.io.chapter_lines.documents import chapter_label, expected_line_documents
from ebl.io.chapter_lines.report import VerificationReport
from ebl.io.chapter_lines.verify import Verification, describe_difference
from ebl.tests.io.chapter_lines.support import build_chapter_document, insert_chapter
from ebl.transliteration.infrastructure.collections import (
    CHAPTER_LINES_COLLECTION,
    CHAPTERS_COLLECTION,
)


def verify(database: Database) -> VerificationReport:
    return Verification(database, VerificationReport()).run()


def insert_lines(database: Database, documents: list) -> None:
    if documents:
        database[CHAPTER_LINES_COLLECTION].insert_many(
            [dict(document) for document in documents]
        )


@pytest.mark.parametrize(
    "expected,actual,description",
    [
        ([{"a": 1}], [], "0 line documents, expected 1"),
        ([{"a": 1}, {"a": 2}], [{"a": 1}, {"a": 3}], "line 1 differs"),
    ],
)
def test_describe_difference(expected, actual, description) -> None:
    assert describe_difference(expected, actual) == description


def test_matching_chapters(database: Database) -> None:
    chapter = build_chapter_document("I", 2)
    insert_chapter(database, chapter)
    insert_chapter(database, build_chapter_document("II", 0))
    insert_lines(database, expected_line_documents(chapter))

    report = verify(database)

    assert (report.chapters, report.matching, report.has_problems) == (2, 2, False)


def test_mismatched_chapters(database: Database) -> None:
    missing = build_chapter_document("I", 1)
    changed = build_chapter_document("II", 2)
    missing_id = insert_chapter(database, missing)
    changed_id = insert_chapter(database, changed)
    documents = expected_line_documents(changed)
    insert_lines(database, [documents[0], {**documents[1], "note": None}])

    report = verify(database)

    assert report.mismatched == {
        chapter_label({**missing, "_id": missing_id}): ("0 line documents, expected 1"),
        chapter_label({**changed, "_id": changed_id}): "line 1 differs",
    }


def test_unreadable_chapter(database: Database) -> None:
    chapter = build_chapter_document("I", 1)
    del chapter["lines"]
    chapter_id = insert_chapter(database, chapter)

    report = verify(database)

    assert report.unreadable == {
        chapter_label({**chapter, "_id": chapter_id}): "the chapter has no lines array"
    }


def test_orphaned_line_documents(database: Database) -> None:
    kept = build_chapter_document("I", 1)
    gone = build_chapter_document("II", 1)
    insert_chapter(database, kept)
    insert_lines(
        database, expected_line_documents(kept) + expected_line_documents(gone)
    )

    report = verify(database)

    text_id = gone["textId"]
    assert report.orphans == [
        f"{text_id['genre']} {text_id['category']} {text_id['index']} "
        f"{gone['stage']} II"
    ]


def test_database_error_interrupts(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args, **kwargs):
        raise OperationFailure("refused")

    monkeypatch.setattr(type(database[CHAPTERS_COLLECTION]), "find", fail)

    assert verify(database).interrupted == "OperationFailure: refused"

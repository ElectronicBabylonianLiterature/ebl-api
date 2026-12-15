from typing import Any, Dict, List, NoReturn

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


def insert_lines(database: Database, documents: List[Dict[str, Any]]) -> None:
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
def test_describe_difference(
    expected: List[Dict[str, Any]], actual: List[Dict[str, Any]], description: str
) -> None:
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
    assert report.mismatched_ids == [missing_id, changed_id]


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


@pytest.mark.parametrize("category", ["1", True, None])
def test_line_documents_whose_category_mongodb_does_not_match_are_orphans(
    database: Database, category: Any
) -> None:
    chapter = build_chapter_document("I", 1)
    chapter["textId"]["category"] = 1
    insert_chapter(database, chapter)
    lines = expected_line_documents(chapter)
    other = {**lines[0], "textId": {**lines[0]["textId"], "category": category}}
    insert_lines(database, [*lines, other])

    report = verify(database)

    assert report.matching == 1
    assert len(report.orphans) == 1
    assert report.has_problems is True


def test_line_documents_with_equal_float_category_are_not_orphans(
    database: Database,
) -> None:
    chapter = build_chapter_document("I", 1)
    chapter["textId"]["category"] = 1
    insert_chapter(database, chapter)
    line = expected_line_documents(chapter)[0]
    insert_lines(database, [{**line, "textId": {**line["textId"], "category": 1.0}}])

    report = verify(database)

    assert (report.matching, report.orphans) == (1, [])


def test_chapter_without_genre_is_not_orphaned(database: Database) -> None:
    chapter = build_chapter_document("I", 1)
    del chapter["textId"]["genre"]
    insert_chapter(database, chapter)
    insert_lines(database, expected_line_documents(chapter))

    report = verify(database)

    assert (report.matching, report.orphans, report.has_problems) == (1, [], False)


@pytest.mark.parametrize("text_id", ["L 1.1", {"genre": ["L"]}])
def test_malformed_chapter_id_is_unreadable(database: Database, text_id: Any) -> None:
    chapter = {**build_chapter_document("I", 1), "textId": text_id}
    chapter_id = insert_chapter(database, chapter)

    report = verify(database)

    label = chapter_label({**chapter, "_id": chapter_id})
    assert list(report.unreadable) == [label]
    assert report.unreadable[label].startswith("invalid chapter id")


def test_line_documents_with_invalid_chapter_id_are_orphans(
    database: Database,
) -> None:
    line = expected_line_documents(build_chapter_document("I", 1))[0]
    insert_lines(database, [{**line, "stage": "no stage"}])

    report = verify(database)

    assert len(report.orphans) == 1
    assert report.orphans[0].endswith("no stage I")


def test_database_error_interrupts(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: Any, **kwargs: Any) -> NoReturn:
        raise OperationFailure("refused")

    monkeypatch.setattr(type(database[CHAPTERS_COLLECTION]), "find", fail)

    assert verify(database).interrupted == "OperationFailure: refused"

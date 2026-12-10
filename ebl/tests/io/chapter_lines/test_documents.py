from typing import Any

import pytest

from ebl.io.chapter_lines.documents import (
    MESSAGE_LENGTH,
    ChapterProblem,
    chapter_id_of,
    chapter_label,
    check_lines_load,
    checked_line_documents,
    describe_error,
    expected_line_documents,
    stored_lines,
)
from ebl.tests.io.chapter_lines.support import build_chapter_document


def test_describe_error_names_type_and_truncates() -> None:
    assert describe_error(ValueError("bad")) == "ValueError: bad"
    assert len(describe_error(ValueError("x" * 1000))) == MESSAGE_LENGTH


def test_chapter_label() -> None:
    chapter = {
        "_id": "id",
        "textId": {"genre": "L", "category": 1, "index": 2},
        "stage": "Old Babylonian",
        "name": "I",
    }
    assert chapter_label(chapter) == "id (L 1.2 Old Babylonian I)"


def test_chapter_label_without_text_id() -> None:
    assert chapter_label({"_id": "id"}) == "id (None None.None None None)"


@pytest.mark.parametrize("text_id", ["L 1.1", ["L", 1, 1]])
def test_chapter_label_with_malformed_text_id(text_id: Any) -> None:
    assert chapter_label({"_id": "id", "textId": text_id, "name": "I"}) == (
        "id (None None.None None I)"
    )


@pytest.mark.parametrize("line", [None, "line", ["number"]])
def test_stored_lines_requires_documents(line: Any) -> None:
    with pytest.raises(ChapterProblem, match="line 1 is not a document"):
        stored_lines({"lines": [{}, line]})


def test_chapter_id_of_invalid_chapter() -> None:
    with pytest.raises(ChapterProblem, match="invalid chapter id: ValidationError"):
        chapter_id_of({"stage": "Old Babylonian", "name": "I"})


@pytest.mark.parametrize("lines", [None, {}, "lines"])
def test_stored_lines_requires_array(lines: Any) -> None:
    with pytest.raises(ChapterProblem, match="the chapter has no lines array"):
        stored_lines({"lines": lines})


def test_expected_line_documents() -> None:
    chapter = build_chapter_document("I", 2)
    chapter_id = {key: chapter[key] for key in ("textId", "stage", "name")}
    assert expected_line_documents(chapter) == [
        {**chapter_id, "lineIndex": index, **line}
        for index, line in enumerate(chapter["lines"])
    ]


def test_check_lines_load_reports_unreadable_line() -> None:
    chapter = build_chapter_document("I", 2)
    chapter["lines"][1] = {"number": "not a line"}
    with pytest.raises(ChapterProblem, match="line 1 cannot be read: "):
        check_lines_load(chapter)


def test_checked_line_documents() -> None:
    chapter = build_chapter_document("I", 1)
    assert checked_line_documents(chapter) == expected_line_documents(chapter)

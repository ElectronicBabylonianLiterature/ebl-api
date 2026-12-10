from typing import Any, Dict, List, Mapping, Set, Tuple

from pymongo.database import Database
from pymongo.errors import PyMongoError

from ebl.corpus.infrastructure.chapter_lines import CHAPTER_ID_FIELDS, LINE_INDEX
from ebl.corpus.infrastructure.queries import chapter_id_query
from ebl.io.chapter_lines.documents import (
    CHAPTER_PROJECTION,
    ChapterProblem,
    chapter_id_of,
    chapter_label,
    describe_error,
    expected_line_documents,
)
from ebl.io.chapter_lines.report import VerificationReport
from ebl.transliteration.infrastructure.collections import (
    CHAPTER_LINES_COLLECTION,
    CHAPTERS_COLLECTION,
)

ChapterKey = Tuple[Any, ...]
READ_BATCH_SIZE = 20


def describe_difference(expected: List[Dict], actual: List[Dict]) -> str:
    if len(actual) != len(expected):
        return f"{len(actual)} line documents, expected {len(expected)}"
    index = next(index for index, line in enumerate(expected) if actual[index] != line)
    return f"line {index} differs"


def chapter_key(document: Mapping[str, Any]) -> ChapterKey:
    text_id = document.get("textId") or {}
    return (
        text_id.get("genre"),
        text_id.get("category"),
        text_id.get("index"),
        document.get("stage"),
        document.get("name"),
    )


class Verification:
    def __init__(self, database: Database, report: VerificationReport) -> None:
        self._chapters = database[CHAPTERS_COLLECTION]
        self._lines = database[CHAPTER_LINES_COLLECTION]
        self._report = report

    def run(self) -> VerificationReport:
        try:
            keys = self._check_chapters()
            self._report.orphans = self._find_orphans(keys)
        except PyMongoError as error:
            self._report.interrupted = describe_error(error)
        return self._report

    def _check_chapters(self) -> Set[ChapterKey]:
        keys = set()
        for chapter in self._chapters.find(
            {}, CHAPTER_PROJECTION, batch_size=READ_BATCH_SIZE
        ):
            self._report.chapters += 1
            keys.add(chapter_key(chapter))
            self._check_chapter(chapter)
        return keys

    def _check_chapter(self, chapter: Mapping[str, Any]) -> None:
        try:
            expected = expected_line_documents(chapter)
        except ChapterProblem as problem:
            self._report.unreadable[chapter_label(chapter)] = str(problem)
            return
        actual = list(
            self._lines.find(
                chapter_id_query(chapter_id_of(chapter)), projection={"_id": False}
            ).sort(LINE_INDEX, 1)
        )
        if actual == expected:
            self._report.matching += 1
        else:
            self._report.mismatched[chapter_label(chapter)] = describe_difference(
                expected, actual
            )

    def _find_orphans(self, keys: Set[ChapterKey]) -> List[str]:
        groups = self._lines.aggregate(
            [
                {
                    "$group": {
                        "_id": {
                            field.replace(".", "_"): f"${field}"
                            for field in CHAPTER_ID_FIELDS
                        }
                    }
                }
            ]
        )
        orphans = []
        for group in groups:
            key = tuple(
                group["_id"].get(field.replace(".", "_")) for field in CHAPTER_ID_FIELDS
            )
            if key not in keys:
                orphans.append(" ".join(str(part) for part in key))
        return sorted(orphans)

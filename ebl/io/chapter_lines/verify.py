from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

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

READ_BATCH_SIZE = 20


def describe_difference(
    expected: List[Dict[str, Any]], actual: List[Dict[str, Any]]
) -> str:
    if len(actual) != len(expected):
        return f"{len(actual)} line documents, expected {len(expected)}"
    index = next(index for index, line in enumerate(expected) if actual[index] != line)
    return f"line {index} differs"


MatchKey = Tuple[Tuple[str, Any], ...]


def match_value(value: Any) -> Tuple[str, Any]:
    # MongoDB matches a number to an equal number of any numeric type, never to
    # a string or a boolean: "1" and True are not category 1.
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return ("number", value)
    return (type(value).__name__, repr(value))


def match_key(values: Mapping[str, Any]) -> MatchKey:
    return tuple(match_value(values.get(field)) for field in CHAPTER_ID_FIELDS)


def chapter_key(chapter: Mapping[str, Any]) -> Optional[MatchKey]:
    try:
        return match_key(chapter_id_query(chapter_id_of(chapter)))
    except ChapterProblem:
        return None


def group_field(field: str) -> str:
    return field.replace(".", "_")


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

    def _check_chapters(self) -> Set[MatchKey]:
        keys: Set[MatchKey] = set()
        for chapter in self._chapters.find(
            {}, CHAPTER_PROJECTION, batch_size=READ_BATCH_SIZE
        ):
            self._report.chapters += 1
            key = chapter_key(chapter)
            if key is not None:
                keys.add(key)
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
            self._report.mismatched_ids.append(chapter.get("_id"))
            self._report.mismatched[chapter_label(chapter)] = describe_difference(
                expected, actual
            )

    def _find_orphans(self, keys: Set[MatchKey]) -> List[str]:
        groups = self._lines.aggregate(
            [
                {
                    "$group": {
                        "_id": {
                            group_field(field): f"${field}"
                            for field in CHAPTER_ID_FIELDS
                        }
                    }
                }
            ]
        )
        orphans = []
        for group in groups:
            values = {
                field: group["_id"].get(group_field(field))
                for field in CHAPTER_ID_FIELDS
            }
            if match_key(values) not in keys:
                orphans.append(
                    " ".join(
                        str(group["_id"].get(group_field(field)))
                        for field in CHAPTER_ID_FIELDS
                    )
                )
        return sorted(orphans)

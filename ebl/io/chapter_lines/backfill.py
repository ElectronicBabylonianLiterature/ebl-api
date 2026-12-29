from typing import Any, Dict, List, Mapping, Optional, Set

from pymongo.client_session import ClientSession
from pymongo.database import Database
from pymongo.errors import ConnectionFailure, PyMongoError

from ebl.corpus.infrastructure.queries import chapter_id_query
from ebl.io.chapter_lines.documents import (
    CHAPTER_PROJECTION,
    ChapterProblem,
    chapter_id_of,
    chapter_label,
    checked_line_documents,
    describe_error,
)
from ebl.io.chapter_lines.report import BackfillReport
from ebl.mongo_transaction import run_in_transaction
from ebl.transliteration.infrastructure.collections import (
    CHAPTER_LINES_COLLECTION,
    CHAPTERS_COLLECTION,
)

PROGRESS_COLLECTION = "chapter_lines_backfill"
CONFLICT_FIELD = "_chapterLinesBackfill"


class Backfill:
    def __init__(self, database: Database, report: BackfillReport) -> None:
        self._database = database
        self._chapters = database[CHAPTERS_COLLECTION]
        self._lines = database[CHAPTER_LINES_COLLECTION]
        self._progress = database[PROGRESS_COLLECTION]
        self._report = report

    def chapter_ids(self) -> List[Any]:
        return [
            chapter["_id"]
            for chapter in self._chapters.find({}, {"_id": 1}).sort("_id", 1)
        ]

    def done_ids(self) -> Set[Any]:
        return {entry["_id"] for entry in self._progress.find({}, {"_id": 1})}

    def clear_progress(self) -> None:
        self._progress.drop()

    def forget(self, chapter_ids: List[Any]) -> None:
        if chapter_ids:
            self._progress.delete_many({"_id": {"$in": chapter_ids}})

    def run(self, apply: bool) -> BackfillReport:
        try:
            done = self.done_ids()
            chapter_ids = self.chapter_ids()
        except PyMongoError as error:
            self._report.interrupted = describe_error(error)
            return self._report
        self._report.chapters = len(chapter_ids)
        for chapter_id in chapter_ids:
            if chapter_id in done:
                self._report.already_done += 1
            elif not self._process(chapter_id, apply):
                break
        return self._report

    def _process(self, chapter_id: Any, apply: bool) -> bool:
        try:
            count = self._replace(chapter_id) if apply else self._count(chapter_id)
        except ChapterProblem as problem:
            self._report.problems[str(chapter_id)] = str(problem)
        except ConnectionFailure as error:
            self._report.interrupted = describe_error(error)
            return False
        except PyMongoError as error:
            self._report.failed[str(chapter_id)] = describe_error(error)
        else:
            self._record(count)
        return True

    def _record(self, count: Optional[int]) -> None:
        if count is None:
            self._report.vanished += 1
        else:
            self._report.replaced += 1
            self._report.lines += count

    def _count(self, chapter_id: Any) -> Optional[int]:
        chapter = self._chapters.find_one({"_id": chapter_id}, CHAPTER_PROJECTION)
        return None if chapter is None else len(self._documents(chapter))

    def _replace(self, chapter_id: Any) -> Optional[int]:
        def replace(session: ClientSession) -> Optional[int]:
            chapter = self._chapters.find_one(
                {"_id": chapter_id}, CHAPTER_PROJECTION, session=session
            )
            if chapter is None:
                return None
            documents = self._documents(chapter)
            self._claim(chapter_id, session)
            self._lines.delete_many(
                chapter_id_query(chapter_id_of(chapter)), session=session
            )
            if documents:
                self._lines.insert_many(documents, ordered=False, session=session)
            self._progress.replace_one(
                {"_id": chapter_id},
                {"_id": chapter_id, "lines": len(documents)},
                upsert=True,
                session=session,
            )
            return len(documents)

        return run_in_transaction(self._database.client, replace)

    def _claim(self, chapter_id: Any, session: ClientSession) -> None:
        # Write the chapter (and undo the write) so that an edit committed after
        # this transaction's snapshot, or still running, conflicts with it: the
        # transaction is then retried and reads the edited lines.
        self._chapters.update_one(
            {"_id": chapter_id}, {"$inc": {CONFLICT_FIELD: 1}}, session=session
        )
        self._chapters.update_one(
            {"_id": chapter_id}, {"$unset": {CONFLICT_FIELD: ""}}, session=session
        )

    def _documents(self, chapter: Mapping[str, Any]) -> List[Dict[str, Any]]:
        try:
            return checked_line_documents(chapter)
        except ChapterProblem as problem:
            raise ChapterProblem(f"{chapter_label(chapter)}: {problem}") from problem

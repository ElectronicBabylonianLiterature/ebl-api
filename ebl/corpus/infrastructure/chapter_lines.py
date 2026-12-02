from typing import List, Mapping, Sequence, Union, cast

import pymongo
from pymongo.database import Database
from pymongo.operations import DeleteMany, InsertOne, ReplaceOne, UpdateMany

from ebl.corpus.application.id_schemas import ChapterIdSchema
from ebl.corpus.application.line_schemas import LineSchema
from ebl.corpus.domain.chapter import ChapterId
from ebl.corpus.domain.chapter_change import LineRun
from ebl.corpus.domain.line import Line
from ebl.corpus.infrastructure.queries import chapter_id_query
from ebl.mongo_collection import Session
from ebl.transliteration.application.storage_serialization import (
    storage_serialization,
)
from ebl.transliteration.infrastructure.collections import CHAPTER_LINES_COLLECTION

LINE_INDEX = "lineIndex"
CHAPTER_ID_FIELDS: Sequence[str] = (
    "textId.genre",
    "textId.category",
    "textId.index",
    "stage",
    "name",
)
LineWrite = Union[DeleteMany, InsertOne, ReplaceOne, UpdateMany]


def _ascending(*keys: str) -> List[tuple]:
    return [(key, pymongo.ASCENDING) for key in keys]


CHAPTER_LINES_INDEXES: Sequence[Mapping] = (
    {"keys": _ascending(*CHAPTER_ID_FIELDS, LINE_INDEX), "unique": True},
    {"keys": _ascending("variants.reconstruction.uniqueLemma")},
    {"keys": _ascending("variants.manuscripts.line.content.uniqueLemma")},
    {"keys": _ascending(*CHAPTER_ID_FIELDS, "variants.manuscripts.manuscriptId")},
)


def _line_query(id_: ChapterId, index: int) -> dict:
    return {**chapter_id_query(id_), LINE_INDEX: index}


def _create_line_document(id_: ChapterId, index: int, line: Line) -> dict:
    with storage_serialization():
        dumped_line = cast(dict, LineSchema().dump(line))
    return {**cast(dict, ChapterIdSchema().dump(id_)), LINE_INDEX: index, **dumped_line}


def _source_range(run: LineRun) -> dict:
    return {LINE_INDEX: {"$gte": run.source, "$lt": run.source + run.count}}


def _delete_outside_runs(id_: ChapterId, runs: Sequence[LineRun]) -> DeleteMany:
    query = chapter_id_query(id_)
    return DeleteMany(
        {**query, "$nor": [_source_range(run) for run in runs]} if runs else query
    )


def _park_run(id_: ChapterId, run: LineRun) -> UpdateMany:
    offset = run.target - run.source
    return UpdateMany(
        {**chapter_id_query(id_), **_source_range(run)},
        [
            {
                "$set": {
                    LINE_INDEX: {
                        "$subtract": [-1, {"$add": [f"${LINE_INDEX}", offset]}]
                    }
                }
            }
        ],
    )


def _unpark_runs(id_: ChapterId) -> UpdateMany:
    return UpdateMany(
        {**chapter_id_query(id_), LINE_INDEX: {"$lt": 0}},
        [{"$set": {LINE_INDEX: {"$subtract": [-1, f"${LINE_INDEX}"]}}}],
    )


def _find_unkept_positions(line_count: int, runs: Sequence[LineRun]) -> Sequence[int]:
    kept = {run.target + offset for run in runs for offset in range(run.count)}
    return [position for position in range(line_count) if position not in kept]


def create_change_writes(
    id_: ChapterId, lines: Sequence[Line], runs: Sequence[LineRun]
) -> Sequence[LineWrite]:
    moved_runs = [run for run in runs if run.target != run.source]
    return [
        _delete_outside_runs(id_, runs),
        *[_park_run(id_, run) for run in moved_runs],
        *([_unpark_runs(id_)] if moved_runs else []),
        *[
            InsertOne(_create_line_document(id_, position, lines[position]))
            for position in _find_unkept_positions(len(lines), runs)
        ],
    ]


class ChapterLines:
    def __init__(self, database: Database) -> None:
        self._collection = database[CHAPTER_LINES_COLLECTION]

    def create_indexes(self) -> None:
        for index in CHAPTER_LINES_INDEXES:
            self._collection.create_index(
                index["keys"], unique=index.get("unique", False)
            )

    def replace(self, id_: ChapterId, lines: Sequence[Line], session: Session) -> None:
        self.change(id_, lines, (), session)

    def change(
        self,
        id_: ChapterId,
        lines: Sequence[Line],
        runs: Sequence[LineRun],
        session: Session,
    ) -> None:
        self._write(create_change_writes(id_, lines, runs), session)

    def replace_positions(
        self, id_: ChapterId, lines: Mapping[int, Line], session: Session
    ) -> None:
        self._write(
            [
                ReplaceOne(
                    _line_query(id_, position),
                    _create_line_document(id_, position, line),
                    upsert=True,
                )
                for position, line in lines.items()
            ],
            session,
        )

    def _write(self, writes: Sequence[LineWrite], session: Session) -> None:
        if writes:
            self._collection.bulk_write(list(writes), ordered=True, session=session)

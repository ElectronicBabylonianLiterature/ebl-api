from typing import List, cast

from pymongo.database import Database

from ebl.corpus.application.id_schemas import ChapterIdSchema
from ebl.corpus.domain.chapter import ChapterId
from ebl.corpus.infrastructure.chapter_lines import LINE_INDEX
from ebl.corpus.infrastructure.queries import chapter_id_query
from ebl.mongo_transaction import supports_transactions
from ebl.transliteration.infrastructure.collections import (
    CHAPTER_LINES_COLLECTION,
    CHAPTERS_COLLECTION,
)


def find_collection_lines(database: Database, id_: ChapterId) -> List[dict]:
    return list(
        database[CHAPTER_LINES_COLLECTION]
        .find(chapter_id_query(id_), projection={"_id": False})
        .sort(LINE_INDEX, 1)
    )


def create_expected_lines(database: Database, id_: ChapterId) -> List[dict]:
    chapter = database[CHAPTERS_COLLECTION].find_one(chapter_id_query(id_))
    assert chapter is not None
    chapter_id = cast(dict, ChapterIdSchema().dump(id_))
    return [
        {**chapter_id, LINE_INDEX: index, **line}
        for index, line in enumerate(chapter["lines"])
    ]


def assert_chapter_lines_match(database: Database, id_: ChapterId) -> None:
    expected = (
        create_expected_lines(database, id_)
        if supports_transactions(database.client)
        else []
    )
    assert find_collection_lines(database, id_) == expected

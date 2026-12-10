from typing import Any, Dict, List, cast

from pymongo.database import Database

from ebl.corpus.application.schemas import ChapterSchema
from ebl.corpus.domain.chapter import Chapter
from ebl.tests.factories.corpus import ChapterFactory
from ebl.tests.factories.corpus_lines import LineFactory
from ebl.transliteration.application.storage_serialization import (
    storage_serialization,
)
from ebl.transliteration.infrastructure.collections import (
    CHAPTER_LINES_COLLECTION,
    CHAPTERS_COLLECTION,
)


def create_chapter_document(chapter: Chapter) -> Dict[str, Any]:
    with storage_serialization():
        return cast(Dict[str, Any], ChapterSchema().dump(chapter))


def build_chapter_document(name: str, line_count: int = 1) -> Dict[str, Any]:
    lines = tuple(LineFactory.build_batch(line_count, manuscript_id=1))
    return create_chapter_document(ChapterFactory.build(name=name, lines=lines))


def insert_chapter(database: Database, document: Dict[str, Any]) -> Any:
    return database[CHAPTERS_COLLECTION].insert_one(dict(document)).inserted_id


def find_line_documents(database: Database) -> List[Dict[str, Any]]:
    return list(
        database[CHAPTER_LINES_COLLECTION]
        .find({}, projection={"_id": False})
        .sort([("name", 1), ("lineIndex", 1)])
    )

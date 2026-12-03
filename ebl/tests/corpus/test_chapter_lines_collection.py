from typing import List

import attr
import pytest
from pymongo.database import Database

from ebl.corpus.domain.chapter import Chapter, ChapterId
from ebl.corpus.domain.chapter_revision import LEGACY_REVISION
from ebl.corpus.infrastructure.chapter_lines import (
    CHAPTER_ID_FIELDS,
    LINE_INDEX,
    ChapterLines,
)
from ebl.corpus.infrastructure.mongo_text_repository import MongoTextRepository
from ebl.corpus.infrastructure.mongo_text_repository_base import REVISION_FIELD
from ebl.corpus.infrastructure.queries import chapter_id_query
from ebl.mongo_collection import Session
from ebl.provenance.application.provenance_service import ProvenanceService
from ebl.tests.corpus.chapter_change_support import insert_line
from ebl.tests.corpus.chapter_lines_support import (
    assert_chapter_lines_match,
    find_collection_lines,
)
from ebl.tests.corpus.line_move_support import LINE_COUNT, create_move_chapter
from ebl.tests.corpus.lines_edit_support import find_stored_chapter
from ebl.transliteration.infrastructure.collections import (
    CHAPTER_LINES_COLLECTION,
    CHAPTERS_COLLECTION,
)


@pytest.fixture
def repository(
    transactional_database: Database, seeded_provenance_service: ProvenanceService
) -> MongoTextRepository:
    return MongoTextRepository(transactional_database, seeded_provenance_service)


@pytest.fixture
def chapter(repository: MongoTextRepository) -> Chapter:
    chapter = create_move_chapter()
    repository.create_chapter(chapter)
    return chapter


def test_create_chapter_writes_every_line(
    transactional_database: Database, chapter: Chapter
) -> None:
    assert len(find_collection_lines(transactional_database, chapter.id_)) == (
        LINE_COUNT
    )
    assert_chapter_lines_match(transactional_database, chapter.id_)


def test_create_chapter_replaces_left_over_lines(
    database: Database, text_repository: MongoTextRepository
) -> None:
    chapter = create_move_chapter()
    text_repository.create_chapter(chapter)
    database["chapters"].delete_many({})

    text_repository.create_chapter(attr.evolve(chapter, lines=chapter.lines[:1]))

    assert_chapter_lines_match(database, chapter.id_)


def test_update_replaces_every_line(
    transactional_database: Database,
    repository: MongoTextRepository,
    chapter: Chapter,
) -> None:
    repository.update(chapter.id_, attr.evolve(chapter, lines=chapter.lines[::-1]))

    assert_chapter_lines_match(transactional_database, chapter.id_)


def test_update_at_revision_moves_the_kept_lines(
    transactional_database: Database,
    repository: MongoTextRepository,
    chapter: Chapter,
) -> None:
    change = insert_line(chapter, 1)

    repository.update_at_revision(chapter.id_, change.new, LEGACY_REVISION, change.kept)

    assert_chapter_lines_match(transactional_database, chapter.id_)


def test_update_lines_at_revision_replaces_the_positions(
    transactional_database: Database,
    repository: MongoTextRepository,
    chapter: Chapter,
) -> None:
    repository.update_lines_at_revision(
        chapter.id_, {2: chapter.lines[0]}, LEGACY_REVISION
    )

    assert_chapter_lines_match(transactional_database, chapter.id_)


def test_failed_line_write_rolls_back_the_chapter(
    transactional_database: Database,
    repository: MongoTextRepository,
    chapter: Chapter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored_chapter = find_stored_chapter(transactional_database, chapter)
    stored_lines = find_collection_lines(transactional_database, chapter.id_)
    revisions_in_transaction: List[object] = []

    def fail(id_: ChapterId, _lines: object, _runs: object, session: Session) -> None:
        document = transactional_database[CHAPTERS_COLLECTION].find_one(
            chapter_id_query(id_), session=session
        )
        assert document is not None
        revisions_in_transaction.append(document.get(REVISION_FIELD))
        raise RuntimeError("line write failed")

    monkeypatch.setattr(repository._chapter_lines, "change", fail)

    with pytest.raises(RuntimeError):
        repository.update_at_revision(
            chapter.id_, insert_line(chapter, 1).new, LEGACY_REVISION
        )

    assert len(revisions_in_transaction) == 1
    assert revisions_in_transaction[0] not in (None, stored_chapter.get(REVISION_FIELD))
    assert find_stored_chapter(transactional_database, chapter) == stored_chapter
    assert find_collection_lines(transactional_database, chapter.id_) == stored_lines


def test_no_positions_write_nothing(database: Database) -> None:
    chapter = create_move_chapter()
    chapter_lines = ChapterLines(database)
    chapter_lines.replace(chapter.id_, chapter.lines, None)
    stored_lines = find_collection_lines(database, chapter.id_)

    chapter_lines.replace_positions(chapter.id_, {}, None)

    assert stored_lines != []
    assert find_collection_lines(database, chapter.id_) == stored_lines


def test_create_indexes_adds_the_unique_line_index(
    database: Database, text_repository: MongoTextRepository
) -> None:
    text_repository.create_indexes()

    unique_keys = [
        [key for key, _ in index["key"]]
        for index in database[CHAPTER_LINES_COLLECTION].index_information().values()
        if index.get("unique")
    ]
    assert unique_keys == [[*CHAPTER_ID_FIELDS, LINE_INDEX]]

from typing import List, Sequence, Tuple

import attr
import pytest
from pymongo.database import Database

from ebl.corpus.domain.chapter import Chapter, ChapterId
from ebl.corpus.domain.chapter_change import LineRun
from ebl.corpus.domain.chapter_revision import LEGACY_REVISION
from ebl.corpus.domain.line import Line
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
    transactional_database: Database, repository: MongoTextRepository
) -> None:
    chapter = create_move_chapter()
    repository.create_chapter(chapter)
    transactional_database[CHAPTERS_COLLECTION].delete_many({})

    repository.create_chapter(attr.evolve(chapter, lines=chapter.lines[:1]))

    assert_chapter_lines_match(transactional_database, chapter.id_)


def test_standalone_saves_write_only_the_chapter(
    transactional_database: Database,
    repository: MongoTextRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(repository, "_supports_transactions", False)
    chapter = create_move_chapter()
    change = insert_line(chapter, 1)

    repository.create_chapter(chapter)
    revision = repository.update_at_revision(
        chapter.id_, change.new, LEGACY_REVISION, change.kept
    )
    revision = repository.update_lines_at_revision(
        chapter.id_, {0: chapter.lines[2]}, revision
    )
    repository.update(chapter.id_, chapter)

    assert repository.find_chapter(chapter.id_).lines == chapter.lines
    assert find_collection_lines(transactional_database, chapter.id_) == []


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


def test_failed_line_write_rolls_back_both_collections(
    transactional_database: Database,
    repository: MongoTextRepository,
    chapter: Chapter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository.create_indexes()
    stored_chapter = find_stored_chapter(transactional_database, chapter)
    stored_lines = find_collection_lines(transactional_database, chapter.id_)
    change = insert_line(chapter, 1)
    change_lines = repository._chapter_lines.change
    states_in_transaction: List[Tuple[object, List[dict]]] = []

    def change_and_fail(
        id_: ChapterId,
        lines: Sequence[Line],
        runs: Sequence[LineRun],
        session: Session,
    ) -> None:
        change_lines(id_, lines, runs, session)
        document = transactional_database[CHAPTERS_COLLECTION].find_one(
            chapter_id_query(id_), session=session
        )
        assert document is not None
        lines_in_transaction = list(
            transactional_database[CHAPTER_LINES_COLLECTION]
            .find(chapter_id_query(id_), {"_id": False}, session=session)
            .sort(LINE_INDEX, 1)
        )
        states_in_transaction.append(
            (document.get(REVISION_FIELD), lines_in_transaction)
        )
        raise RuntimeError("line write failed")

    monkeypatch.setattr(repository._chapter_lines, "change", change_and_fail)

    with pytest.raises(RuntimeError):
        repository.update_at_revision(
            chapter.id_, change.new, LEGACY_REVISION, change.kept
        )

    [(revision_in_transaction, lines_in_transaction)] = states_in_transaction
    assert revision_in_transaction not in (None, stored_chapter.get(REVISION_FIELD))
    assert len(lines_in_transaction) == LINE_COUNT + 1
    assert lines_in_transaction != stored_lines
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

from functools import cached_property
from typing import Callable, Optional

from ebl.bibliography.infrastructure.bibliography import MongoBibliographyRepository
from pymongo.client_session import ClientSession
from pymongo.database import Database
from ebl.provenance.application.provenance_service import ProvenanceService
from ebl.corpus.application.text_repository import TextRepository
from ebl.corpus.domain.chapter import ChapterId
from ebl.corpus.domain.text import TextId
from ebl.corpus.domain.chapter_revision import LEGACY_REVISION
from ebl.common.query.search_snapshot import SearchSnapshot
from ebl.common.query.snapshot_changes import SnapshotFields
from ebl.corpus.infrastructure.corpus_position_index import (
    build_corpus_index,
    corpus_order,
)
from ebl.corpus.infrastructure.chapter_lines import ChapterLines
from ebl.errors import NotFoundError
from ebl.mongo_collection import MongoCollection
from ebl.mongo_transaction import run_in_transaction, supports_transactions
from ebl.transliteration.infrastructure.collections import (
    CHAPTERS_COLLECTION,
    TEXTS_COLLECTION,
)


def text_not_found(id_: TextId) -> Exception:
    return NotFoundError(f"Text {id_} not found.")


def chapter_not_found(id_: ChapterId) -> Exception:
    return NotFoundError(f"Chapter {id_} not found.")


def line_not_found(id_: ChapterId, number: int) -> Exception:
    return NotFoundError(f"Chapter {id_} line {number} not found.")


REVISION_FIELD = "_cacheRevision"


def revision_query(revision: str) -> dict:
    return {REVISION_FIELD: None if revision == LEGACY_REVISION else revision}


class MongoTextRepositoryBase(TextRepository):
    def __init__(
        self, database: Database, provenance_service: ProvenanceService
    ) -> None:
        self._database = database
        self._positions = SearchSnapshot(
            database[CHAPTERS_COLLECTION],
            build_corpus_index,
            fields=SnapshotFields(
                indexed=frozenset(
                    {"textId", "stage", "name", "lines", "signs", "manuscripts"}
                ),
                editable=frozenset({"signs", "lines", "manuscripts"}),
            ),
            insertion_order=corpus_order,
        )
        self._texts = MongoCollection(database, TEXTS_COLLECTION)
        self._chapters = MongoCollection(database, CHAPTERS_COLLECTION)
        self._provenance_service = provenance_service
        self._bibliography_repository = MongoBibliographyRepository(database)
        self._chapter_lines = ChapterLines(database)

    def prewarm_search(self) -> None:
        self._positions.current()

    @cached_property
    def _supports_transactions(self) -> bool:
        return supports_transactions(self._database.client)

    def _write_chapter(
        self,
        write_chapter: Callable[[Optional[ClientSession]], object],
        write_lines: Callable[[Optional[ClientSession]], object],
    ) -> None:
        if not self._supports_transactions:
            write_chapter(None)
            return

        def write(session: ClientSession) -> None:
            write_chapter(session)
            write_lines(session)

        run_in_transaction(self._database.client, write)

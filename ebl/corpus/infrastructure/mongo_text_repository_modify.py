import pymongo
from bson import ObjectId
from typing import Callable, Mapping, cast
from ebl.corpus.application.schemas import (
    ChapterSchema,
    TextSchema,
)
from ebl.corpus.domain.chapter import Chapter, ChapterId
from ebl.corpus.domain.chapter_change import KEEP_NOTHING, LINES_FIELD, KeptContent
from ebl.corpus.domain.line import Line
from ebl.corpus.domain.text import Text
from ebl.corpus.infrastructure.chapter_update_pipeline import (
    create_chapter_update,
    create_lines_update,
)
from ebl.corpus.infrastructure.queries import (
    CORPUS_QUERY_COLLATION,
    MANUSCRIPT_LINE_LEMMA_PATH,
    RECONSTRUCTION_LEMMA_PATH,
    chapter_id_query,
)
from ebl.corpus.infrastructure.mongo_text_repository_base import (
    REVISION_FIELD,
    MongoTextRepositoryBase,
    chapter_not_found,
    revision_query,
)
from ebl.corpus.domain.chapter_revision import (
    LEGACY_REVISION,
    chapter_revision_conflict,
)
from ebl.errors import NotFoundError
from ebl.mongo_collection import Session, Update
from ebl.transliteration.application.storage_serialization import (
    storage_serialization,
)

CHAPTER_LEMMA_INDEX_PATHS = (RECONSTRUCTION_LEMMA_PATH, MANUSCRIPT_LINE_LEMMA_PATH)
CHAPTER_COLLATED_LEMMA_INDEX_NAMES = {
    RECONSTRUCTION_LEMMA_PATH: "chapter_reconstruction_lemma_en_numeric_shifted",
    MANUSCRIPT_LINE_LEMMA_PATH: "chapter_manuscript_line_lemma_en_numeric_shifted",
}


class MongoTextRepositoryModify(MongoTextRepositoryBase):
    def _create_text_indexes(self) -> None:
        self._texts.create_index(
            [
                ("genre", pymongo.ASCENDING),
                ("category", pymongo.ASCENDING),
                ("index", pymongo.ASCENDING),
            ],
            unique=True,
        )
        self._texts.create_index([("category", pymongo.ASCENDING)])
        self._texts.create_index([("index", pymongo.ASCENDING)])

    def _create_chapter_indexes(self) -> None:
        self._chapters.create_index(
            [
                ("textId.genre", pymongo.ASCENDING),
                ("textId.category", pymongo.ASCENDING),
                ("textId.index", pymongo.ASCENDING),
            ]
        )
        self._chapters.create_index(
            [
                ("textId.genre", pymongo.ASCENDING),
                ("textId.category", pymongo.ASCENDING),
                ("textId.index", pymongo.ASCENDING),
                ("order", pymongo.ASCENDING),
            ]
        )
        self._chapters.create_index(
            [
                ("textId.genre", pymongo.ASCENDING),
                ("textId.category", pymongo.ASCENDING),
                ("textId.index", pymongo.ASCENDING),
                ("stage", pymongo.ASCENDING),
                ("name", pymongo.ASCENDING),
            ],
            unique=True,
        )
        self._chapters.create_index(
            [
                ("manuscripts.museumNumber.prefix", pymongo.ASCENDING),
                ("manuscripts.museumNumber.number", pymongo.ASCENDING),
                ("manuscripts.museumNumber.suffix", pymongo.ASCENDING),
            ]
        )
        self._chapters.create_index(
            [
                ("uncertainFragments.prefix", pymongo.ASCENDING),
                ("uncertainFragments.number", pymongo.ASCENDING),
                ("uncertainFragments.suffix", pymongo.ASCENDING),
            ]
        )
        self._create_chapter_lemma_indexes()

    def _create_chapter_lemma_indexes(self) -> None:
        for path in CHAPTER_LEMMA_INDEX_PATHS:
            self._chapters.create_index([(path, pymongo.ASCENDING)])
            self._chapters.create_index(
                [(path, pymongo.ASCENDING)],
                name=CHAPTER_COLLATED_LEMMA_INDEX_NAMES[path],
                collation=CORPUS_QUERY_COLLATION,
            )

    def create_indexes(self) -> None:
        self._create_text_indexes()
        self._create_chapter_indexes()
        self._chapter_lines.create_indexes()

    def create(self, text: Text) -> None:
        self._texts.insert_one(cast(dict, TextSchema(exclude=["chapters"]).dump(text)))

    def create_chapter(self, chapter: Chapter) -> None:
        with storage_serialization():
            document = cast(dict, ChapterSchema().dump(chapter))

        self._write_chapter(
            lambda session: self._chapters.insert_one(document, session),
            lambda session: self._chapter_lines.replace(
                chapter.id_, chapter.lines, session
            ),
        )

    def _create_update(self, chapter: Chapter, revision: str) -> dict:
        with storage_serialization():
            update = cast(
                dict,
                ChapterSchema(
                    only=[
                        "manuscripts",
                        "uncertain_fragments",
                        "lines",
                        "signs",
                        "parser_version",
                    ]
                ).dump(chapter),
            )
        return {"$set": {**update, REVISION_FIELD: revision}}

    def update(self, id_: ChapterId, chapter: Chapter) -> str:
        revision = str(ObjectId())
        update = self._create_update(chapter, revision)

        self._write_chapter(
            lambda session: self._chapters.update_one(
                chapter_id_query(id_), update, session
            ),
            lambda session: self._chapter_lines.replace(id_, chapter.lines, session),
        )
        return revision

    def update_at_revision(
        self,
        id_: ChapterId,
        chapter: Chapter,
        revision: str,
        kept: KeptContent = KEEP_NOTHING,
    ) -> str:
        def write_lines(session: Session) -> None:
            if LINES_FIELD not in kept.fields:
                self._chapter_lines.change(id_, chapter.lines, kept.line_runs, session)

        return self._update_at_revision(
            id_,
            revision,
            lambda new_revision: create_chapter_update(chapter, kept, new_revision),
            write_lines,
        )

    def update_lines_at_revision(
        self, id_: ChapterId, lines: Mapping[int, Line], revision: str
    ) -> str:
        return self._update_at_revision(
            id_,
            revision,
            lambda new_revision: create_lines_update(lines, new_revision),
            lambda session: self._chapter_lines.replace_positions(id_, lines, session),
        )

    def _update_at_revision(
        self,
        id_: ChapterId,
        revision: str,
        create_update: Callable[[str], Update],
        write_lines: Callable[[Session], None],
    ) -> str:
        new_revision = str(ObjectId())

        self._write_chapter(
            lambda session: self._update_chapter_at_revision(
                id_, revision, create_update(new_revision), new_revision, session
            ),
            write_lines,
        )
        return new_revision

    def _update_chapter_at_revision(
        self,
        id_: ChapterId,
        revision: str,
        update: Update,
        new_revision: str,
        session: Session,
    ) -> None:
        try:
            self._chapters.update_one(
                {**chapter_id_query(id_), **revision_query(revision)}, update, session
            )
        except NotFoundError as error:
            stored_revision = self._find_stored_revision(id_, session)
            if stored_revision != new_revision:
                raise chapter_revision_conflict(
                    id_, revision, stored_revision
                ) from error

    def _find_stored_revision(self, id_: ChapterId, session: Session) -> str:
        try:
            document = self._chapters.find_one(
                chapter_id_query(id_),
                projection={REVISION_FIELD: True},
                session=session,
            )
        except NotFoundError as error:
            raise chapter_not_found(id_) from error
        revision = document.get(REVISION_FIELD)
        return LEGACY_REVISION if revision is None else revision

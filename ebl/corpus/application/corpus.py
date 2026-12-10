from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple
import attr
from ebl.bibliography.application.bibliography import Bibliography
from ebl.common.query.query_result import CorpusQueryResult
from ebl.changelog import Changelog
from ebl.corpus.application.text_repository import TextRepository
from ebl.corpus.application.alignment_updater import AlignmentUpdater
from ebl.corpus.application.chapter_changelog import dump_chapter_document
from ebl.corpus.application.manuscript_reference_injector import (
    ManuscriptReferenceInjector,
)
from ebl.corpus.application.chapter_updater import ChapterUpdater
from ebl.corpus.application.lemmatization import ChapterLemmatization
from ebl.corpus.application.lemmatization_updater import LemmatizationUpdater
from ebl.corpus.application.lines_updater import LinesUpdater
from ebl.corpus.application.text_validator import TextValidator
from ebl.corpus.domain.alignment import Alignment
from ebl.corpus.domain.chapter import Chapter, ChapterId
from ebl.corpus.domain.chapter_display import ChapterDisplay
from ebl.corpus.domain.chapter_info import ChapterInfo, ChapterInfosPagination
from ebl.corpus.domain.dictionary_line import DictionaryLine
from ebl.corpus.domain.line import Line
from ebl.corpus.domain.lines_update import LinesUpdate
from ebl.corpus.domain.manuscript import Manuscript
from ebl.provenance.application.provenance_service import ProvenanceService
from ebl.corpus.domain.text import Text, TextId
from ebl.errors import Defect, NotFoundError
from ebl.transliteration.application.parallel_line_injector import ParallelLineInjector
from ebl.transliteration.domain.genre import Genre
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.corpus.application.text_repository import CorpusFragmentsMapping
from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.domain.transliteration_query import TransliterationQuery
from ebl.users.domain.user import User


COLLECTION = "chapters"


@dataclass(frozen=True)
class CorpusDependencies:
    repository: TextRepository
    bibliography: Bibliography
    changelog: Changelog
    sign_repository: SignRepository
    parallel_line_injector: ParallelLineInjector
    provenance_service: ProvenanceService


class Corpus:
    def __init__(
        self,
        dependencies: CorpusDependencies,
    ) -> None:
        self._repository: TextRepository = dependencies.repository
        self._bibliography = dependencies.bibliography
        self._changelog = dependencies.changelog
        self._sign_repository = dependencies.sign_repository
        self._parallel_injector = dependencies.parallel_line_injector
        self._provenance_service = dependencies.provenance_service

    def find(self, id_: TextId) -> Text:
        return self._repository.find(id_)

    def find_chapter(self, id_: ChapterId) -> Chapter:
        chapter = self._repository.find_chapter(id_)
        return self._inject_references(chapter)

    def find_chapter_for_display(self, id_: ChapterId) -> ChapterDisplay:
        return self._inject_parallels(self._repository.find_chapter_for_display(id_))

    def find_line(
        self, id_: ChapterId, number: int
    ) -> Tuple[Line, Sequence[Manuscript]]:
        return self._repository.find_line(id_, number), self.find_manuscripts(id_)

    def find_line_with_manuscript_joins(
        self, id_: ChapterId, number: int
    ) -> Tuple[Line, Sequence[Manuscript]]:
        return self._repository.find_line(
            id_, number
        ), self.find_manuscripts_with_joins(id_)

    def find_manuscripts(self, id_: ChapterId) -> Sequence[Manuscript]:
        return self._inject_references_to_manuscripts(
            self._repository.query_manuscripts_by_chapter(id_)
        )

    def find_manuscripts_with_joins(self, id_: ChapterId) -> Sequence[Manuscript]:
        return self._inject_references_to_manuscripts(
            self._repository.query_manuscripts_with_joins_by_chapter(id_)
        )

    def search_corpus_by_fragment(
        self, museum_numbers: List[MuseumNumber]
    ) -> CorpusFragmentsMapping:
        return self._repository.query_corpus_by_related_fragments(museum_numbers)

    def _inject_references_to_manuscripts(
        self, manuscripts: Sequence[Manuscript]
    ) -> Sequence[Manuscript]:
        return self._inject_references_to_manuscript_groups([manuscripts])[0]

    def _inject_references_to_manuscript_groups(
        self, groups: Sequence[Sequence[Manuscript]]
    ) -> Sequence[Sequence[Manuscript]]:
        injector = ManuscriptReferenceInjector(self._bibliography)
        try:
            injector.prefetch(manuscript for group in groups for manuscript in group)
            return tuple(injector.inject_manuscripts(group) for group in groups)
        except NotFoundError as error:
            raise Defect(error) from error

    def search_transliteration(
        self, query: TransliterationQuery, pagination_index: int
    ) -> ChapterInfosPagination:
        if query.is_empty():
            return ChapterInfosPagination([], 0)
        chapters, total_count = self._repository.query_by_transliteration(
            query, pagination_index
        )
        return ChapterInfosPagination(
            [ChapterInfo.of(chapter, query) for chapter in chapters], total_count
        )

    def search_lemma(
        self, query: str, genre: Optional[Genre] = None
    ) -> Sequence[DictionaryLine]:
        lines = self._repository.query_by_lemma(query, genre)
        manuscripts = self._inject_references_to_manuscript_groups(
            [line.manuscripts for line in lines]
        )
        return tuple(
            attr.evolve(line, manuscripts=line_manuscripts)
            # Pyre's stubs lack zip's strict; ruff (B905) asks for it.
            for line, line_manuscripts in zip(  # pyre-ignore[28]
                lines, manuscripts, strict=True
            )
        )

    def query(self, query: dict) -> CorpusQueryResult:
        return self._repository.query(query)

    def list(self) -> List[Text]:
        return self._repository.list()

    def list_all_texts(self) -> Sequence:
        return self._repository.list_all_texts()

    def list_all_chapters(self) -> Sequence:
        return self._repository.list_all_chapters()

    def update_alignment(
        self, id_: ChapterId, alignment: Alignment, user: User
    ) -> Chapter:
        return self._update_chapter(id_, AlignmentUpdater(alignment), user)

    def get_sign_data(self, id_: ChapterId) -> dict:
        return self._repository.get_sign_data(id_)

    def get_all_sign_data(self) -> Sequence[dict]:
        return self._repository.get_all_sign_data()

    def update_manuscript_lemmatization(
        self, id_: ChapterId, lemmatization: ChapterLemmatization, user: User
    ) -> Chapter:
        return self._update_chapter(id_, LemmatizationUpdater(lemmatization), user)

    def update_lines(self, id_: ChapterId, lines: LinesUpdate, user: User) -> Chapter:
        return self._update_chapter(
            id_, LinesUpdater(lines, self._sign_repository), user
        )

    def _update_chapter(
        self, id_: ChapterId, updater: ChapterUpdater, user: User
    ) -> Chapter:
        old_chapter = self.find_chapter(id_)
        updated_chapter = updater.update(old_chapter)
        self.update_chapter(id_, old_chapter, updated_chapter, user)
        return updated_chapter

    def update_chapter(
        self, id_: ChapterId, old: Chapter, updated: Chapter, user: User
    ) -> str:
        self._validate_chapter(updated)
        self._create_changelog(old, updated, user)
        return self._repository.update(id_, updated)

    def _validate_chapter(self, chapter: Chapter) -> None:
        TextValidator().visit(chapter)

    def _inject_references(self, chapter: Chapter) -> Chapter:
        try:
            injector = ManuscriptReferenceInjector(self._bibliography)
            injector.visit(chapter)
            return injector.chapter
        except NotFoundError as error:
            raise Defect(error) from error

    def _create_changelog(self, old: Chapter, new: Chapter, user: User) -> None:
        self._changelog.create(
            COLLECTION,
            user.profile,
            dump_chapter_document(old),
            dump_chapter_document(new),
        )

    def _inject_parallels(self, chapter: ChapterDisplay) -> ChapterDisplay:
        return attr.evolve(
            chapter,
            lines=tuple(
                attr.evolve(
                    line,
                    variants=tuple(
                        attr.evolve(
                            variant,
                            parallel_lines=self._parallel_injector.inject(
                                variant.parallel_lines
                            ),
                        )
                        for variant in line.variants
                    ),
                )
                for line in chapter.lines
            ),
        )

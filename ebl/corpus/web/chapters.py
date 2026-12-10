import json
from typing import Optional, Sequence, cast
import falcon
from falcon_caching import Cache
from pydash.arrays import flatten_deep
from pydash import flow
from ebl.cache.application.cache import DEFAULT_TIMEOUT

from ebl.cache.application.custom_cache import ChapterCache
from ebl.common.query.parameter_parser import (
    parse_lemmas,
    parse_transliteration,
    parse_lines,
)
from ebl.common.query.query_schemas import CorpusQueryResultSchema
from ebl.corpus.application.corpus import Corpus
from ebl.corpus.application.display_schemas import ChapterDisplaySchema
from ebl.corpus.application.schemas import (
    ManuscriptAttestationSchema,
    UncertainFragmentAttestationSchema,
)
from ebl.corpus.domain.dictionary_display import DictionaryLineDisplay
from ebl.corpus.web.chapter_schemas import ApiChapterSchema
from ebl.corpus.web.display_schemas import DictionaryLineDisplaySchema
from ebl.corpus.web.text_utils import create_chapter_id
from ebl.corpus.application.query_pagination import parse_corpus_pagination
from ebl.errors import DataError
from ebl.fragmentarium.application.fragment_finder import FragmentFinder
from ebl.transliteration.application.transliteration_query_factory import (
    TransliterationQueryFactory,
)
from ebl.transliteration.domain.genre import Genre
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.common.domain.stage import Stage


class ChaptersResource:
    def __init__(self, corpus: Corpus):
        self._corpus = corpus

    def on_get(
        self,
        _,
        resp: falcon.Response,
        genre: str,
        category: str,
        index: str,
        stage: str,
        name: str,
    ) -> None:
        chapter_id = create_chapter_id(genre, category, index, stage, name)
        chapter = self._corpus.find_chapter(chapter_id)
        resp.media = ApiChapterSchema().dump(chapter)


class ChaptersDisplayResource:
    def __init__(self, corpus: Corpus, cache: ChapterCache):
        self._corpus = corpus
        self._cache = cache

    def _create_line_variant_map(
        self, lines: Sequence[int], variants: Sequence[int]
    ) -> dict[int, set[int]]:
        line_variants: dict[int, set[int]] = {line: set() for line in lines}

        for index in range(min(len(lines), len(variants))):
            line_variants[lines[index]].add(variants[index])

        return line_variants

    def _select_lines_and_variants(
        self,
        chapter: dict,
        lines: Optional[Sequence[int]],
        variants: Optional[Sequence[int]],
    ):
        if lines and variants:
            line_variants_map = self._create_line_variant_map(lines, variants)

            selected = [
                {
                    **line,
                    "variants": [
                        variant
                        for variant_index, variant in enumerate(line["variants"])
                        if variant_index in line_variants_map[line_index]
                        or variant_index - len(line["variants"])
                        in line_variants_map[line_index]
                    ],
                }
                for line_index, line in enumerate(chapter["lines"])
                if line_index in line_variants_map
            ]
            return {**chapter, "lines": selected}

        return chapter

    def on_get(
        self,
        req: falcon.Request,
        resp: falcon.Response,
        genre: str,
        category: str,
        index: str,
        stage: str,
        name: str,
    ) -> None:
        chapter_id = create_chapter_id(genre, category, index, stage, name)
        chapter_id_str = str(chapter_id)
        lines = parse_lines(
            cast(Sequence[str], req.get_param_as_list("lines", default=[]) or [])
        )
        variants = parse_lines(
            cast(Sequence[str], req.get_param_as_list("variants", default=[]) or [])
        )

        dump = self._cache.get_or_create(
            chapter_id,
            chapter_id_str,
            lambda: cast(
                dict,
                ChapterDisplaySchema().dump(
                    self._corpus.find_chapter_for_display(chapter_id)
                ),
            ),
        )
        resp.media = self._select_lines_and_variants(dump, lines, variants)


class ChaptersByFragmentResource:
    def __init__(self, corpus: Corpus, fragment_finder: FragmentFinder):
        self._corpus = corpus
        self._fragment_finder = fragment_finder

    def on_get(
        self,
        req: falcon.Request,
        resp: falcon.Response,
        number: str,
    ) -> None:
        try:
            museum_number = MuseumNumber.of(number)
        except ValueError as error:
            raise DataError(f"Invalid museum number {number}.") from error
        fragment = self._fragment_finder.find(museum_number)[0]
        museum_numbers = [
            join.museum_number for join in flatten_deep(fragment.joins.fragments)
        ] or [museum_number]
        fragment_attestations = self._corpus.search_corpus_by_fragment(museum_numbers)
        resp.media = {
            "manuscriptAttestations": ManuscriptAttestationSchema().dump(
                fragment_attestations["manuscripts"], many=True
            ),
            "uncertainFragmentAttestations": UncertainFragmentAttestationSchema().dump(
                fragment_attestations["uncertain_fragments"], many=True
            ),
        }


class ChaptersByLemmaResource:
    def __init__(self, corpus: Corpus):
        self._corpus = corpus

    def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
        genre = req.params.get("genre")
        dictionary_lines = self._corpus.search_lemma(
            req.params["lemma"], Genre(genre) if genre else None
        )

        resp.media = DictionaryLineDisplaySchema().dump(
            [
                DictionaryLineDisplay.from_dictionary_line(line)
                for line in dictionary_lines
            ],
            many=True,
        )


class CorpusQueryResource:
    def __init__(
        self,
        corpus: Corpus,
        transliteration_query_factory: TransliterationQueryFactory,
    ):
        self._corpus = corpus
        self._transliteration_query_factory = transliteration_query_factory

    def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
        resp.cache_control = ["private", "no-store"]
        parse = flow(
            parse_lemmas,
            parse_transliteration(self._transliteration_query_factory),
            parse_corpus_pagination,
        )

        query = parse(req.params)
        resp.media = CorpusQueryResultSchema(
            include_count_metadata="limit" in query
        ).dump(self._corpus.query(query))


class ChaptersAllResource:
    def __init__(
        self,
        corpus: Corpus,
    ):
        self._corpus = corpus

    def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
        result = self._corpus.list_all_chapters()
        resp.media = [
            {**chapter, **{"stage": Stage.from_name(chapter["stage"]).abbreviation}}
            for chapter in result
        ]


class ChapterSignsResource:
    def __init__(
        self,
        corpus: Corpus,
    ):
        self._corpus = corpus

    def on_get(
        self,
        req: falcon.Request,
        resp: falcon.Response,
        genre: str,
        category: str,
        index: str,
        stage: str,
        name: str,
    ) -> None:
        chapter_id = create_chapter_id(genre, category, index, stage, name)
        resp.media = self._corpus.get_sign_data(chapter_id)


def make_all_chapter_signs_resource(corpus: Corpus, cache: Cache):
    class AllChapterSignsResource:
        def __init__(
            self,
            corpus: Corpus,
        ):
            self._corpus = corpus

        @cache.cached(timeout=DEFAULT_TIMEOUT)
        def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
            resp.text = json.dumps(self._corpus.get_all_sign_data())

    return AllChapterSignsResource(corpus)

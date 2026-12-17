from typing import List, Optional, cast

import attr
import falcon
from falcon import Request, Response

from ebl.bibliography.application.bibliography_repository import BibliographyRepository
from ebl.bibliography.application.reference_search import (
    equivalent_reference_identities,
)
from ebl.common.query.parameter_parser import (
    parse_limit,
    parse_lines,
    parse_transliteration,
    parse_lemmas,
    parse_pages,
    parse_genre,
    parse_non_negative_integer_field,
    parse_findspot_id,
    parse_findspot_ids,
    parse_count,
)
from ebl.common.query.query_schemas import QueryResultSchema
from ebl.errors import DataError, NotFoundError
from ebl.files.application.file_repository import FileRepository
from ebl.fragmentarium.application.annotation_validation import revision_of
from ebl.fragmentarium.application.fragment_finder import FragmentFinder
from ebl.fragmentarium.application.fragment_repository import FragmentRepository
from ebl.fragmentarium.application.fragment_query_bibliography import (
    bibliography_documents_of,
)
from ebl.fragmentarium.application.fragment_query_summary_schema import (
    FragmentQueryResultSchema,
)
from ebl.fragmentarium.application.fragment_updater import FragmentUpdater
from ebl.fragmentarium.application.realia_info import (
    RealiaInfoSchema,
    document_realia_info,
    resolve_realia_info_map,
)
from ebl.fragmentarium.domain.fragment_query_summary import FragmentQueryResult
from ebl.fragmentarium.web.dtos import (
    FragmentDtoFactory,
    parse_excavation_number,
    parse_museum_number,
)
from ebl.realia.application.realia_repository import RealiaRepository
from ebl.common.domain.scopes import Scope
from ebl.transliteration.application.museum_number_schema import MuseumNumberSchema
from ebl.transliteration.application.text_schema import TextSchema
from ebl.transliteration.application.transliteration_query_factory import (
    TransliterationQueryFactory,
)
from ebl.transliteration.domain.text import Text
from ebl.users.domain.user import User
from ebl.users.web.require_scope import require_fragment_read_scope
from ebl.media.web.fragment_media_enricher import FragmentMediaEnricher


def _parse_fragment_query(parameters, *parsers):
    for parser in parsers:
        parameters = parser(parameters)
    return parameters


class FragmentsRetrieveAllResource:
    def __init__(
        self,
        repository: FragmentRepository,
        photos_repository: FileRepository,
        realia_repository: RealiaRepository,
        media: Optional[FragmentMediaEnricher] = None,
    ):
        self._repo = repository
        self._photos = photos_repository
        self._realia_repository = realia_repository
        self._media = media or FragmentMediaEnricher()

    def _parse_skip(self, skip: str, total_count: int) -> int:
        try:
            skip_int = int(skip)
        except ValueError as error:
            raise DataError(f"Skip '{skip}' is not numeric.") from error
        if skip_int < 0:
            raise DataError(f"Skip '{skip}' is negative.")
        if skip_int > total_count:
            raise DataError(
                f"Skip '{skip}' is greater than total count '{total_count}'."
            )
        return skip_int

    def on_get(self, req: Request, resp: Response):
        total_count = self._repo.count_transliterated_fragments(only_authorized=True)
        skip = self._parse_skip(
            req.params.get("skip", 0),
            total_count,
        )
        fragments = self._repo.retrieve_transliterated_fragments(skip)
        info_by_realia_id = resolve_realia_info_map(fragments, self._realia_repository)
        fragments_ = []
        # to improve performance we don't serialize the complete Fragment in fragment_repository
        # because we would have to deserialize it again here to return it to client
        for fragment in fragments:
            fragment["atf"] = cast(Text, TextSchema().load(fragment["text"])).atf
            dict.pop(fragment, "text")
            number = MuseumNumberSchema().load(fragment["museumNumber"])
            fragment["hasPhoto"] = self._photos.query_if_file_exists(f"{number}.jpg")
            fragment["realiaInfo"] = RealiaInfoSchema(many=True).dump(
                document_realia_info(fragment, info_by_realia_id)
            )
            fragments_.append(fragment)
        resp.media = {
            "totalCount": total_count,
            "fragments": self._media.enrich_rows(
                fragments_, cast(User, req.context["user"])
            ),
        }


class FragmentsResource:
    def __init__(
        self,
        finder: FragmentFinder,
        dto_factory: FragmentDtoFactory,
        *,
        include_text_revision: bool = False,
    ):
        self._include_text_revision = include_text_revision
        self._finder = finder
        self._dto_factory = dto_factory

    @falcon.before(require_fragment_read_scope)
    def on_get(self, req: Request, resp: Response, number: str):
        lines = parse_lines(cast(List[str], req.get_param_as_list("lines", default=[])))
        exclude_lines = cast(bool, req.get_param_as_bool("excludeLines", default=False))
        try:
            fragment, has_photo = self._finder.find(
                parse_museum_number(number), lines=lines, exclude_lines=exclude_lines
            )
        except NotFoundError:
            fragment, has_photo = self._finder.find(
                parse_excavation_number(number),
                lines=lines,
                exclude_lines=exclude_lines,
            )
        user: User = req.context["user"]
        resp.media = self._dto_factory.create(fragment, user, has_photo)
        if self._include_text_revision:
            resp.media["textRevision"] = revision_of(fragment.text)


class FragmentsQueryResource:
    def __init__(
        self,
        repository: FragmentRepository,
        transliteration_query_factory: TransliterationQueryFactory,
        bibliography_repository: BibliographyRepository,
        media: Optional[FragmentMediaEnricher] = None,
    ):
        self._repository = repository
        self._transliteration_query_factory = transliteration_query_factory
        self._bibliography_repository = bibliography_repository
        self._media = media or FragmentMediaEnricher()

    def _enrich(self, result: FragmentQueryResult) -> FragmentQueryResult:
        return attr.evolve(
            result,
            bibliography_documents=bibliography_documents_of(
                result.items, self._bibliography_repository
            ),
        )

    def on_get(self, req: Request, resp: Response):
        resp.cache_control = ["private", "no-store"]
        parameters = {
            key: value
            for key, value in req.params.items()
            if key not in {"paginationIndex", "_bibliographyIdentities"}
        }
        query = _parse_fragment_query(
            parameters,
            parse_transliteration(self._transliteration_query_factory),
            parse_lemmas,
            parse_pages,
            parse_genre,
            parse_count,
            parse_findspot_id,
            parse_findspot_ids,
            parse_limit,
            parse_non_negative_integer_field("offset"),
        )
        if "bibId" in query:
            query["_bibliographyIdentities"] = equivalent_reference_identities(
                query["bibId"], self._bibliography_repository
            )
        result = self._repository.query(
            query,
            cast(User, req.context["user"]).get_scopes(
                prefix="read:", suffix="-fragments"
            ),
        )

        resp.media = (
            FragmentQueryResultSchema(include_count_metadata=True).dump(
                self._enrich(result)
            )
            if isinstance(result, FragmentQueryResult)
            else QueryResultSchema(include_count_metadata=True).dump(result)
        )
        if isinstance(result, FragmentQueryResult):
            document = cast(dict, resp.media)
            document["items"] = self._media.enrich_rows(
                document["items"], cast(User, req.context["user"])
            )


class FragmentAuthorizedScopesResource:
    def __init__(
        self,
        repository: FragmentRepository,
        finder: FragmentFinder,
        updater: FragmentUpdater,
        dto_factory: FragmentDtoFactory,
    ):
        self._repository = repository
        self._finder = finder
        self._updater = updater
        self._dto_factory = dto_factory

    @falcon.before(require_fragment_read_scope)
    def on_post(self, req: Request, resp: Response, number: str) -> None:
        try:
            user: User = req.context["user"]
            updated_fragment, has_photo = self._updater.update_scopes(
                parse_museum_number(number),
                [Scope.from_string(scope) for scope in req.media["authorized_scopes"]],
            )
            resp.status = falcon.HTTP_200
            resp.media = self._dto_factory.create(updated_fragment, user, has_photo)
        except ValueError as error:
            raise DataError(error)


class FragmentsListResource:
    def __init__(
        self,
        repository: FragmentRepository,
    ):
        self._repository = repository

    def on_get(self, req: Request, resp: Response):
        resp.media = self._repository.list_all_fragments()

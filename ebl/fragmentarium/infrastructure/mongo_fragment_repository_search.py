from typing import Iterator, Sequence, Union

from ebl.common.domain.scopes import Scope
from ebl.common.query.query_result import QueryResult
from ebl.fragmentarium.domain.fragment_query_summary import FragmentQueryResult
from ebl.common.query.position_index import indexed_pattern
from ebl.fragmentarium.infrastructure.fragment_position_index import fragment_page
from ebl.fragmentarium.infrastructure.fragment_pattern_matcher import PatternMatcher
from ebl.fragmentarium.infrastructure.canonical_signs import (
    QUERY_COLLATION as FRAGMENT_QUERY_COLLATION,
    candidate_stages,
)
from ebl.fragmentarium.infrastructure.mongo_fragment_repository_get_summary import (
    FragmentPageChanged,
    MongoFragmentRepositoryGetSummary,
    load_query_result,
)


class MongoFragmentRepositorySearch(MongoFragmentRepositoryGetSummary):
    def query(
        self, query: dict, user_scopes: Sequence[Scope] = ()
    ) -> Union[QueryResult, FragmentQueryResult]:
        lines = indexed_pattern(query) if not user_scopes else ()
        if lines and (index := self._positions.current()) is not None:
            data = fragment_page(index, lines, query)
            try:
                result = self._load_fragment_query_result(data, user_scopes=user_scopes)
            except FragmentPageChanged:
                pass
            else:
                if self._positions.current() is index:
                    return result

        try:
            return self._query_mongo(query, user_scopes)
        except FragmentPageChanged:
            return self._query_mongo(query, user_scopes)

    def _query_mongo(
        self, query: dict, user_scopes: Sequence[Scope]
    ) -> Union[QueryResult, FragmentQueryResult]:
        candidates = candidate_stages(
            self._raw_fragments, query.get("transliteration", ())
        )
        cursor: Iterator[dict] = (
            self._fragments.aggregate(
                [
                    *candidates,
                    *PatternMatcher(
                        query,
                        self._provenance_service,
                        user_scopes,
                        indexed=bool(candidates),
                        verify_page="limit" in query,
                    ).build_pipeline(),
                ],
                collation=FRAGMENT_QUERY_COLLATION,
                allowDiskUse=True,
            )
            if set(query) - {"lemmaOperator"}
            else iter([])
        )
        return (
            self._load_fragment_query_result(
                next(cursor, None), user_scopes=user_scopes
            )
            if "limit" in query
            else load_query_result(cursor)
        )

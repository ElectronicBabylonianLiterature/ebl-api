from typing import Callable, Dict, List, Optional, Sequence
from ebl.common.domain.scopes import Scope
from ebl.common.query.collation_identity import collation_safe_identity
from ebl.common.query.util import flatten_field
from ebl.fragmentarium.infrastructure.fragment_search_filters import (
    FragmentSearchFilters,
)
from ebl.fragmentarium.infrastructure.fragment_lemma_matcher import (
    LemmaMatcher,
    EmptyMatcher,
)
from ebl.common.query.query_result import LemmaQueryType
from ebl.fragmentarium.infrastructure.fragment_sign_matcher import (
    SignMatcher,
    source_revision,
)
from ebl.fragmentarium.infrastructure.fragment_query_result_projection import (
    count_is_exact,
    count_pipeline,
    items_pipeline,
    result_projection,
)
from ebl.provenance.application.provenance_lookup import ProvenanceLookup


class PatternMatcher(FragmentSearchFilters):
    def __init__(
        self,
        query: Dict,
        provenance_service: ProvenanceLookup,
        user_scopes: Sequence[Scope] = (),
        *,
        indexed: bool = False,
        verify_page: bool = False,
    ) -> None:
        super().__init__(query, provenance_service, user_scopes)
        self._verify_page = verify_page

        self._lemma_matcher = (
            LemmaMatcher(
                query["lemmas"],
                query.get("lemmaOperator", LemmaQueryType.AND),
            )
            if "lemmas" in query
            else EmptyMatcher()
        )

        self._sign_matcher = (
            SignMatcher(query["transliteration"], indexed=indexed)
            if "transliteration" in query
            else EmptyMatcher()
        )

    def _sort_by(self, sort_fields: Optional[Dict] = None) -> List[Dict]:
        return [{"$sort": sort_fields}] if sort_fields else []

    def _default_pipeline(self) -> List[Dict]:
        return [
            {
                "$project": {
                    "_id": True,
                    "museumNumber": True,
                    "matchingLines": {"$literal": []},
                    "matchCount": {"$literal": 0},
                    "_sortKey": True,
                    "_scriptSortKey": "$script.sortKey",
                }
            },
        ]

    def _merge_pipelines(self) -> List[Dict]:
        if (
            len(self._query["lemmas"]) == 1
            and self._query.get("lemmaOperator", LemmaQueryType.AND)
            == LemmaQueryType.AND
        ):
            return self._single_lemma_and_signs(self._query["lemmas"][0])
        branches = {
            "transliteration": self._sign_matcher.build_pipeline(False),
            "lemmas": self._lemma_matcher.build_pipeline(False),
        }
        parent_matches = [
            stages.pop(0)
            for stages in branches.values()
            if stages and "$match" in stages[0]
        ]
        return [
            *parent_matches,
            {"$facet": branches},
            {
                "$project": {
                    "combined": {"$concatArrays": ["$transliteration", "$lemmas"]}
                }
            },
            {"$unwind": "$combined"},
            {"$replaceRoot": {"newRoot": "$combined"}},
            {
                "$group": {
                    "_id": "$_id",
                    "matchingLines": {"$push": "$matchingLines"},
                    "museumNumber": {"$first": "$museumNumber"},
                    "_sortKey": {"$first": "$_sortKey"},
                    "_scriptSortKey": {"$first": "$_scriptSortKey"},
                },
            },
            {
                "$match": {
                    "matchingLines": {"$size": 2},
                }
            },
            {
                "$addFields": {
                    "matchingLines": {
                        "$setUnion": [
                            {"$arrayElemAt": ["$matchingLines", 0]},
                            {"$arrayElemAt": ["$matchingLines", 1]},
                        ]
                    }
                }
            },
            {"$addFields": {"matchCount": {"$size": "$matchingLines"}}},
            {"$match": {"matchCount": {"$gt": 0}}},
        ]

    def _single_lemma_and_signs(self, lemma: str) -> List[Dict]:
        lemma_lines = {
            "$filter": {
                "input": {"$range": [0, {"$size": "$lemmas"}]},
                "as": "n",
                "cond": {
                    "$in": [
                        {"$literal": lemma},
                        {
                            "$ifNull": [
                                flatten_field({"$arrayElemAt": ["$lemmas", "$$n"]}),
                                [],
                            ]
                        },
                    ]
                },
            }
        }
        return [
            {"$match": {LemmaMatcher.unique_lemma_path: {"$all": [lemma]}}},
            *self._sign_matcher.build_pipeline(False, include_lemmas=True),
            {"$set": {"lemmaLines": lemma_lines}},
            {"$match": {"lemmaLines.0": {"$exists": True}}},
            {
                "$set": {
                    "matchingLines": {"$setUnion": ["$matchingLines", "$lemmaLines"]}
                }
            },
            {"$set": {"matchCount": {"$size": "$matchingLines"}}},
            {"$unset": ["lemmas", "lemmaLines"]},
        ]

    def _get_pipeline_components(self) -> List[Dict]:
        dispatcher: dict[tuple[bool, bool], Callable[[], List[Dict]]] = {
            (True, True): self._merge_pipelines,
            (True, False): self._lemma_matcher.build_pipeline,
            (False, True): self._sign_matcher.build_pipeline,
            (False, False): self._default_pipeline,
        }
        key = (
            isinstance(self._lemma_matcher, LemmaMatcher),
            isinstance(self._sign_matcher, SignMatcher),
        )

        facet = {
            "items": [
                *self._sort_by({"_scriptSortKey": 1, "_sortKey": 1, "_id": 1}),
                *items_pipeline(self._query, verify_page=self._verify_page),
            ],
        }
        if count_is_exact(self._query):
            facet["count"] = count_pipeline()

        stages = dispatcher[key]()
        filters = self._prefilter()
        identity = collation_safe_identity("$_id")
        if self._verify_page:
            while stages and "$match" in stages[0]:
                filters.append(stages.pop(0))
            identity = {"key": identity, "revision": source_revision(self._query)}
        return [
            *filters,
            {"$set": {"_id": identity}},
            *stages,
            {"$facet": facet},
            {"$project": result_projection(self._query)},
        ]

    def build_pipeline(self) -> List[Dict]:
        return self._get_pipeline_components()

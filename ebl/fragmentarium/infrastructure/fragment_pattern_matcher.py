from typing import Callable, Dict, List, Optional, Sequence
from ebl.common.domain.scopes import Scope
from ebl.common.query.collation_identity import collation_safe_identity
from ebl.common.query.util import flatten_field
from ebl.fragmentarium.infrastructure.queries import (
    match_user_scopes,
    number_is,
)
from ebl.fragmentarium.infrastructure.query_filters import (
    filter_by_genre,
    filter_by_script,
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
from ebl.provenance.domain.provenance_model import ProvenanceRecord

from pydash.arrays import compact


class PatternMatcher:
    def __init__(
        self,
        query: Dict,
        provenance_service: ProvenanceLookup,
        user_scopes: Sequence[Scope] = (),
        *,
        indexed: bool = False,
        verify_page: bool = False,
    ):
        self._query = query
        self._verify_page = verify_page and bool(
            query.keys() & {"transliteration", "lemmas"}
        )
        self._scopes = user_scopes
        self._provenance_service = provenance_service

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

    def _filter_by_script(self) -> Dict:
        return filter_by_script(
            self._query.get("scriptPeriod"), self._query.get("scriptPeriodModifier")
        )

    def _filter_by_genre(self) -> Dict:
        return filter_by_genre(self._query.get("genre"))

    def _filter_by_museum(self) -> Dict:
        return {"museum": museum} if (museum := self._query.get("museum")) else {}

    def _filter_by_project(self) -> Dict:
        return {"projects": project} if (project := self._query.get("project")) else {}

    def _filter_by_site(self) -> Dict:
        if provenance := self._query.get("site"):
            record = self._lookup_provenance_record(provenance)
            if record is None:
                return {"archaeology.site": provenance}
            if record.parent is None:
                return {"archaeology.site": record.long_name}
            children = [
                child.long_name
                for child in self._provenance_service.find_children(record.long_name)
            ]
            if children:
                return {"archaeology.site": {"$in": [record.long_name] + children}}
            return {"archaeology.site": record.long_name}
        return {}

    def _lookup_provenance_record(self, provenance: str) -> Optional[ProvenanceRecord]:
        record = self._provenance_service.find_by_name(provenance)
        if record is not None:
            return record
        record = self._provenance_service.find_by_id(provenance.upper())
        if record is not None:
            return record
        return None

    def _filter_by_reference(self) -> Dict:
        if "bibId" not in self._query:
            return {}

        parameters = {
            "id": (
                {
                    "$in": list(
                        self._query["_bibliographyIdentities"].stored_reference_values()
                    )
                }
                if "_bibliographyIdentities" in self._query
                else self._query["bibId"]
            )
        }
        if "pages" in self._query:
            parameters["pages"] = {
                "$regex": rf".*?(^|[^\d]){self._query['pages']}([^\d]|$).*?"
            }
        return {"references": {"$elemMatch": parameters}}

    def _filter_by_dossier(self) -> Dict:
        return (
            {"dossiers.dossierId": dossier}
            if (dossier := self._query.get("dossier"))
            else {}
        )

    def _filter_by_findspot_id(self) -> Dict:
        ids = set(self._query.get("findspotIds", ()))
        if (findspot_id := self._query.get("findspotId")) is not None:
            ids.add(findspot_id)
        if not ids:
            return {}
        if len(ids) == 1:
            return {"archaeology.findspotId": next(iter(ids))}
        return {"archaeology.findspotId": {"$in": sorted(ids)}}

    def _prefilter(self) -> List[Dict]:
        constraints = {
            "$and": compact(
                [
                    number_is(self._query["number"]) if "number" in self._query else {},
                    self._filter_by_genre(),
                    self._filter_by_museum(),
                    self._filter_by_project(),
                    self._filter_by_site(),
                    self._filter_by_script(),
                    self._filter_by_reference(),
                    self._filter_by_dossier(),
                    self._filter_by_findspot_id(),
                    match_user_scopes(self._scopes),
                ]
            ),
        }

        return [{"$match": constraints}] if constraints else []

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
        # Intersect documents, then union the line numbers from both matches.
        # Avoid unwinding all lemma lines and materializing two whole facets.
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
            # Keep the source fingerprint through each branch and grouping
            # without copying text into the result facet. Filter parents first.
            while stages and "$match" in stages[0]:
                filters.append(stages.pop(0))
            identity = {"key": identity, "revision": source_revision(key[0])}
        return [
            *filters,
            {"$set": {"_id": identity}},
            *stages,
            {"$facet": facet},
            {"$project": result_projection(self._query)},
        ]

    def build_pipeline(self) -> List[Dict]:
        return self._get_pipeline_components()

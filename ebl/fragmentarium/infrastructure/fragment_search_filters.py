from typing import Dict, List, Optional, Sequence

from pydash.arrays import compact
from ebl.common.domain.scopes import Scope
from ebl.fragmentarium.infrastructure.queries import (
    match_user_scopes,
    number_is,
)
from ebl.fragmentarium.infrastructure.query_filters import (
    filter_by_genre,
    filter_by_script,
)
from ebl.provenance.application.provenance_lookup import ProvenanceLookup
from ebl.provenance.domain.provenance_model import ProvenanceRecord


class FragmentSearchFilters:
    def __init__(
        self,
        query: Dict,
        provenance_service: ProvenanceLookup,
        user_scopes: Sequence[Scope],
    ) -> None:
        self._query = query
        self._scopes = user_scopes
        self._provenance_service = provenance_service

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

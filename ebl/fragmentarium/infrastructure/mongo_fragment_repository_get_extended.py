from typing import List, Optional, Sequence, cast

import pymongo
from marshmallow import EXCLUDE, fields

from ebl.common.query.sign_positions import has_sign_data
from ebl.common.domain.scopes import Scope
from ebl.errors import NotFoundError
from ebl.fragmentarium.application.fragment_info_schema import FragmentInfoSchema
from ebl.fragmentarium.domain.fragment import Fragment, Script
from ebl.fragmentarium.domain.fragment_info import FragmentInfo
from ebl.fragmentarium.infrastructure.mongo_fragment_repository_base import (
    MongoFragmentRepositoryBase,
)
from ebl.fragmentarium.application.fragment_fields_schemas import ScriptSchema
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.transliteration.application.museum_number_schema import MuseumNumberSchema
from ebl.fragmentarium.domain.date import Date, DateSchema
from ebl.fragmentarium.application.line_to_vec import LineToVecEntry
from ebl.fragmentarium.domain.line_to_vec_encoding import LineToVecEncoding
from ebl.fragmentarium.infrastructure.queries import (
    HAS_TRANSLITERATION,
    aggregate_needs_revision,
    aggregate_path_of_the_pioneers,
    aggregate_random,
    match_user_scopes,
)
from ebl.fragmentarium.infrastructure.query_filters import (
    filter_by_genre,
    filter_by_script,
)
from ebl.transliteration.infrastructure.queries import query_number_is
from ebl.common.query.query_collation import CollatedFieldQuery
from ebl.schemas import ScopeField


def has_none_values(dictionary: dict) -> bool:
    return not all(dictionary.values())


def _get_colophon_names_query(name_regex: str) -> Sequence[dict]:
    return [
        {"$unwind": "$colophon.individuals"},
        {
            "$project": {
                "names": [
                    "$colophon.individuals.name.value",
                    "$colophon.individuals.sonOf.value",
                    "$colophon.individuals.grandsonOf.value",
                    "$colophon.individuals.family.value",
                ]
            }
        },
        {"$unwind": "$names"},
        {
            "$match": {
                "names": {
                    "$regex": rf"{name_regex}",
                    "$options": "i",
                }
            }
        },
        {"$group": {"_id": None, "unique_names": {"$addToSet": "$names"}}},
        {"$unwind": "$unique_names"},
        {"$sort": {"unique_names": 1}},
        {"$project": {"_id": 0, "name": "$unique_names"}},
    ]


class MongoFragmentRepositoryGetExtended(MongoFragmentRepositoryBase):
    def query_random_by_transliterated(
        self, user_scopes: Sequence[Scope] = ()
    ) -> List[Fragment]:
        cursor = self._fragments.aggregate(
            [*aggregate_random(user_scopes), {"$project": {"joins": False}}]
        )

        return self._map_fragments(cursor)

    def query_path_of_the_pioneers(
        self, user_scopes: Sequence[Scope] = ()
    ) -> List[Fragment]:
        cursor = self._fragments.aggregate(
            [
                *aggregate_path_of_the_pioneers(user_scopes),
                {"$project": {"joins": False}},
            ]
        )

        return self._map_fragments(cursor)

    def query_transliterated_numbers(self) -> List[MuseumNumber]:
        cursor = self._fragments.find_many(
            HAS_TRANSLITERATION, projection=["museumNumber"]
        ).sort("_id", pymongo.ASCENDING)

        return cast(
            List[MuseumNumber],
            MuseumNumberSchema(many=True).load(
                fragment["museumNumber"] for fragment in cursor
            ),
        )

    def query_transliterated_line_to_vec(self) -> List[LineToVecEntry]:
        cursor = self._fragments.find_many(HAS_TRANSLITERATION, {"text": False})
        return [
            LineToVecEntry(
                cast(MuseumNumber, MuseumNumberSchema().load(fragment["museumNumber"])),
                cast(Script, ScriptSchema().load(fragment["script"])),
                tuple(
                    LineToVecEncoding.from_list(line_to_vec)
                    for line_to_vec in fragment["lineToVec"]
                ),
            )
            for fragment in cursor
        ]

    def query_by_transliterated_not_revised_by_other(
        self, user_scopes: Sequence[Scope] = ()
    ) -> List[FragmentInfo]:
        cursor = self._fragments.aggregate(
            [*aggregate_needs_revision(user_scopes), {"$project": {"joins": False}}],
            allowDiskUse=True,
        )
        return cast(List[FragmentInfo], FragmentInfoSchema(many=True).load(cursor))

    def query_next_and_previous_folio(self, folio_name, folio_number, number):
        sort_ascending = {"$sort": {"key": 1}}
        sort_descending = {"$sort": {"key": -1}}

        def create_pipeline(*parts):
            return [
                {"$match": {"folios.name": folio_name}},
                {"$unwind": "$folios"},
                {
                    "$project": {
                        "name": "$folios.name",
                        "number": "$folios.number",
                        "key": {"$concat": ["$folios.number", "-", "$_id"]},
                    }
                },
                {"$match": {"name": folio_name}},
                *parts,
                {"$limit": 1},
            ]

        def get_numbers(pipeline):
            cursor = self._fragments.aggregate(pipeline)
            try:
                entry = next(cursor)
                return {"fragmentNumber": entry["_id"], "folioNumber": entry["number"]}
            except StopIteration:
                return None

        first = create_pipeline(sort_ascending)
        previous = create_pipeline(
            {"$match": {"key": {"$lt": f"{folio_number}-{number}"}}}, sort_descending
        )
        next_ = create_pipeline(
            {"$match": {"key": {"$gt": f"{folio_number}-{number}"}}}, sort_ascending
        )
        last = create_pipeline(sort_descending)

        result = {
            "previous": get_numbers(previous) or get_numbers(last),
            "next": get_numbers(next_) or get_numbers(first),
        }

        if has_none_values(result):
            raise NotFoundError("Could not retrieve any fragments")
        else:
            return result

    def fetch_fragment_signs(self) -> Sequence[dict]:
        return list(
            self._fragments.find_many(
                has_sign_data("signs"), projection={"signs": True}
            )
        )

    def fetch_fragment_ocred_signs(self) -> Sequence[dict]:
        return list(
            self._fragments.find_many(
                has_sign_data("ocredSigns"), projection={"ocredSigns": True}
            )
        )

    def fetch_date(self, number: MuseumNumber) -> Optional[Date]:
        if date := self._fragments.find_one(
            {
                "museumNumber.prefix": number.prefix,
                "museumNumber.number": number.number,
                "museumNumber.suffix": number.suffix,
            },
            projection={"date": True},
        ).get("date"):
            return cast(Date, DateSchema(unknown=EXCLUDE).load(date))
        return None

    def fetch_scopes(self, number: MuseumNumber) -> List[Scope]:
        try:
            return self.query_read_scopes(number)
        except NotFoundError:
            return []

    def query_read_scopes(self, number: MuseumNumber) -> List[Scope]:
        try:
            fragment = self._fragments.find_one(
                query_number_is(number),
                projection={"authorizedScopes": True, "_id": False},
            )
        except NotFoundError as error:
            raise NotFoundError(f"Fragment {number} not found.") from error
        return cast(
            List[Scope],
            fields.List(ScopeField()).deserialize(fragment.get("authorizedScopes", [])),
        )

    def count_fragments_by_findspot_ids(
        self,
        findspot_ids: Sequence[int],
        user_scopes: Sequence[Scope] = (),
        script_period: Optional[str] = None,
        script_period_modifier: Optional[str] = None,
        genre: Optional[Sequence[str]] = None,
    ) -> dict[int, int]:
        if not findspot_ids:
            return {}
        cursor = self._fragments.aggregate(
            [
                {
                    "$match": {
                        "archaeology.findspotId": {"$in": list(findspot_ids)},
                        **match_user_scopes(user_scopes),
                        **filter_by_script(script_period, script_period_modifier),
                        **filter_by_genre(genre),
                    }
                },
                {
                    "$group": {
                        "_id": "$archaeology.findspotId",
                        "count": {"$sum": 1},
                    }
                },
            ]
        )
        return {item["_id"]: item["count"] for item in cursor}

    def fetch_names(self, name_query: str) -> List[str]:
        if len(name_query) < 3:
            return []
        name_regex = CollatedFieldQuery(name_query, "names", "colophons").value
        pipeline = _get_colophon_names_query(name_regex)
        cursor = self._fragments.aggregate(pipeline)
        return [data["name"] for data in cursor if data["name"]]

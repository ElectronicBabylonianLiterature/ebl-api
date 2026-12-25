from typing import Sequence, cast

import pymongo

from ebl.fragmentarium.domain.fragment import Fragment
from ebl.fragmentarium.infrastructure.canonical_signs import canonical_fields
from ebl.fragmentarium.infrastructure.mongo_fragment_repository_create import (
    MongoFragmentRepositoryCreate,
)
from ebl.fragmentarium.infrastructure.mongo_fragment_repository_get import (
    FRAGMENT_QUERY_COLLATION,
    MongoFragmentRepositoryGet,
)
from ebl.fragmentarium.infrastructure.queries import (
    HAS_TRANSLITERATION,
    fragment_is,
)
from ebl.transliteration.application.storage_serialization import (
    storage_serialization,
)

FRAGMENT_LEMMA_COLLATED_INDEX_NAME = "fragment_unique_lemma_en_numeric_shifted"


class MongoFragmentRepository(
    MongoFragmentRepositoryCreate, MongoFragmentRepositoryGet
):
    def _create_fragment_indexes(self) -> None:
        self._fragments.create_index(
            [
                ("museumNumber.prefix", pymongo.ASCENDING),
                ("museumNumber.number", pymongo.ASCENDING),
                ("museumNumber.suffix", pymongo.ASCENDING),
            ],
            unique=True,
        )
        self._fragments.create_index([("accession", pymongo.ASCENDING)])
        self._fragments.create_index(
            [("externalNumbers.cdliNumber", pymongo.ASCENDING)]
        )
        self._fragments.create_index([("folios.name", pymongo.ASCENDING)])
        self._fragments.create_index(
            [
                ("text.lines.content.value", pymongo.ASCENDING),
                ("text.lines.content.uniqueLemma.0", pymongo.ASCENDING),
            ]
        )
        self._fragments.create_index(
            [("text.lines.content.uniqueLemma", pymongo.ASCENDING)]
        )
        self._fragments.create_index(
            [("text.lines.content.lemmaProvenance.source", pymongo.ASCENDING)],
            sparse=True,
        )
        self._fragments.create_index([("text.lines.type", pymongo.ASCENDING)])
        self._fragments.create_index([("dossiers.dossierId", pymongo.ASCENDING)])
        self._fragments.create_index([("genres.category", pymongo.ASCENDING)])
        self._fragments.create_index([("archaeology.findspotId", pymongo.ASCENDING)])
        self._fragments.create_index(
            [
                ("archaeology.excavationNumber.prefix", pymongo.ASCENDING),
                ("archaeology.excavationNumber.number", pymongo.ASCENDING),
                ("archaeology.excavationNumber.suffix", pymongo.ASCENDING),
            ]
        )
        self._fragments.create_index([("record.type", pymongo.ASCENDING)])
        self._fragments.create_index(
            [
                ("publication", pymongo.ASCENDING),
                ("joins", pymongo.ASCENDING),
                ("collection", pymongo.ASCENDING),
            ]
        )
        self._fragments.create_index([("_sortKey", pymongo.ASCENDING)])

    def create_collated_lemma_index(self) -> str:
        return self._fragments.create_index(
            [("text.lines.content.uniqueLemma", pymongo.ASCENDING)],
            name=FRAGMENT_LEMMA_COLLATED_INDEX_NAME,
            collation=FRAGMENT_QUERY_COLLATION,
        )

    def _create_join_indexes(self) -> None:
        self._joins.create_index(
            [
                ("fragments.museumNumber.prefix", pymongo.ASCENDING),
                ("fragments.museumNumber.number", pymongo.ASCENDING),
                ("fragments.museumNumber.suffix", pymongo.ASCENDING),
            ]
        )

    def create_indexes(self) -> None:
        self._create_fragment_indexes()
        self._create_join_indexes()

    def count_total_fragments(self) -> int:
        return self._fragments.count_documents({})

    def count_transliterated_fragments(self, only_authorized=False) -> int:
        query = HAS_TRANSLITERATION
        if only_authorized:
            query = query | {"authorizedScopes": {"$exists": False}}
        return self._fragments.count_documents(query)

    def count_lines(self):
        result = self._fragments.aggregate(
            [{"$group": {"_id": None, "total": {"$sum": "$text.numberOfLines"}}}]
        )
        try:
            return next(result)["total"]
        except StopIteration:
            return 0

    def update_field(self, field: str, fragment: Fragment) -> None:
        self.update_fields((field,), fragment)

    def update_fields(self, fields: Sequence[str], fragment: Fragment) -> None:
        fields_to_update = {
            "introduction": ("introduction",),
            "lemmatization": ("text",),
            "genres": ("genres",),
            "references": ("references",),
            "script": ("script",),
            "notes": ("notes",),
            "archaeology": ("archaeology",),
            "transliteration": (
                "text",
                "signs",
                "record",
                "line_to_vec",
                "named_entities",
                "realia",
            ),
            "date": ("date",),
            "dates_in_text": ("dates_in_text",),
            "colophon": ("colophon",),
            "authorized_scopes": [
                "authorized_scopes",
            ],
            "ocredSigns": ("ocred_signs",),
            "named_entities": ("text", "named_entities", "realia"),
        }

        query: dict = {}
        for field in fields:
            if field not in fields_to_update:
                raise ValueError(
                    f"Unexpected update field {field}, must be one of {','.join(fields_to_update)}"
                )
            with storage_serialization():
                serialized = cast(
                    dict, self._schema(only=fields_to_update[field]).dump(fragment)
                )
            query.update(serialized or {field: None})
        if "signs" in query:
            query.update(canonical_fields(query["signs"]))
        if query:
            self._fragments.update_one(fragment_is(fragment), {"$set": query})

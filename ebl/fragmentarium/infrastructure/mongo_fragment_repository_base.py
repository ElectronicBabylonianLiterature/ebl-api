from ebl.bibliography.infrastructure.bibliography import MongoBibliographyRepository
from marshmallow import EXCLUDE
from typing import List, cast
from pymongo import ReadPreference
from pymongo.database import Database
from ebl.provenance.application.provenance_service import ProvenanceService
from ebl.mongo_collection import MongoCollection
from ebl.fragmentarium.domain.fragment import Fragment
from ebl.fragmentarium.application.fragment_schema import FragmentSchema
from ebl.fragmentarium.application.fragment_repository import FragmentRepository
from ebl.transliteration.infrastructure.collections import FRAGMENTS_COLLECTION
from ebl.fragmentarium.infrastructure.collections import JOINS_COLLECTION


class MongoFragmentRepositoryBase(FragmentRepository):
    def __init__(
        self, database: Database, provenance_service: ProvenanceService
    ) -> None:
        # Fragment documents supply read scopes for media, aliases and search.
        primary = database.with_options(read_preference=ReadPreference.PRIMARY)
        self._raw_fragments = primary[FRAGMENTS_COLLECTION]
        self._fragments = MongoCollection(primary, FRAGMENTS_COLLECTION)
        self._joins = MongoCollection(database, JOINS_COLLECTION)
        self._photo_files = MongoCollection(database, "photos.files")
        self._provenance_service = provenance_service
        self._bibliography_repository = MongoBibliographyRepository(database)

    def _schema(self, **kwargs):
        return FragmentSchema(
            context={"provenance_service": self._provenance_service}, **kwargs
        )

    def _map_fragments(self, cursor) -> List[Fragment]:
        return cast(
            List[Fragment], self._schema(unknown=EXCLUDE, many=True).load(cursor)
        )

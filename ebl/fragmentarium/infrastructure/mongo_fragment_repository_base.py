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
from ebl.common.query.search_snapshot import SearchSnapshot
from ebl.common.query.snapshot_changes import SnapshotFields
from ebl.fragmentarium.infrastructure.fragment_position_index import (
    build_fragment_index,
)
from ebl.fragmentarium.infrastructure.prepared_lines import PreparedLines
from ebl.fragmentarium.infrastructure.collections import JOINS_COLLECTION


class MongoFragmentRepositoryBase(FragmentRepository):
    def __init__(
        self, database: Database, provenance_service: ProvenanceService
    ) -> None:
        primary = database.with_options(read_preference=ReadPreference.PRIMARY)
        self._raw_fragments = primary[FRAGMENTS_COLLECTION]
        self._fragments = MongoCollection(primary, FRAGMENTS_COLLECTION)
        self._joins = MongoCollection(database, JOINS_COLLECTION)
        self._photo_files = MongoCollection(database, "photos.files")
        self._provenance_service = provenance_service
        self._bibliography_repository = MongoBibliographyRepository(database)
        self._prepared_lines = PreparedLines()
        self._positions = SearchSnapshot(
            self._raw_fragments,
            build_fragment_index,
            fields=SnapshotFields(
                indexed=frozenset(
                    {
                        "authorizedScopes",
                        "museumNumber",
                        "script",
                        "_sortKey",
                        "signs",
                        "text",
                    }
                ),
                editable=frozenset({"signs", "text", "authorizedScopes"}),
            ),
        )

    def prewarm_search(self) -> None:
        self._positions.current()

    def _schema(self, **kwargs):
        return FragmentSchema(
            context={"provenance_service": self._provenance_service}, **kwargs
        )

    def _map_fragments(self, cursor) -> List[Fragment]:
        return cast(
            List[Fragment], self._schema(unknown=EXCLUDE, many=True).load(cursor)
        )

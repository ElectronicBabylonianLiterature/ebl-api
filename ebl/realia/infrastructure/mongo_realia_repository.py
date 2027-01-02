import attr
import re
from typing import (
    Dict,
    List,
    Mapping,
    Optional,
    Pattern,
    Sequence,
    Tuple,
    TypeVar,
    cast,
)

from pymongo.database import Database

from ebl.bibliography.application.reference_documents import (
    bibliography_documents_by_lookup,
)
from ebl.bibliography.infrastructure.bibliography import MongoBibliographyRepository
from ebl.bibliography.domain.reference import BibliographyId, Reference
from ebl.errors import NotFoundError
from ebl.mongo_collection import MongoCollection
from ebl.realia.application.realia_repository import RealiaRepository
from ebl.realia.domain.realia_entry import (
    EblRealiaEntry,
    RealiaEntry,
    ReallexikonEntry,
)
from ebl.realia.domain.realia_search_page import (
    RealiaEntrySummary,
    RealiaSearchPage,
)
from ebl.realia.domain.reserved_identifiers import (
    RESERVED_REALIA_ID_PREFIXES,
    RESERVED_REALIA_IDS,
)
from ebl.realia.infrastructure.realia_id_sorting import sort_realia_ids
from ebl.realia.infrastructure.realia_loadability import is_loadable
from ebl.realia.infrastructure.realia_schemas import RealiaEntrySchema
from ebl.realia.infrastructure.realia_search_pattern import RealiaSearchPattern
from ebl.realia.infrastructure.realia_search_ranking import RealiaRelevanceRanker
from ebl.realia.infrastructure.realia_stub_filter import non_redirect_stub_expression

REALIA_COLLECTION = "realia"
SUMMARY_PROJECTION: Mapping[str, bool] = {
    "realiaId": True,
    "relatedTerms": True,
    "type": True,
    "wikidataId": True,
    "referenceType": True,
    "references": True,
    "afoRegister.afoVolume": True,
    "reallexikon.reference": True,
    "eblRealia.reference": True,
}

SectionEntry = TypeVar("SectionEntry", ReallexikonEntry, EblRealiaEntry)


class MongoRealiaRepository(RealiaRepository):
    def __init__(self, database: Database) -> None:
        self._realia_collection = MongoCollection(database, REALIA_COLLECTION)
        self._bibliography_repository = MongoBibliographyRepository(database)

    def create_indexes(self) -> None:
        self._realia_collection.create_index(
            "realiaId",
            unique=True,
            partialFilterExpression={"realiaId": {"$gt": ""}},
        )

    def find(self, id_: str) -> RealiaEntry:
        try:
            document = self._realia_collection.find_one_by_id(id_)
        except NotFoundError:
            raise NotFoundError(f"Realia entry '{id_}' not found.")
        return self._load_entry(document)

    def find_by_realia_id(self, realia_id: str) -> RealiaEntry:
        try:
            document = self._realia_collection.find_one({"realiaId": realia_id})
        except NotFoundError:
            raise NotFoundError(f"Realia entry with realiaId '{realia_id}' not found.")
        return self._load_entry(document)

    def find_by_realia_ids(self, realia_ids: Sequence[str]) -> Sequence[RealiaEntry]:
        documents = self._realia_collection.find_many(
            {"realiaId": {"$in": list(realia_ids)}},
            projection={"realiaId": True, "type": True},
        )
        return cast(
            List[RealiaEntry], RealiaEntrySchema(many=True).load(list(documents))
        )

    def _load_entry(self, document: dict) -> RealiaEntry:
        entries = [cast(RealiaEntry, RealiaEntrySchema().load(document))]
        self._inject_bibliography(entries)
        return entries[0]

    def search(self, query: str) -> Sequence[RealiaEntry]:
        documents = self._find_ranked(query)
        entries = cast(List[RealiaEntry], RealiaEntrySchema(many=True).load(documents))
        self._inject_bibliography(entries)
        return entries

    def search_page(self, query: str, limit: int, offset: int = 0) -> RealiaSearchPage:
        documents = self._find_ranked(query, SUMMARY_PROJECTION)
        page = slice(offset, offset + limit)
        entries = cast(
            List[RealiaEntry],
            RealiaEntrySchema(many=True).load(documents[page]),
        )
        return RealiaSearchPage(
            len(documents), tuple(map(RealiaEntrySummary.from_entry, entries))
        )

    def _find_ranked(
        self, query: str, projection: Optional[Mapping[str, bool]] = None
    ) -> List[dict]:
        pattern = RealiaSearchPattern.from_query(query)
        if not pattern.regex:
            return []
        documents = list(
            self._realia_collection.find_many(
                self._build_search_query(pattern), projection=projection
            )
        )
        documents.sort(key=RealiaRelevanceRanker(query).key)
        return documents

    def list_non_redirect_ids(self) -> Sequence[str]:
        documents = self._realia_collection.find_many(self._build_listable_query())
        return sort_realia_ids(
            document["_id"] for document in documents if is_loadable(document)
        )

    def _build_listable_query(self) -> dict:
        return {
            "_id": {
                "$type": "string",
                "$nin": list(RESERVED_REALIA_IDS),
                "$not": self._reserved_prefix_pattern(),
            },
            "$expr": non_redirect_stub_expression(),
        }

    def _reserved_prefix_pattern(self) -> Pattern[str]:
        prefixes = "|".join(re.escape(prefix) for prefix in RESERVED_REALIA_ID_PREFIXES)
        return re.compile(f"^(?:{prefixes})")

    def _build_search_query(self, pattern: RealiaSearchPattern) -> dict:
        condition = {"$regex": pattern.regex, "$options": pattern.options}
        return {"$or": [{"_id": condition}, {"relatedTerms": condition}]}

    def _collect_reference_ids(
        self, entries: List[RealiaEntry]
    ) -> List[BibliographyId]:
        ids: set[BibliographyId] = set()
        for entry in entries:
            ids.update(reference.id for reference in entry.all_references)
        return list(ids)

    def _fetch_bibliography_entries(
        self, reference_ids: List[BibliographyId]
    ) -> Dict[str, dict]:
        return bibliography_documents_by_lookup(
            reference_ids, self._bibliography_repository
        )

    def _inject_bibliography(self, entries: List[RealiaEntry]) -> None:
        bibliography = self._fetch_bibliography_entries(
            self._collect_reference_ids(entries)
        )
        for index, entry in enumerate(entries):
            entries[index] = self._inject_entry(entry, bibliography)

    def _inject_entry(
        self, entry: RealiaEntry, bibliography: Dict[str, dict]
    ) -> RealiaEntry:
        return attr.evolve(
            entry,
            references=self._inject_references(entry.references, bibliography),
            reallexikon=self._inject_section(entry.reallexikon, bibliography),
            ebl_realia=self._inject_section(entry.ebl_realia, bibliography),
        )

    def _document_for(
        self, reference_id: BibliographyId, bibliography: Dict[str, dict]
    ) -> dict:
        return bibliography.get(reference_id) or {}

    def _inject_references(
        self, references: Sequence[Reference], bibliography: Dict[str, dict]
    ) -> Tuple[Reference, ...]:
        return tuple(
            reference.set_document(self._document_for(reference.id, bibliography))
            for reference in references
        )

    def _inject_optional_reference(
        self, reference: Optional[Reference], bibliography: Dict[str, dict]
    ) -> Optional[Reference]:
        return (
            None
            if reference is None
            else reference.set_document(self._document_for(reference.id, bibliography))
        )

    def _inject_section(
        self, section: Sequence[SectionEntry], bibliography: Dict[str, dict]
    ) -> Tuple[SectionEntry, ...]:
        return tuple(
            attr.evolve(
                entry,
                reference=self._inject_optional_reference(
                    entry.reference, bibliography
                ),
            )
            for entry in section
        )

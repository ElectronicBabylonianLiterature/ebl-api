from typing import Sequence

import attr

from ebl.realia.domain.realia_entry import RealiaEntry


@attr.s(frozen=True, auto_attribs=True)
class RealiaEntrySummary:
    id: str
    realia_id: str = ""
    related_terms: Sequence[str] = ()
    type: Sequence[str] = ()
    wikidata_id: Sequence[str] = ()
    reference_type: Sequence[str] = ()
    reallexikon_count: int = 0
    afo_register_count: int = 0
    ebl_realia_count: int = 0
    reference_count: int = 0

    @classmethod
    def from_entry(cls, entry: RealiaEntry) -> "RealiaEntrySummary":
        return cls(
            id=entry.id,
            realia_id=entry.realia_id,
            related_terms=entry.related_terms,
            type=entry.type,
            wikidata_id=entry.wikidata_id,
            reference_type=entry.reference_type,
            reallexikon_count=len(entry.reallexikon),
            afo_register_count=len(entry.afo_register),
            ebl_realia_count=len(entry.ebl_realia),
            reference_count=len(entry.general_references),
        )


@attr.s(frozen=True, auto_attribs=True)
class RealiaSearchPage:
    total: int = 0
    entries: Sequence[RealiaEntrySummary] = ()

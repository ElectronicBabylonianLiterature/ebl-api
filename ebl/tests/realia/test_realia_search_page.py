from typing import cast

import pytest

from ebl.realia.domain.realia_search_page import RealiaEntrySummary, RealiaSearchPage
from ebl.realia.infrastructure.mongo_realia_repository import MongoRealiaRepository
from ebl.realia.infrastructure.realia_schemas import RealiaEntrySchema
from ebl.tests.factories.bibliography import ReferenceFactory
from ebl.tests.factories.realia import (
    EblRealiaEntryFactory,
    RealiaEntryFactory,
    ReallexikonEntryFactory,
)
from ebl.tests.realia.realia_repository_helpers import insert_minimal, insert_stored

EMPTY_QUERIES = ["", "   ", '"', '""', '" "', "'", "“”", "ʾ", '"\'"', "„ ‘"]


def _insert_lions(realia_repository: MongoRealiaRepository, count: int) -> None:
    for index in reversed(range(count)):
        insert_minimal(realia_repository, f"Lion {index:02d}")


@pytest.mark.parametrize("query", EMPTY_QUERIES)
def test_query_without_a_searchable_character_finds_nothing(
    realia_repository: MongoRealiaRepository, query: str
) -> None:
    insert_minimal(realia_repository, "Lion (Tier)")

    assert realia_repository.search(query) == []
    assert realia_repository.search_page(query, limit=10) == RealiaSearchPage(0, ())


def test_page_is_limited_and_carries_the_total(
    realia_repository: MongoRealiaRepository,
) -> None:
    _insert_lions(realia_repository, 7)

    page = realia_repository.search_page("Lion", limit=3)

    assert page.total == 7
    assert [entry.id for entry in page.entries] == ["Lion 00", "Lion 01", "Lion 02"]


def test_pages_continue_each_other_in_the_order_of_the_full_search(
    realia_repository: MongoRealiaRepository,
) -> None:
    _insert_lions(realia_repository, 7)
    for identifier in ["Talion", "Lion"]:
        insert_minimal(realia_repository, identifier)
    insert_stored(realia_repository, {"_id": "Löwe", "relatedTerms": ["lion"]})

    paged = [
        entry.id
        for offset in range(0, 12, 3)
        for entry in realia_repository.search_page(
            "Lion", limit=3, offset=offset
        ).entries
    ]

    assert paged == [entry.id for entry in realia_repository.search("Lion")]
    assert len(paged) == 10


def test_best_match_is_sorted_before_the_limit(
    realia_repository: MongoRealiaRepository,
) -> None:
    for identifier in ["Champollion", "Idalion", "Talion", "Lion"]:
        insert_minimal(realia_repository, identifier)

    page = realia_repository.search_page("Lion", limit=1)

    assert [entry.id for entry in page.entries] == ["Lion"]


def test_offset_past_the_end_keeps_the_total(
    realia_repository: MongoRealiaRepository,
) -> None:
    _insert_lions(realia_repository, 2)

    assert realia_repository.search_page("Lion", limit=3, offset=5) == RealiaSearchPage(
        2, ()
    )


def test_summary_counts_the_sections_of_the_entry(
    realia_repository: MongoRealiaRepository,
) -> None:
    section_references = ReferenceFactory.build_batch(2)
    own_references = ReferenceFactory.build_batch(3)
    entry = RealiaEntryFactory.build(
        references=tuple(own_references + section_references),
        reallexikon=(
            ReallexikonEntryFactory.build(reference=section_references[0]),
            ReallexikonEntryFactory.build(reference=None),
        ),
        ebl_realia=(EblRealiaEntryFactory.build(reference=section_references[1]),),
    )
    insert_stored(realia_repository, cast(dict, RealiaEntrySchema().dump(entry)))

    page = realia_repository.search_page(entry.id, limit=1)

    assert page.entries == (
        RealiaEntrySummary(
            id=entry.id,
            realia_id=entry.realia_id,
            related_terms=entry.related_terms,
            type=entry.type,
            wikidata_id=entry.wikidata_id,
            reference_type=entry.reference_type,
            reallexikon_count=2,
            afo_register_count=2,
            ebl_realia_count=1,
            reference_count=3,
        ),
    )


def test_summary_of_an_entry_with_null_fields(
    realia_repository: MongoRealiaRepository,
) -> None:
    insert_stored(
        realia_repository,
        {
            "_id": "Lion",
            "relatedTerms": None,
            "type": None,
            "wikidataId": None,
            "afoRegister": None,
            "references": None,
            "reallexikon": None,
            "eblRealia": None,
        },
    )

    page = realia_repository.search_page("Lion", limit=1)

    assert page == RealiaSearchPage(1, (RealiaEntrySummary(id="Lion"),))

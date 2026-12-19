from mockito import verify
import pytest

from ebl.errors import NotFoundError
from ebl.tests.factories.bibliography import BibliographyEntryFactory


def test_find_documents_fetches_current_entries_in_one_query(
    bibliography, bibliography_repository, when
):
    first = BibliographyEntryFactory.build(id="FIRST_ID")
    second = BibliographyEntryFactory.build(id="SECOND_ID")
    ids = [first["id"], second["id"]]
    when(bibliography_repository).query_by_ids(ids).thenReturn([first, second])

    assert bibliography.find_documents([*ids, first["id"]]) == {
        first["id"]: first,
        second["id"]: second,
    }
    verify(bibliography_repository, times=1).query_by_ids(ids)
    verify(bibliography_repository, times=0).query_by_id(...)


def test_find_documents_resolves_other_ids_like_find(
    bibliography, bibliography_repository, when
):
    canonical_entry = BibliographyEntryFactory.build(id="CANONICAL_ID")
    deprecated_entry = BibliographyEntryFactory.build(
        id="DUPLICATE_ID", deprecated=True, redirectTo=canonical_entry["id"]
    )
    ids = [deprecated_entry["id"], canonical_entry["id"]]
    when(bibliography_repository).query_by_ids(ids).thenReturn(
        [deprecated_entry, canonical_entry]
    )
    (
        when(bibliography_repository)
        .query_by_id(deprecated_entry["id"])
        .thenReturn(deprecated_entry)
    )
    (
        when(bibliography_repository)
        .query_by_id(canonical_entry["id"])
        .thenReturn(canonical_entry)
    )

    assert bibliography.find_documents(ids) == {
        deprecated_entry["id"]: canonical_entry,
        canonical_entry["id"]: canonical_entry,
    }


def test_find_documents_raises_for_missing_ids(bibliography):
    with pytest.raises(NotFoundError):
        bibliography.find_documents(["MISSING_ID"])


def test_find_documents_of_no_ids(bibliography) -> None:
    assert bibliography.find_documents([]) == {}

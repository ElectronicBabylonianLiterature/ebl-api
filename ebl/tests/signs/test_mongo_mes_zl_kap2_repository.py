import pytest
from marshmallow import ValidationError
from pymongo.database import Database

from ebl.signs.domain.mes_zl_kap2 import MesZlKap2Entry
from ebl.signs.infrastructure.mongo_mes_zl_kap2_repository import (
    COLLECTION,
    MongoMesZlKap2Repository,
)
from ebl.tests.signs.mes_zl_kap2_data import FIRST, PRIMED, SECOND, SHARED


@pytest.mark.usefixtures("mes_zl_kap2_entries")
def test_keeps_the_order_of_the_numbers(
    mes_zl_kap2_repository: MongoMesZlKap2Repository,
) -> None:
    assert mes_zl_kap2_repository.find_by_numbers(["580", "579"]) == [SECOND, FIRST]


@pytest.mark.usefixtures("mes_zl_kap2_entries")
def test_matches_primes_exactly(
    mes_zl_kap2_repository: MongoMesZlKap2Repository,
) -> None:
    assert mes_zl_kap2_repository.find_by_numbers(["214′"]) == [PRIMED]
    assert mes_zl_kap2_repository.find_by_numbers(["214'"]) == []


@pytest.mark.usefixtures("mes_zl_kap2_entries")
def test_resolves_aliases_and_returns_each_entry_once(
    mes_zl_kap2_repository: MongoMesZlKap2Repository,
) -> None:
    assert mes_zl_kap2_repository.find_by_numbers(
        ["115a", "579", "115", "115b", "579"]
    ) == [SHARED, FIRST]


@pytest.mark.usefixtures("mes_zl_kap2_entries")
def test_skips_numbers_without_entry(
    mes_zl_kap2_repository: MongoMesZlKap2Repository,
) -> None:
    assert mes_zl_kap2_repository.find_by_numbers(["999", "579"]) == [FIRST]


@pytest.mark.parametrize("numbers", [[], [""]])
def test_without_numbers(
    mes_zl_kap2_repository: MongoMesZlKap2Repository, numbers: list[str]
) -> None:
    assert mes_zl_kap2_repository.find_by_numbers(numbers) == []


def test_rejects_malformed_documents(
    mes_zl_kap2_repository: MongoMesZlKap2Repository, database: Database
) -> None:
    database[COLLECTION].insert_one({"_id": "1", "text": "1\tNo aliases."})
    with pytest.raises(ValidationError):
        mes_zl_kap2_repository.find_by_numbers(["1"])


def test_ignores_unknown_fields(
    mes_zl_kap2_repository: MongoMesZlKap2Repository, database: Database
) -> None:
    database[COLLECTION].insert_one(
        {"_id": "1", "number": "1", "text": "1\tOld format.", "aliases": []}
    )
    assert mes_zl_kap2_repository.find_by_numbers(["1"]) == [
        MesZlKap2Entry("1", "1\tOld format.")
    ]


def test_an_entry_number_beats_an_alias(
    mes_zl_kap2_repository: MongoMesZlKap2Repository, database: Database
) -> None:
    database[COLLECTION].insert_many(
        [
            {"_id": "2a", "text": "2a\tOwn entry.", "aliases": []},
            {"_id": "3", "text": "3\tClaims the alias.", "aliases": ["2a"]},
        ]
    )
    assert mes_zl_kap2_repository.find_by_numbers(["2a"]) == [
        MesZlKap2Entry("2a", "2a\tOwn entry.")
    ]


def test_a_shared_alias_resolves_to_the_same_entry(
    mes_zl_kap2_repository: MongoMesZlKap2Repository, database: Database
) -> None:
    database[COLLECTION].insert_many(
        [
            {"_id": "8", "text": "8\tLater.", "aliases": ["7a"]},
            {"_id": "7", "text": "7\tFirst.", "aliases": ["7a"]},
        ]
    )
    assert mes_zl_kap2_repository.find_by_numbers(["7a"]) == [
        MesZlKap2Entry("7", "7\tFirst.")
    ]


def test_indexes_the_aliases(
    mes_zl_kap2_repository: MongoMesZlKap2Repository, database: Database
) -> None:
    assert "aliases_1" in database[COLLECTION].index_information()

import pytest
from marshmallow import ValidationError
from pymongo.database import Database

from ebl.signs.domain.mes_zl_kap2 import MesZlKap2Entry
from ebl.signs.infrastructure.mongo_mes_zl_kap2_repository import (
    COLLECTION,
    MongoMesZlKap2Repository,
)
from ebl.signs.infrastructure.mongo_mes_zl_kap2_repository import natural_key
from ebl.tests.signs.mes_zl_kap2_data import (
    ANHANG_EARLIER,
    ANHANG_LATER,
    ANHANG_SIGN,
    FIRST,
    OTHER_ANHANG_SIGN,
    PRIMED,
    SECOND,
    SHARED,
)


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


def test_indexes_the_signs(
    mes_zl_kap2_repository: MongoMesZlKap2Repository, database: Database
) -> None:
    assert "signs_1" in database[COLLECTION].index_information()


@pytest.mark.usefixtures("mes_zl_kap2_entries")
def test_find_by_sign_appends_the_anhang_paragraphs_naming_the_sign(
    mes_zl_kap2_repository: MongoMesZlKap2Repository,
) -> None:
    assert mes_zl_kap2_repository.find_by_sign(ANHANG_SIGN, ["580", "115a"]) == [
        SECOND,
        SHARED,
        ANHANG_EARLIER,
        ANHANG_LATER,
    ]


@pytest.mark.usefixtures("mes_zl_kap2_entries")
def test_find_by_sign_without_mes_zl_numbers(
    mes_zl_kap2_repository: MongoMesZlKap2Repository,
) -> None:
    assert mes_zl_kap2_repository.find_by_sign(OTHER_ANHANG_SIGN, []) == [ANHANG_LATER]


@pytest.mark.usefixtures("mes_zl_kap2_entries")
def test_find_by_sign_without_anhang_paragraphs(
    mes_zl_kap2_repository: MongoMesZlKap2Repository,
) -> None:
    assert mes_zl_kap2_repository.find_by_sign("ŠE", ["579"]) == [FIRST]
    assert mes_zl_kap2_repository.find_by_sign("ŠE", []) == []
    assert mes_zl_kap2_repository.find_by_sign("", ["579"]) == [FIRST]


@pytest.mark.usefixtures("mes_zl_kap2_entries")
def test_find_by_sign_returns_an_entry_once(
    mes_zl_kap2_repository: MongoMesZlKap2Repository,
) -> None:
    assert mes_zl_kap2_repository.find_by_sign(
        OTHER_ANHANG_SIGN, [ANHANG_LATER.number, "579"]
    ) == [ANHANG_LATER, FIRST]


def test_find_by_sign_matches_the_name_exactly(
    mes_zl_kap2_repository: MongoMesZlKap2Repository, database: Database
) -> None:
    database[COLLECTION].insert_one(
        {
            "_id": "2. Anhang p1 n1",
            "text": "p1 n1) Text.",
            "aliases": [],
            "signs": ["KA×A"],
        }
    )
    assert mes_zl_kap2_repository.find_by_sign("KA", []) == []
    assert mes_zl_kap2_repository.find_by_sign("ka×a", []) == []
    assert mes_zl_kap2_repository.find_by_sign("KA×A", []) == [
        MesZlKap2Entry("2. Anhang p1 n1", "p1 n1) Text.")
    ]


def test_natural_key() -> None:
    assert sorted(
        ["2. Anhang p1080 n35104", "2. Anhang p999 n2", "2. Anhang p999 n10"],
        key=natural_key,
    ) == ["2. Anhang p999 n2", "2. Anhang p999 n10", "2. Anhang p1080 n35104"]


def test_sign_names_and_number_aliases_are_kept_apart(
    mes_zl_kap2_repository: MongoMesZlKap2Repository, database: Database
) -> None:
    database[COLLECTION].insert_many(
        [
            {
                "_id": "2. Anhang p2 n2",
                "text": "p2 n2) Text.",
                "aliases": [],
                "signs": ["9a"],
            },
            {"_id": "9", "text": "9\tEntry.", "aliases": ["NAME"]},
        ]
    )
    assert mes_zl_kap2_repository.find_by_numbers(["9a"]) == []
    assert mes_zl_kap2_repository.find_by_sign("NAME", []) == []
    assert mes_zl_kap2_repository.find_by_sign("9a", []) == [
        MesZlKap2Entry("2. Anhang p2 n2", "p2 n2) Text.")
    ]

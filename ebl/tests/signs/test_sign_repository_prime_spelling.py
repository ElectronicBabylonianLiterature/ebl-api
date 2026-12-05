import pytest
from pymongo.database import Database

from ebl.signs.infrastructure.mongo_sign_repository import (
    MongoSignRepository,
    SignSchema,
)
from ebl.transliteration.domain.sign import Sign, SignListRecord, SignName

COLLECTION = "signs"


@pytest.mark.parametrize(
    "stored,queried",
    [("146′", "146'"), ("146'", "146′"), ("146′", "146′")],
)
def test_search_by_lists_name_accepts_both_prime_spellings(
    database: Database,
    sign_repository: MongoSignRepository,
    stored: str,
    queried: str,
) -> None:
    sign = Sign(SignName("KUR"), lists=(SignListRecord("MZL", stored),))
    database[COLLECTION].insert_one(SignSchema().dump(sign))

    assert sign_repository.search_by_lists_name("MZL", queried) == [sign]


@pytest.mark.parametrize("list_name", ["LAK", "ABZ"])
@pytest.mark.parametrize(
    "stored,queried",
    [
        ("093", "93"),
        ("093", "093"),
        ("93", "093"),
        ("93a", "93"),
        ("093a", "93"),
        ("93a", "93A"),
        ("93A", "93a"),
        ("093a", "0093a"),
        ("93", "0093"),
        ("093", "00093"),
        ("0093a", "093A"),
        ("7", "7"),
        ("0", "000"),
        ("000", "0"),
        ("93", " 93 "),
    ],
)
def test_search_by_lists_name_matches_lak_and_abz_loosely(
    database: Database,
    sign_repository: MongoSignRepository,
    list_name: str,
    stored: str,
    queried: str,
) -> None:
    sign = Sign(SignName("KUR"), lists=(SignListRecord(list_name, stored),))
    database[COLLECTION].insert_one(SignSchema().dump(sign))

    assert sign_repository.search_by_lists_name(list_name, queried) == [sign]


@pytest.mark.parametrize("list_name", ["LAK", "ABZ"])
@pytest.mark.parametrize(
    "stored,queried",
    [
        ("93a", "93b"),
        ("93", "93a"),
        ("193", "93"),
        ("93", "9"),
        ("930", "93"),
        ("93ab", "93"),
        ("93a", "93."),
    ],
)
def test_search_by_lists_name_lak_and_abz_no_match(
    database: Database,
    sign_repository: MongoSignRepository,
    list_name: str,
    stored: str,
    queried: str,
) -> None:
    sign = Sign(SignName("KUR"), lists=(SignListRecord(list_name, stored),))
    database[COLLECTION].insert_one(SignSchema().dump(sign))

    assert sign_repository.search_by_lists_name(list_name, queried) == []


@pytest.mark.parametrize(
    "list_name,stored,queried",
    [
        ("LAK", "93a", "93a"),
        ("ABZ", "093", "093"),
        ("ABZ", "13a'", "13a′"),
        ("ABZ", "x.y", "x.y"),
    ],
)
def test_search_by_lists_name_lak_and_abz_exact_still_matches(
    database: Database,
    sign_repository: MongoSignRepository,
    list_name: str,
    stored: str,
    queried: str,
) -> None:
    sign = Sign(SignName("KUR"), lists=(SignListRecord(list_name, stored),))
    database[COLLECTION].insert_one(SignSchema().dump(sign))

    assert sign_repository.search_by_lists_name(list_name, queried) == [sign]


@pytest.mark.parametrize(
    "list_name,stored,queried",
    [("HZL", "093", "93"), ("MZL", "93a", "93"), ("HZL", "13a", "13A")],
)
def test_search_by_lists_name_other_lists_stay_exact(
    database: Database,
    sign_repository: MongoSignRepository,
    list_name: str,
    stored: str,
    queried: str,
) -> None:
    sign = Sign(SignName("KUR"), lists=(SignListRecord(list_name, stored),))
    database[COLLECTION].insert_one(SignSchema().dump(sign))

    assert sign_repository.search_by_lists_name(list_name, queried) == []


def test_search_by_lists_name_loose_match_is_per_list(
    database: Database, sign_repository: MongoSignRepository
) -> None:
    sign = Sign(
        SignName("KUR"),
        lists=(SignListRecord("HZL", "093"), SignListRecord("LAK", "1")),
    )
    database[COLLECTION].insert_one(SignSchema().dump(sign))

    assert sign_repository.search_by_lists_name("LAK", "93") == []

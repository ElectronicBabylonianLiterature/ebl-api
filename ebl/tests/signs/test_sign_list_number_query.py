import pytest

from ebl.signs.infrastructure.sign_list_number_query import list_number_query


@pytest.mark.parametrize(
    "number,pattern",
    [
        ("93", "^0*93[A-Za-z]?$"),
        ("093", "^0*93[A-Za-z]?$"),
        ("0093", "^0*93[A-Za-z]?$"),
        ("93A", "^0*93[aA]$"),
        ("0093a", "^0*93[aA]$"),
        ("000", "^0*0[A-Za-z]?$"),
        (" 93 ", "^0*93[A-Za-z]?$"),
    ],
)
@pytest.mark.parametrize("list_name", ["LAK", "ABZ"])
def test_loose_query_for_lak_and_abz(list_name: str, number: str, pattern: str) -> None:
    assert list_number_query(list_name, number) == {"$regex": pattern}


@pytest.mark.parametrize(
    "list_name,number,spellings",
    [
        ("HZL", "093", ["093", "093"]),
        ("MZL", "146′", ["146'", "146′"]),
        ("LAK", "13a'", ["13a'", "13a′"]),
        ("ABZ", "93ab", ["93ab", "93ab"]),
    ],
)
def test_exact_query(list_name: str, number: str, spellings: list[str]) -> None:
    assert list_number_query(list_name, number) == {"$in": spellings}

import falcon
import pytest

from ebl.tests.dictionary.test_word_query_search import ids, make_word


def attested(*names: str) -> dict:
    return {
        "attestedIn": {
            "periods": [{"name": name, "sources": ["CDA"]} for name in names],
            "places": [],
        }
    }


WORDS = [
    make_word("abu", **attested("Ebla", "OB", "SB")),
    make_word("biltu", **attested("OA")),
    make_word("gurrum", **attested("Ebla")),
    make_word("Damu", namedEntityTags=["DN"], pos=[], **attested("Ebla")),
    make_word("emu", **attested()),
    make_word("hurru"),
]


@pytest.fixture
def search(client, database):
    database["words"].insert_many(WORDS)

    def search_(**params) -> dict:
        result = client.simulate_get("/words/search", params=params)
        assert result.status == falcon.HTTP_OK
        return result.json

    return search_


def test_words_only_from_ebla_are_counted_and_left_out(search) -> None:
    result = search()

    assert ids(result) == ["abu I", "biltu I", "emu I", "hurru I"]
    assert (result["total"], result["onlyFromEbla"]) == (4, 1)
    assert result["properNouns"] == 1


@pytest.mark.parametrize(
    "periods,expected",
    [
        ("Ebla", ["abu I", "gurrum I"]),
        ("OA", ["biltu I"]),
        (["OA", "SB"], ["abu I", "biltu I"]),
        ("-", ["emu I", "hurru I"]),
        (["OB", "-"], ["abu I", "emu I", "hurru I"]),
        ("NA", []),
    ],
)
def test_periods(periods, expected, search) -> None:
    result = search(period=periods)

    assert ids(result) == expected
    assert result["total"] == len(expected)


def test_attestation_in_short_record(search) -> None:
    items = {item["_id"]: item for item in search()["items"]}

    assert items["biltu I"]["attestedIn"] == attested("OA")["attestedIn"]
    assert "attestedIn" not in items["hurru I"]
